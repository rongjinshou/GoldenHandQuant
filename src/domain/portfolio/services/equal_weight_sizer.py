import logging

from src.domain.account.entities.asset import Asset
from src.domain.account.entities.position import Position
from src.domain.portfolio.entities.order_target import OrderTarget
from src.domain.portfolio.interfaces.position_sizer import IPositionSizer
from src.domain.strategy.value_objects.signal import Signal
from src.domain.trade.value_objects.order_direction import OrderDirection

logger = logging.getLogger(__name__)

# 防御性清仓(空目标池/不在目标池)找不到策略信号时的归因常量
LIQUIDATION_STRATEGY_NAME = "liquidation"


class EqualWeightSizer(IPositionSizer):
    """等权重仓位再平衡器。

    将总资金均分给 N 个标的，每个标的目标市值 = total_asset / n_symbols。
    根据当前持仓偏离度生成买入/卖出信号以达到等权重。

    阶段1设计项修复: 新增 cash_buffer 参数，预留现金应对手续费/滑点/尾差，
    避免满仓边界反复触发"资金不足"。
    """

    # 默认预留 1% 现金（覆盖佣金+印花税+滑点的典型值 ~0.3%）
    DEFAULT_CASH_BUFFER = 0.01

    def __init__(
        self,
        n_symbols: int,
        rebalance_threshold: float = 0.05,
        cash_buffer: float = DEFAULT_CASH_BUFFER,
    ) -> None:
        self._n_symbols = n_symbols
        self._threshold = rebalance_threshold
        self._cash_buffer = cash_buffer

    def calculate_target(
        self, signal: Signal, current_price: float, asset: Asset, position: Position | None
    ) -> int:
        if asset is None or current_price <= 0 or self._n_symbols <= 0:
            return 0

        # 扣除预留现金后再均分
        deployable = asset.total_asset * (1 - self._cash_buffer)
        target_value_per_symbol = deployable / self._n_symbols
        if target_value_per_symbol <= 0:
            return 0

        current_value = (position.total_volume * current_price) if position else 0.0
        deviation = (current_value - target_value_per_symbol) / target_value_per_symbol

        if abs(deviation) < self._threshold:
            return 0

        target_volume = int((target_value_per_symbol - current_value) / current_price)
        target_volume = (target_volume // 100) * 100

        if target_volume > 0 and signal.direction == OrderDirection.SELL:
            target_volume = 0
        elif target_volume < 0 and signal.direction == OrderDirection.BUY:
            target_volume = 0

        if target_volume < 0 and position is not None:
            target_volume = max(target_volume, -position.available_volume)

        return abs(target_volume) if target_volume > 0 else 0

    def calculate_targets(
        self, signals: list[Signal], prices: dict[str, float],
        asset: Asset, positions: list[Position],
    ) -> list[OrderTarget]:
        from src.domain.trade.value_objects.order_direction import OrderDirection

        targets: list[OrderTarget] = []
        pos_map = {p.ticker: p for p in positions}

        sell_signals = [s for s in signals if s.direction == OrderDirection.SELL]
        sell_symbols = {s.symbol for s in sell_signals}

        buy_signals = [s for s in signals if s.direction == OrderDirection.BUY and s.symbol not in sell_symbols]

        if not buy_signals:
            # 目标池为空 → 清仓所有持仓，除了无法卖出的（已被冻结或无可用）
            for pos in positions:
                if pos.available_volume > 0:
                    p = self._liquidation_price(pos, prices)
                    if p is None:
                        continue
                    s_name = self._liquidation_strategy_name(pos, sell_signals, signals)
                    targets.append(OrderTarget(
                        symbol=pos.ticker, direction=OrderDirection.SELL,
                        volume=pos.available_volume, price=p,
                        strategy_name=s_name
                    ))
            return targets

        n = len(buy_signals)
        deployable = asset.total_asset * (1 - self._cash_buffer)
        target_value_per = deployable / n
        target_symbols = {s.symbol for s in buy_signals}

        for sig in buy_signals:
            price = prices.get(sig.symbol, 0.0)
            if price <= 0:
                continue
            pos = pos_map.get(sig.symbol)
            current_value = pos.total_volume * price if pos else 0.0
            diff_value = target_value_per - current_value
            # 跳过偏离度在阈值内的标的，避免同时产生 BUY 和 SELL
            if target_value_per > 0 and abs(diff_value) / target_value_per < self._threshold:
                continue
            diff_volume = int(diff_value / price)
            diff_volume = (diff_volume // 100) * 100

            if diff_volume > 0:
                targets.append(OrderTarget(
                    symbol=sig.symbol, direction=OrderDirection.BUY,
                    volume=diff_volume, price=price,
                    strategy_name=sig.strategy_name,
                ))
            elif diff_volume < 0 and pos:
                sell_vol = min(abs(diff_volume), pos.available_volume)
                if sell_vol > 0:
                    targets.append(OrderTarget(
                        symbol=sig.symbol, direction=OrderDirection.SELL,
                        volume=sell_vol, price=price,
                        strategy_name=sig.strategy_name,
                    ))

        # 不在目标池中的持仓 → 清仓
        for pos in positions:
            if pos.ticker not in target_symbols and pos.available_volume > 0:
                price = self._liquidation_price(pos, prices)
                if price is None:
                    continue
                s_name = self._liquidation_strategy_name(pos, sell_signals, signals)
                targets.append(OrderTarget(
                    symbol=pos.ticker, direction=OrderDirection.SELL,
                    volume=pos.available_volume, price=price,
                    strategy_name=s_name,
                ))

        return targets

    @staticmethod
    def _liquidation_price(pos: Position, prices: dict[str, float]) -> float | None:
        """清仓目标限价: 市价优先, 缺市价回退建仓成本; 非正价一律弃单。

        QMT 真账户止盈摊薄后 average_cost 可为负(2026-06-30 dry-run 实证
        000021.SZ = -0.32165), 负/零限价不可下单——买入分支早有 price<=0
        守卫, 此处补齐清仓分支的同款防线。
        """
        p = prices.get(pos.ticker, pos.average_cost)
        if p <= 0:
            logger.warning(
                "清仓目标 %s 无有效价格(市价缺失, 建仓成本=%.4f 非正), 跳过该目标",
                pos.ticker, pos.average_cost,
            )
            return None
        return p

    @staticmethod
    def _liquidation_strategy_name(
        pos: Position, sell_signals: list[Signal], signals: list[Signal],
    ) -> str:
        """清仓目标的策略归因: 同标的 SELL 信号 > 本轮任一信号的策略名 > 语义常量。

        同一轮扫描的信号全部来自同一策略, 故任一信号的策略名即本轮策略;
        不得回退 sizer 类名(审计无法回溯策略, 2026-06-30 execution_records 实证)。
        """
        matched = next((s.strategy_name for s in sell_signals if s.symbol == pos.ticker), "")
        if matched:
            return matched
        any_name = next((s.strategy_name for s in signals if s.strategy_name), "")
        return any_name or LIQUIDATION_STRATEGY_NAME
