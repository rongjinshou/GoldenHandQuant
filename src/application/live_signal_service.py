import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import uuid4

from src.application.data_health import DataHealthError
from src.domain.account.entities.asset import Asset
from src.domain.account.entities.position import Position
from src.domain.account.interfaces.gateways.account_gateway import IAccountGateway
from src.domain.market.interfaces.gateways.market_gateway import IMarketGateway
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.timeframe import Timeframe
from src.domain.portfolio.interfaces.position_sizer import IPositionSizer
from src.domain.portfolio.services.sizers.fixed_ratio_sizer import FixedRatioSizer
from src.domain.strategy.registry import create_strategy, get_strategy
from src.domain.strategy.services.base_strategy import BaseStrategy
from src.domain.strategy.value_objects.signal import Signal
from src.domain.strategy.value_objects.signal_direction import SignalDirection
from src.domain.trade.entities.order import Order
from src.domain.trade.exceptions import OrderSubmitError
from src.domain.trade.interfaces.gateways.trade_gateway import ITradeGateway
from src.domain.trade.value_objects.order_direction import OrderDirection
from src.domain.trade.value_objects.order_status import OrderStatus
from src.domain.trade.value_objects.order_type import OrderType

logger = logging.getLogger(__name__)


@dataclass(slots=True, kw_only=True)
class SignalDisplay:
    """信号展示模型 — 包含 CLI 表格所需的全部字段。"""
    symbol: str
    direction: SignalDirection
    current_price: float
    suggested_price: float
    suggested_volume: int
    required_capital: float
    reason: str
    strategy_name: str
    confidence_score: float


@dataclass(slots=True, kw_only=True)
class OrderResult:
    """下单结果。"""
    symbol: str
    direction: SignalDirection
    success: bool
    order_id: str = ""
    error_message: str = ""


@dataclass(slots=True, kw_only=True)
class ScanSnapshot:
    """单次截面 scan 的决策快照 — 决策的完整输入+输出留痕(0626 阶段1 DD-7)。

    data_health: "ok" = 正常决策(含合法清仓); "fault" = 数据健康守卫命中,
    本周期不买不卖(targets/selection 恒空)。
    """
    snapshot_time: datetime
    strategy: str
    universe_size: int
    filtered_size: int
    fundamental_date: datetime | None
    fundamental_rows: int
    staleness_days: int
    index_bars_count: int
    gate_passed: bool
    positions: list[dict]
    total_asset: float
    selection: list[str]
    targets: list[dict]
    data_health: str
    note: str


class _LiveTradeGateway(ITradeGateway, IAccountGateway, Protocol):
    """实盘/干跑统一网关协议（下单委托 + 决策同源资产/持仓查询）。"""


class LiveSignalService:
    """半自动交易信号编排服务。

    流程: 拉行情 -> 跑策略 -> 计算仓位 -> 产出 SignalDisplay 列表。
    """

    def __init__(
        self,
        market_gateway: IMarketGateway,
        account_gateway: IAccountGateway,
        trade_gateway: _LiveTradeGateway,
        sizer: IPositionSizer | None = None,
        slippage_buy: float = 0.001,
        slippage_sell: float = 0.001,
        bar_lookback: int = 100,
        fundamental_registry=None,
        strategy_params: dict | None = None,
        clock: Callable[[], datetime] | None = None,
        assembly_meta=None,
        index_symbol: str = "000852.SH",
        min_fundamental_rows: int = 500,
    ) -> None:
        self.market_gateway = market_gateway
        self.account_gateway = account_gateway
        self.trade_gateway = trade_gateway
        self.sizer = sizer or FixedRatioSizer(ratio=0.1)
        self.slippage_buy = slippage_buy
        self.slippage_sell = slippage_sell
        self.bar_lookback = bar_lookback
        self.fundamental_registry = fundamental_registry
        self.strategy_params = strategy_params
        # 默认时钟经 lambda 晚绑定本模块 datetime(既有测试 monkeypatch lss.datetime 仍可注入)
        self.clock: Callable[[], datetime] = clock or (lambda: datetime.now())
        self.assembly_meta = assembly_meta
        self.index_symbol = index_symbol
        self.min_fundamental_rows = min_fundamental_rows
        self.last_snapshot: ScanSnapshot | None = None

    def refresh_fundamental_alias(self) -> None:
        """刷新基本面数据的 as-of 别名到当前日期。

        解决影子盘跨日长跑问题: 原先 as-of 别名只在装配期算一次,
        跨日后 get_all_at_date(now) 返回空导致 fault abort。
        每次 scan 前调用此方法, 将最新可用日期别名到今天。
        """
        if self.fundamental_registry is None:
            return
        now = self.clock()
        # 如果今天已有数据, 无需刷新
        if self.fundamental_registry.get_all_at_date(now):
            return
        latest = self.fundamental_registry.latest_date_at_or_before(now)
        if latest is not None:
            self.fundamental_registry.alias_date(latest, now)
            logger.debug("基本面别名刷新: %s → %s", latest, now)

    def scan(self, strategy_name: str, symbols: list[str]) -> list[SignalDisplay]:
        """扫描信号并返回展示列表。"""
        # create_strategy(name, params=None) 与原单参调用等价 → None 时行为不变
        strategy = create_strategy(strategy_name, self.strategy_params)
        config = get_strategy(strategy_name)

        asset = self.account_gateway.get_asset()
        if asset is None:
            logger.error("无法获取账户资产")
            return []

        positions = self.account_gateway.get_positions()

        if config.strategy_type == "cross_section":
            self.refresh_fundamental_alias()
            return self._scan_cross_sectional(
                strategy, strategy_name, symbols, positions, asset,
            )
        return self._scan_bar(strategy, symbols, positions, asset)

    def _scan_bar(
        self,
        strategy: BaseStrategy,
        symbols: list[str],
        positions: list[Position],
        asset: Asset,
    ) -> list[SignalDisplay]:
        """时序(bar)策略扫描 —— 决策与回测同源, 执行/展示按 live 语义。

        刻意未并入回测的 SingleStrategyRunner.evaluate(架构重构 0628 剩余债, 经评估
        不强行统一, 否则回退 live 质量): 决策(strategy.generate_signals + sizer)已
        与回测同源, 截面那种"漏趋势闸/基本面"的决策分叉在此不存在; 差异只在执行/
        展示层且是 live 正当差异 ——
          · 限价用 bars[-1].close±slippage(当前价), 非 runner 的 T 日开盘(回测产物,
            T-1 决策/T 开盘成交); 塞进 live 等于按错价下单。
          · 保留 per-signal confidence/reason: 供半自动复核展示, 且
            AutoTradeAppService._select 的 min_confidence 闸依赖之 —— 走 runner 会被
            抹成 1.0/"决策核心", 闸语义失效。
        触发统一: 任一 bar 策略成为 live 候选(dual_ma 现非主线), 届时让
        SingleStrategyRunner 透出 signals 以保住 confidence/reason 再并轨。
        设计: docs/feat/0628-backtest-live-unification/。
        """
        market_data: dict[str, list[Bar]] = {}
        for symbol in symbols:
            bars = self.market_gateway.get_recent_bars(
                symbol, timeframe=Timeframe.DAY_1, limit=self.bar_lookback,
            )
            if bars:
                market_data[symbol] = bars

        if not market_data:
            return []

        signals = strategy.generate_signals(market_data, positions)
        return self._signals_to_displays(signals, market_data, positions, asset)

    def _scan_cross_sectional(self, strategy, strategy_name, symbols, positions, asset):
        """截面策略扫描 — DD-4 数据健康守卫 → 指数注入 → 决策核心 → DD-7 决策快照。

        positions/asset 保留签名兼容(分流调用方传入), runner 内部自取真账户。
        守卫命中: 先填 fault 快照再抛 DataHealthError → 调用方留痕, 本周期不买不卖
        (数据故障 ≠ 合法清仓; 闸阻断/空仓月的清仓是数据完好下的设计内行为, 照常放行)。
        """
        from src.application.strategy_runner import CrossSectionalStrategyRunner, DayContext

        now = self.clock()
        if not symbols:
            note = "宇宙为空: 装配失败或配置错误, 拒绝决策"
            self._snapshot_fault(now, strategy_name, symbols, note)
            raise DataHealthError(note)
        rows = (
            self.fundamental_registry.get_all_at_date(now)
            if self.fundamental_registry is not None else []
        )
        if len(rows) < self.min_fundamental_rows:
            note = f"当日基本面行数 {len(rows)} < {self.min_fundamental_rows}, 拒绝决策"
            self._snapshot_fault(now, strategy_name, symbols, note, fundamental_rows=len(rows))
            raise DataHealthError(note)
        index_bars = self.market_gateway.get_recent_bars(self.index_symbol, Timeframe.DAY_1, 100)
        if len(index_bars) < 20:
            note = f"趋势闸指数 bars {len(index_bars)} < 20(将静默 fail-open), 拒绝决策"
            self._snapshot_fault(
                now, strategy_name, symbols, note,
                fundamental_rows=len(rows), index_bars_count=len(index_bars),
            )
            raise DataHealthError(note)
        # 守卫4: 指数可得但个股行情全断(部分断连)时, 截面宇宙会静默为空 → 清仓分支;
        # 抽样探测头部数只, 全空即判数据故障(宁可误杀一个周期, 不误清一次仓)。
        probe = symbols[:5]
        if all(
            not self.market_gateway.get_recent_bars(s, Timeframe.DAY_1, 120)
            for s in probe
        ):
            note = f"个股行情探测失败: 前 {len(probe)} 只 bars 全空(行情部分断连?), 拒绝决策"
            self._snapshot_fault(
                now, strategy_name, symbols, note,
                fundamental_rows=len(rows), index_bars_count=len(index_bars),
            )
            raise DataHealthError(note)

        runner = CrossSectionalStrategyRunner(
            strategy=strategy, sizer=self.sizer,
            market_gateway=self.market_gateway, trade_gateway=self.trade_gateway,
            fundamental_registry=self.fundamental_registry,
        )
        runner.prime_index_data(index_bars, now)
        # check_gate 纯读幂等: 先判留痕, evaluate 内同一 gate 同结果
        gate_passed = runner.system_gate.check_gate(now).pass_buy
        try:
            targets, prices = runner.evaluate(DayContext(
                current_time=now, symbols=symbols, base_timeframe=Timeframe.DAY_1,
            ))
        except DataHealthError as exc:
            self._snapshot_fault(
                now, strategy_name, symbols, str(exc),
                fundamental_rows=len(rows), index_bars_count=len(index_bars),
            )
            raise

        # 快照的持仓/资产与 runner 决策同源(trade_gateway; dry_run 透传真账户)
        live_positions = self.trade_gateway.get_positions()
        live_asset = self.trade_gateway.get_asset()
        universe_size, filtered_size, fundamental_date, staleness_days = (
            self._meta_fields(symbols, now)
        )
        self.last_snapshot = ScanSnapshot(
            snapshot_time=now, strategy=strategy_name,
            universe_size=universe_size, filtered_size=filtered_size,
            fundamental_date=fundamental_date, fundamental_rows=len(rows),
            staleness_days=staleness_days, index_bars_count=len(index_bars),
            gate_passed=gate_passed,
            positions=[{
                "symbol": p.ticker, "total_volume": p.total_volume,
                "available_volume": p.available_volume, "average_cost": p.average_cost,
            } for p in live_positions],
            total_asset=live_asset.total_asset if live_asset else 0.0,
            selection=sorted({t.symbol for t in targets if t.direction == OrderDirection.BUY}),
            targets=[{
                "symbol": t.symbol, "direction": t.direction.value, "volume": t.volume,
                "price": t.price, "strategy_name": t.strategy_name,
            } for t in targets],
            data_health="ok", note="",
        )
        return [self._target_to_display(t, prices) for t in targets]

    def _meta_fields(self, symbols, now: datetime) -> tuple[int, int, datetime | None, int]:
        """装配元信息(B1 注入 AssemblyMeta); 未注入时回退 len(symbols)/当日/0。"""
        meta = self.assembly_meta
        if meta is None:
            return len(symbols), len(symbols), now, 0
        return meta.universe_size, meta.filtered_size, meta.fundamental_date, meta.staleness_days

    def _snapshot_fault(
        self, now: datetime, strategy_name: str, symbols: list[str], note: str, *,
        fundamental_rows: int = 0, index_bars_count: int = 0,
    ) -> None:
        universe_size, filtered_size, fundamental_date, staleness_days = (
            self._meta_fields(symbols, now)
        )
        self.last_snapshot = ScanSnapshot(
            snapshot_time=now, strategy=strategy_name,
            universe_size=universe_size, filtered_size=filtered_size,
            fundamental_date=fundamental_date, fundamental_rows=fundamental_rows,
            staleness_days=staleness_days, index_bars_count=index_bars_count,
            gate_passed=False, positions=[], total_asset=0.0,
            selection=[], targets=[], data_health="fault", note=note,
        )

    def _target_to_display(self, t, prices):
        current = prices.get(t.symbol, t.price)
        return SignalDisplay(
            symbol=t.symbol,
            direction=SignalDirection(t.direction.value),
            current_price=current,
            suggested_price=t.price,
            suggested_volume=t.volume,
            required_capital=round(t.price * t.volume, 2),
            reason=f"决策核心({t.strategy_name})",
            strategy_name=t.strategy_name,
            confidence_score=1.0,
        )

    def _signals_to_displays(
        self,
        signals: list[Signal],
        market_data: dict[str, list[Bar]],
        positions: list[Position],
        asset: Asset,
    ) -> list[SignalDisplay]:
        position_map = {p.ticker: p for p in positions}
        displays: list[SignalDisplay] = []

        for signal in signals:
            bars = market_data.get(signal.symbol)
            if not bars:
                continue

            current_price = bars[-1].close
            slippage = (
                self.slippage_buy
                if signal.direction == SignalDirection.BUY
                else -self.slippage_sell
            )
            suggested_price = round(current_price * (1 + slippage), 2)

            position = position_map.get(signal.symbol)
            volume = self.sizer.calculate_target(
                signal, current_price, asset, position,
            )
            volume = int(max(volume, 0))

            if volume <= 0:
                continue

            required_capital = round(suggested_price * volume, 2)

            displays.append(SignalDisplay(
                symbol=signal.symbol,
                direction=signal.direction,
                current_price=current_price,
                suggested_price=suggested_price,
                suggested_volume=volume,
                required_capital=required_capital,
                reason=signal.reason,
                strategy_name=signal.strategy_name,
                confidence_score=signal.confidence_score,
            ))

        return displays

    def place_confirmed_orders(
        self,
        displays: Sequence[SignalDisplay],
        *,
        quote_fetcher=None,
        max_notional: float = 1500.0,
        notional_ceiling: float = 5000.0,
    ) -> list[OrderResult]:
        """对用户确认的信号执行下单。

        M6(2026-07-10 六西格玛体检): 与 auto-trade/ticket 统一走
        run_pre_trade_gates 盘前闸(时段/报价新鲜度/价格带/金额/ST/资金持仓)。
        未配置 quote_fetcher 一律拒单——交互确认(y/N)不能替代程序化安全闸。
        """
        from src.domain.trade.services.pre_trade_checks import run_pre_trade_gates

        results: list[OrderResult] = []
        quotes: dict = {}
        if quote_fetcher is not None:
            try:
                quotes = quote_fetcher.get_quotes([d.symbol for d in displays])
            except Exception as e:
                logger.error("批量行情拉取失败(全部候选按无报价拒单): %s", e, exc_info=True)

        now = self.clock()
        asset = self.account_gateway.get_asset()
        position_map = {p.ticker: p for p in self.account_gateway.get_positions()}

        for display in displays:
            order_direction = (
                OrderDirection.BUY
                if display.direction == SignalDirection.BUY
                else OrderDirection.SELL
            )

            if quote_fetcher is None:
                results.append(OrderResult(
                    symbol=display.symbol, direction=display.direction,
                    success=False,
                    error_message="未配置报价源, 盘前闸无法执行(M6), 拒单",
                ))
                continue

            instrument_name: str | None = None
            if order_direction == OrderDirection.BUY:
                name_of = getattr(quote_fetcher, "get_instrument_name", None)
                if callable(name_of):
                    raw = name_of(display.symbol)
                    instrument_name = raw if isinstance(raw, str) else None
            pos = position_map.get(display.symbol)
            gate = run_pre_trade_gates(
                symbol=display.symbol, direction=order_direction,
                volume=display.suggested_volume,
                quote=quotes.get(display.symbol), now=now,
                max_notional=max_notional,
                instrument_name=instrument_name,
                notional_ceiling=notional_ceiling,
                available_cash=asset.available_cash if asset else 0.0,
                available_volume=pos.available_volume if pos else 0,
            )
            if not gate.passed or gate.limit_price is None:
                results.append(OrderResult(
                    symbol=display.symbol, direction=display.direction,
                    success=False,
                    error_message=f"盘前闸拒单: {gate.reject_reason}",
                ))
                continue

            order = Order(
                order_id=str(uuid4()),
                account_id="",
                ticker=display.symbol,
                direction=order_direction,
                price=gate.limit_price,
                volume=display.suggested_volume,
                type=OrderType.LIMIT,
                status=OrderStatus.CREATED,
            )

            try:
                order_id = self.trade_gateway.place_order(order)
                results.append(OrderResult(
                    symbol=display.symbol,
                    direction=display.direction,
                    success=True,
                    order_id=str(order_id),
                ))
            except OrderSubmitError as e:
                results.append(OrderResult(
                    symbol=display.symbol,
                    direction=display.direction,
                    success=False,
                    error_message=str(e),
                ))
            except Exception as e:
                logger.error("下单异常: %s", e, exc_info=True)
                results.append(OrderResult(
                    symbol=display.symbol,
                    direction=display.direction,
                    success=False,
                    error_message=str(e),
                ))

        return results
