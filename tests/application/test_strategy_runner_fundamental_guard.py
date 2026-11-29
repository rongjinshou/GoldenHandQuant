"""缺基本面与合法空目标的边界：全部使用内存行情/账户，不接数据源。"""

from datetime import datetime, timedelta

import pytest
from pytest_mock import MockerFixture

from src.application.backtest_app import BacktestAppService
from src.application.data_health import DataHealthError
from src.application.strategy_runner import CrossSectionalStrategyRunner, DayContext
from src.domain.account.entities.position import Position
from src.domain.backtest.services.performance_evaluator import PerformanceEvaluator
from src.domain.market.services.fundamental_registry import FundamentalRegistry
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.fundamental_snapshot import FundamentalSnapshot
from src.domain.market.value_objects.timeframe import Timeframe
from src.domain.portfolio.services.equal_weight_sizer import EqualWeightSizer
from src.domain.strategy.services.strategies.micro_value_strategy import MicroValueStrategy
from src.domain.trade.value_objects.order_direction import OrderDirection
from src.infrastructure.mock.mock_market import MockMarketGateway
from src.infrastructure.mock.mock_trade import MockTradeGateway

DAY = datetime(2024, 6, 11)  # 周二，非空仓月
SYMBOL = "600000.SH"


def _fund(day: datetime, *, symbol: str = SYMBOL, name: str = "公司") -> FundamentalSnapshot:
    return FundamentalSnapshot(
        symbol=symbol, date=day, name=name, list_date=datetime(2000, 1, 1),
        market_cap=999_000_000.0, roe_ttm=0.15, ocf_ttm=1e8,
    )


def _bar(day: datetime, close: float = 10.0) -> Bar:
    return Bar(
        symbol=SYMBOL, timeframe=Timeframe.DAY_1, timestamp=day,
        open=close, high=close * 1.02, low=close * 0.98, close=close,
        volume=1e6, prev_close=close, unadjusted_close=close,
    )


def _runner(
    registry: FundamentalRegistry | None, *, prior_close: float = 10.0,
) -> tuple[CrossSectionalStrategyRunner, MockTradeGateway]:
    market = MockMarketGateway()
    market.load_bars([_bar(DAY - timedelta(days=1), prior_close), _bar(DAY)])
    market.set_current_time(DAY)
    trade = MockTradeGateway(market, initial_capital=1_000_000)
    runner = CrossSectionalStrategyRunner(
        strategy=MicroValueStrategy(top_n=1), sizer=EqualWeightSizer(n_symbols=1),
        market_gateway=market, trade_gateway=trade, fundamental_registry=registry,
    )
    return runner, trade


def _context() -> DayContext:
    return DayContext(current_time=DAY, symbols=[SYMBOL], base_timeframe=Timeframe.DAY_1)


@pytest.mark.parametrize("registry_case", ["today", "future", "empty", "absent"])
@pytest.mark.parametrize("needs_features", [False, True])
def test_missing_history_rejects_before_strategy_or_sizing(
    registry_case: str, needs_features: bool, mocker: MockerFixture,
) -> None:
    registry = FundamentalRegistry() if registry_case != "absent" else None
    if registry_case in ("today", "future"):
        registry.add(_fund(DAY + timedelta(days=registry_case == "future")))
    runner, _ = _runner(registry)
    mocker.patch.object(MicroValueStrategy, "uses_bar_history", new_callable=mocker.PropertyMock,
                        return_value=needs_features)
    strategy = mocker.spy(runner.strategy, "generate_cross_sectional_signals")
    features = mocker.spy(runner.feature_source, "features_for")
    sizing = mocker.spy(runner.sizer, "calculate_targets")

    with pytest.raises(DataHealthError, match="历史基本面"):
        runner.evaluate(_context())

    strategy.assert_not_called()
    features.assert_not_called()
    sizing.assert_not_called()


@pytest.mark.parametrize("prior_close", [10.0, 9.0], ids=["normal", "stop-loss"])
def test_missing_history_cannot_liquidate_existing_position(prior_close: float, mocker: MockerFixture) -> None:
    registry = FundamentalRegistry()
    registry.add(_fund(DAY))
    runner, trade = _runner(registry, prior_close=prior_close)
    position = Position(
        account_id=trade.asset.account_id, ticker=SYMBOL, total_volume=1000,
        available_volume=1000, average_cost=10.0,
    )
    trade.positions[SYMBOL] = position
    sizing = mocker.spy(runner.sizer, "calculate_targets")
    risk = mocker.spy(runner.risk_signal_gen, "evaluate")

    with pytest.raises(DataHealthError):
        runner.evaluate(_context())

    sizing.assert_not_called()
    risk.assert_not_called()
    assert position.total_volume == position.available_volume == 1000
    assert trade.list_orders() == []


def test_history_with_no_market_intersection_rejects_instead_of_empty_target(mocker: MockerFixture) -> None:
    registry = FundamentalRegistry()
    registry.add(_fund(DAY - timedelta(days=1), symbol="600001.SH"))
    runner, _ = _runner(registry)
    strategy = mocker.spy(runner.strategy, "generate_cross_sectional_signals")
    sizing = mocker.spy(runner.sizer, "calculate_targets")

    with pytest.raises(DataHealthError, match="截面为空"):
        runner.evaluate(_context())

    strategy.assert_not_called()
    sizing.assert_not_called()


def test_valid_history_filtered_to_empty_still_allows_liquidation() -> None:
    registry = FundamentalRegistry()
    registry.add(_fund(DAY - timedelta(days=1), name="ST 公司"))
    runner, trade = _runner(registry)
    trade.positions[SYMBOL] = Position(
        account_id=trade.asset.account_id, ticker=SYMBOL, total_volume=1000,
        available_volume=1000, average_cost=10.0,
    )

    targets, _ = runner.evaluate(_context())

    assert [(t.symbol, t.direction, t.volume) for t in targets] == [(SYMBOL, OrderDirection.SELL, 1000)]


def test_today_alias_preserving_history_keeps_same_nonempty_targets() -> None:
    registry = FundamentalRegistry()
    registry.add(_fund(DAY - timedelta(days=1)))
    runner, _ = _runner(registry)
    before, _ = runner.evaluate(_context())
    registry.alias_date(DAY - timedelta(days=1), DAY)

    after, _ = runner.evaluate(_context())

    assert before == after
    assert before and before[0].direction == OrderDirection.BUY


def test_first_bar_warms_up_then_backtest_can_trade_with_prior_fundamentals() -> None:
    start = DAY - timedelta(days=1)
    market = MockMarketGateway()
    market.load_bars([_bar(start), _bar(DAY)])
    registry = FundamentalRegistry()
    registry.load_snapshots([_fund(start), _fund(DAY)])
    trade = MockTradeGateway(market, initial_capital=1_000_000)
    app = BacktestAppService(
        market_gateway=market, trade_gateway=trade, strategy=MicroValueStrategy(top_n=1),
        sizer=EqualWeightSizer(n_symbols=1), fundamental_registry=registry,
        evaluator=PerformanceEvaluator(),
    )

    report = app.run_backtest([SYMBOL], start_date=start, end_date=DAY)[0]

    assert len(report.snapshots) == 2
    assert report.trade_count > 0
    assert report.snapshots[0].total_asset == 1_000_000
    assert all(t.execute_at == DAY for t in trade.list_trade_records())


def test_backtest_with_execution_window_and_no_history_fails_instead_of_reporting() -> None:
    registry = FundamentalRegistry()
    registry.add(_fund(DAY))
    runner, trade = _runner(registry)
    app = BacktestAppService(
        market_gateway=runner.market_gateway, trade_gateway=trade, strategy=runner.strategy,
        sizer=runner.sizer, fundamental_registry=registry, evaluator=PerformanceEvaluator(),
    )

    with pytest.raises(DataHealthError):
        app.run_backtest([SYMBOL], start_date=DAY, end_date=DAY)

    assert trade.list_orders() == []
