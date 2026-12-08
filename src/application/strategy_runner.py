"""策略决策核心 — 回测与实盘共享的单日决策编排（架构重构 0628 R2 确立）。

`StrategyRunner.evaluate(DayContext)` 是回测/实盘共用的「决策核心」：装配截面
(`CrossSectionBuilder`, 含基本面) → 系统风控闸(`SystemRiskGate` 趋势闸) → 策略信号
→ 盘后风控信号(`RiskSignalGenerator`) → 批量 sizer → 产出 `list[OrderTarget]`。

只依赖 domain Protocol(`IMarketGateway`/`ITradeGateway`/`IPositionSizer`)，不依赖任何
回测专属设施(不碰 set_current_time/load_bars/BacktestAppService)：回测由
`BacktestAppService` 循环驱动每个交易日，实盘由 `AutoTradeAppService` 在执行时刻驱动当日
—— 同一份决策代码，只注入不同网关。差异只在执行层(模拟撮合 vs 真实下单)。

独立可运行性见 tests/application/test_strategy_runner_lookahead.py(Mock+DayContext 脱离
回测编排直调 evaluate)。设计：docs/feat/0628-backtest-live-unification/。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from src.application.data_health import DataHealthError
from src.domain.account.interfaces.gateways.account_gateway import IAccountGateway
from src.domain.backtest.value_objects.bar_window import make_bar_window
from src.domain.market.interfaces.gateways.market_gateway import IMarketGateway
from src.domain.market.services.fundamental_registry import FundamentalRegistry
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.suspension import StockStatusRegistry
from src.domain.market.value_objects.timeframe import Timeframe
from src.domain.portfolio.entities.order_target import OrderTarget
from src.domain.portfolio.interfaces.position_sizer import IPositionSizer
from src.domain.risk.services.circuit_breaker import CircuitBreaker
from src.domain.risk.services.risk_policies.hard_stop_loss_policy import HardStopLossPolicy
from src.domain.risk.services.risk_policies.limit_up_break_policy import LimitUpBreakPolicy
from src.domain.risk.services.risk_signal_generator import RiskSignalGenerator
from src.domain.risk.services.system_risk_gate import SystemRiskGate
from src.domain.strategy.services.base_strategy import BaseStrategy
from src.domain.strategy.services.cross_section_builder import CrossSectionBuilder
from src.domain.strategy.services.cross_sectional_strategy import CrossSectionalStrategy
from src.domain.strategy.value_objects.signal_direction import SignalDirection
from src.domain.trade.value_objects.order_direction import OrderDirection

if TYPE_CHECKING:
    from src.infrastructure.config.settings import RiskSettings


@dataclass(slots=True, kw_only=True)
class DayContext:
    current_time: datetime
    symbols: list[str]
    base_timeframe: Timeframe


class StrategyRunner(ABC):
    @abstractmethod
    def evaluate(self, context: DayContext) -> tuple[list[OrderTarget], dict[str, float]]:
        """执行策略并返回当天的目标订单和收盘价。

        Returns:
            targets: 目标订单列表
            close_prices: 当天各标的的收盘价，用于快照估值
        """
        pass

class SingleStrategyRunner(StrategyRunner):
    LOOKBACK_WINDOW = 101

    def __init__(
        self,
        strategy: BaseStrategy,
        sizer: IPositionSizer,
        market_gateway: IMarketGateway,
        trade_gateway: IAccountGateway,
        status_registry: StockStatusRegistry | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ):
        self.strategy = strategy
        self.sizer = sizer
        self.market_gateway = market_gateway
        self.trade_gateway = trade_gateway
        self.status_registry = status_registry
        self.circuit_breaker = circuit_breaker
        # 诊断留痕: 买入信号因资金买不起一手(100股)被归零的次数与示例
        # (高价股+小资金会全程零成交, 不留痕用户只看到一张全零报告)
        self.unaffordable_buys = 0
        self.unaffordable_example = ""

    def evaluate(self, context: DayContext) -> tuple[list[OrderTarget], dict[str, float]]:
        # 熔断器检查: TRIGGERED 时直接返回空
        if self.circuit_breaker and self.circuit_breaker.state.blocks_all_trading:
            return [], {}

        strategy_market_data: dict[str, list[Bar]] = {}
        execution_prices: dict[str, float] = {}
        current_prices: dict[str, float] = {}

        for symbol in context.symbols:
            recent = self.market_gateway.get_recent_bars(symbol, context.base_timeframe, self.LOOKBACK_WINDOW)
            window = make_bar_window(recent)
            if window is None:
                continue
            strategy_market_data[symbol] = window.info_bars   # 截至 T-1
            execution_prices[symbol] = window.exec_price       # T 日开盘
            current_prices[symbol] = window.mark_price          # T 日收盘

        current_positions = self.trade_gateway.get_positions()
        signals = self.strategy.generate_signals(strategy_market_data, current_positions)

        position_map = {p.ticker: p for p in current_positions}
        targets: list[OrderTarget] = []
        asset = self.trade_gateway.get_asset()
        if asset is None:
            raise ValueError("Asset not available from trade gateway.")

        for signal in signals:
            if self.status_registry and not self.status_registry.is_tradable(signal.symbol, context.current_time):
                continue
            price = execution_prices.get(signal.symbol)
            if not price or price <= 0:
                continue

            position = position_map.get(signal.symbol)
            volume = int(self.sizer.calculate_target(signal, price, asset, position))

            if volume > 0:
                targets.append(OrderTarget(
                    symbol=signal.symbol,
                    direction=OrderDirection(signal.direction.value),
                    volume=volume,
                    price=price,
                    strategy_name=signal.strategy_name
                ))
            elif (OrderDirection(signal.direction.value) == OrderDirection.BUY
                  and (position is None or position.total_volume == 0)
                  and price * 100 > asset.available_cash):
                # 空仓买入被归零且现金连一手都不够 → 确定性"买不起", 留痕
                self.unaffordable_buys += 1
                if not self.unaffordable_example:
                    self.unaffordable_example = (
                        f"{signal.symbol} 一手≈¥{price * 100:,.0f}"
                        f" > 可用 ¥{asset.available_cash:,.0f}")

        return targets, current_prices

class CrossSectionalStrategyRunner(StrategyRunner):
    def __init__(
        self,
        strategy: CrossSectionalStrategy,
        sizer: IPositionSizer,
        market_gateway: IMarketGateway,
        trade_gateway: IAccountGateway,
        fundamental_registry: FundamentalRegistry | None = None,
        index_symbol: str = "000852.SH",
        risk_settings: RiskSettings | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        feature_source=None,
        status_registry: StockStatusRegistry | None = None,
    ):
        self.strategy = strategy
        self.sizer = sizer
        self.market_gateway = market_gateway
        self.trade_gateway = trade_gateway
        self.fundamental_registry = fundamental_registry
        self.circuit_breaker = circuit_breaker
        # 0711-st-honesty: as-of ST 状态(回测装配传入; 实盘装配 None = 行为不变)
        self.status_registry = status_registry
        # B7: 技术指标统一到 feature_engine(纠错); 默认当场算, 离线回测可注入 StoredFeatureSource 复用
        if feature_source is None:
            from src.domain.market.services.snapshot_feature_source import (
                FeatureEngineFeatureSource,
            )
            feature_source = FeatureEngineFeatureSource()
        self.feature_source = feature_source

        self.index_symbol = risk_settings.system_gate.index_symbol if risk_settings else index_symbol

        self.system_gate = SystemRiskGate()
        self._index_cache_date: datetime | None = None

        max_loss = risk_settings.stop_loss.max_loss_ratio if risk_settings else 0.03

        is_st_fn = None
        if status_registry is not None:
            def is_st_fn(symbol, ts, _reg=status_registry):
                s = _reg.get_status(symbol, ts)
                return s is not None and (s.is_st or s.is_star_st)
        self.risk_signal_gen = RiskSignalGenerator([
            LimitUpBreakPolicy(is_st_fn=is_st_fn),
            HardStopLossPolicy(max_loss_ratio=max_loss),
        ])

    def prime_index_data(self, index_bars: list[Bar], as_of: datetime) -> None:
        """外部已拉取指数 bars 时显式注入, evaluate 命中 _index_cache_date 跳过重复拉取。"""
        if index_bars:
            self.system_gate.set_index_data(index_bars)
        self._index_cache_date = as_of

    def evaluate(self, context: DayContext) -> tuple[list[OrderTarget], dict[str, float]]:
        """在严格历史截面上决策；无可执行行情窗口时仅预热。

        Raises:
            DataHealthError: 有可执行窗口但缺历史基本面或原始截面为空。
                不进入策略/风控信号/sizer，避免把数据故障解释成清仓。
        """
        # 熔断器检查: TRIGGERED 时直接返回空
        if self.circuit_breaker and self.circuit_breaker.state.blocks_all_trading:
            return [], {}

        # 仅在交易日变化时刷新指数数据，避免重复请求
        if self._index_cache_date != context.current_time:
            index_bars = self.market_gateway.get_recent_bars(self.index_symbol, context.base_timeframe, 100)
            if index_bars:
                self.system_gate.set_index_data(index_bars)
            self._index_cache_date = context.current_time

        need_history = bool(self.strategy.uses_bar_history)
        bar_limit = 120 if need_history else 2
        bars: dict[str, Bar] = {}
        windows: dict[str, list[Bar]] = {}
        exec_bars: dict[str, Bar] = {}
        for sym in context.symbols:
            recent = self.market_gateway.get_recent_bars(sym, context.base_timeframe, bar_limit)
            if len(recent) < 2:
                continue
            bars[sym] = recent[-2]      # factor snapshot: T-1 (no lookahead)
            exec_bars[sym] = recent[-1]  # execution/valuation: T day
            if need_history:
                # 完整窗口(末根=T): feature_engine 末行 shift(1) → as-of T-1, 无前视
                windows[sym] = recent

        # 首根行情不足以形成 T-1/T 窗口，正常预热，不进入目标组合计算。
        if not exec_bars:
            return [], {}

        # None 在 Builder 中表示“沿用当日”，不能用它表达“没有历史数据”。
        # 数据故障必须在策略/风控/sizer 之前中止；空目标在等权 sizer 中代表清仓。
        cutoff = context.current_time - timedelta(days=1)
        fund_date = (
            self.fundamental_registry.latest_date_at_or_before(cutoff)
            if self.fundamental_registry is not None else None
        )
        if self.fundamental_registry is None or fund_date is None:
            raise DataHealthError(
                f"{context.current_time.date()} 无 <= {cutoff.date()} 的历史基本面，拒绝决策"
            )

        # B7: 策略需要技术指标才计算；基本面始终严格使用最近可得的历史日期。
        precomputed = (
            self.feature_source.features_for(context.current_time, list(windows.keys()), windows)
            if self.strategy.uses_bar_history else None
        )
        universe = CrossSectionBuilder.build_cross_section(
            context.current_time, bars, self.fundamental_registry,
            precomputed_features=precomputed, fundamental_date=fund_date,
            status_registry=self.status_registry,
        )
        if not universe:
            raise DataHealthError(
                f"{context.current_time.date()} 历史基本面与行情的原始截面为空，拒绝决策"
            )

        gate = self.system_gate.check_gate(context.current_time)

        current_positions = self.trade_gateway.get_positions()
        strategy_signals = self.strategy.generate_cross_sectional_signals(
            universe, current_positions, context.current_time
        )
        risk_signals = self.risk_signal_gen.evaluate(current_positions, bars)
        all_signals = strategy_signals + risk_signals

        if not gate.pass_buy:
            all_signals = [s for s in all_signals if s.direction != SignalDirection.BUY]

        # 熔断器 COOLDOWN: 仅允许卖出
        if self.circuit_breaker and self.circuit_breaker.state.allows_sell_only:
            all_signals = [s for s in all_signals if s.direction != SignalDirection.BUY]

        prices = {sym: bar.open for sym, bar in exec_bars.items()}   # execution price = T-day open (forward-adjusted)
        asset = self.trade_gateway.get_asset()
        if asset is None:
            raise ValueError("Asset not available from trade gateway.")

        targets = self.sizer.calculate_targets(
            all_signals, prices, asset, current_positions
        )

        targets.sort(key=lambda t: 0 if t.direction == OrderDirection.SELL else 1)

        current_prices = {sym: bar.close for sym, bar in exec_bars.items()}  # 估值 = T 日收盘(前复权)
        return targets, current_prices
