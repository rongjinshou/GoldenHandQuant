"""factor-test CLI 接线测试：全部数据/存储边界隔离，不访问生产库或 SDK。

默认 DB 快路径走列式向量化引擎(prepare_panel + run_batch_panel, B8);
--no-store 回退对象路径(prepare_snapshots + run_batch)。
"""

import argparse
import builtins
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest
from pytest_mock import MockerFixture

from src.application.factor_test_app import FactorTestAppService
from src.domain.market.services.feature_engine import FEATURE_VERSION
from src.domain.strategy.factor_test.factor_catalog import resolve_factors
from src.domain.strategy.factor_test.panel import FactorPanel
from src.domain.strategy.factor_test.verdict import FactorVerdict
from src.interfaces.cli.commands._data_wiring import DataWiring
from src.interfaces.cli.commands.factor_test import run_factor_test


def _args(**overrides: object) -> argparse.Namespace:
    base = dict(
        factors="F01", start_date="2021-01-01", end_date="2025-12-31",
        split_date=None, num_layers=5, rebalance_days=1, output=None,
        config="nonexistent.yaml",
    )
    base.update(overrides)
    return argparse.Namespace(**base)


@dataclass(slots=True, kw_only=True)
class _MemoryVerdicts:
    calls: list[tuple[str, dict, list[dict]]] = field(default_factory=list)

    def insert_verdicts(self, run_id: str, params: dict, rows: list[dict]) -> None:
        self.calls.append((run_id, params, rows))


@dataclass(slots=True, kw_only=True)
class _CLIContext:
    wiring: DataWiring
    store: _MemoryVerdicts
    symbols: list[str]
    panel: FactorPanel
    snapshots: dict[str, list[object]]
    returns: dict[str, dict[str, float]]
    prices: dict[str, dict[str, float]]
    verdict: FactorVerdict
    service: Mock
    service_cls: Mock
    build_wiring: Mock
    resolve_universe: Mock


@pytest.fixture
def cli(mocker: MockerFixture) -> Iterator[_CLIContext]:
    """替换公共装配入口；额外哨兵使遗漏的真实 I/O 立即失败，不能被降级逻辑吞掉。"""
    store = _MemoryVerdicts()
    symbols = ["600000.SH", "000001.SZ", "000002.SZ"]
    wiring = DataWiring(
        store=object(), market_data=object(), history_fetcher=object(),  # type: ignore[arg-type]
        fundamental_fetcher=object(), source="fixture", config_symbols=symbols,
        research_store=store,  # type: ignore[arg-type]
    )
    panel = FactorPanel(pd.DataFrame({
        "date": pd.to_datetime(["2021-01-04"]), "symbol": [symbols[0]], "exec_close": [10.0],
    }))
    snapshots = {"2021-01-04": [object()]}
    returns = {"2021-01-04": {symbols[0]: 0.01}}
    prices = {"2021-01-04": {symbols[0]: 10.0}}
    verdict = FactorVerdict(
        factor_id="F01", factor_name="小市值", expression="-market_cap",
        ic_mean=0.02, ir=0.3, ic_positive_rate=0.6, monotonicity_score=0.8,
        long_short_return=0.1, score=80.0, grade="A", passed=True, reasons=["fixture verdict"],
    )
    service = Mock(spec_set=FactorTestAppService)
    service.prepare_panel.return_value = panel
    service.prepare_snapshots.return_value = (snapshots, returns, prices)
    service.run_batch_panel.return_value = [SimpleNamespace(verdict=verdict)]
    service.run_batch.return_value = [SimpleNamespace(verdict=verdict)]
    context = _CLIContext(
        wiring=wiring, store=store, symbols=symbols, panel=panel, snapshots=snapshots,
        returns=returns, prices=prices, verdict=verdict, service=service,
        service_cls=mocker.patch("src.application.factor_test_app.FactorTestAppService", return_value=service),
        build_wiring=mocker.patch(
            "src.interfaces.cli.commands._data_wiring.build_data_wiring", return_value=wiring,
        ),
        resolve_universe=mocker.patch(
            "src.interfaces.cli.commands._data_wiring.resolve_universe", return_value=symbols,
        ),
    )
    real_store = mocker.patch(
        "src.infrastructure.persistence.market_data_store.MarketDataStore",
        side_effect=AssertionError("CLI 单测禁止构造真实 MarketDataStore"),
    )
    real_research_store = mocker.patch(
        "src.infrastructure.persistence.research_store.ResearchStore",
        side_effect=AssertionError("CLI 单测禁止构造真实 ResearchStore"),
    )
    real_connect = mocker.patch("duckdb.connect", side_effect=AssertionError("CLI 单测禁止连接 DuckDB"))
    original_import = builtins.__import__
    forbidden_imports: list[str] = []

    def guarded_import(
        name: str, globals: dict | None = None, locals: dict | None = None,
        fromlist: Sequence[str] = (), level: int = 0,
    ) -> ModuleType:
        is_gateway = name.startswith("src.infrastructure.gateway") or (
            name == "src.infrastructure" and "gateway" in (fromlist or ())
        )
        if is_gateway or name.split(".")[0] in {"xtquant", "tushare", "akshare"}:
            forbidden_imports.append(name)
            raise AssertionError(f"CLI 单测禁止导入真实行情 SDK/网关: {name}")
        return original_import(name, globals, locals, fromlist, level)

    mocker.patch("builtins.__import__", side_effect=guarded_import)
    yield context

    # 即使生产代码 catch Exception 降级，真实 I/O 尝试仍必须使测试失败。
    real_store.assert_not_called()
    real_research_store.assert_not_called()
    real_connect.assert_not_called()
    assert forbidden_imports == []


def _assert_wiring_and_persistence(cli: _CLIContext, args: argparse.Namespace) -> None:
    use_store = not getattr(args, "no_store", False)
    refresh = bool(getattr(args, "refresh", False))
    cli.build_wiring.assert_called_once_with(
        args.config,
        force_online=refresh or not use_store,
        write_market=refresh and use_store,
        include_research_store=True,
    )
    cli.resolve_universe.assert_called_once_with(cli.wiring)
    cli.service_cls.assert_called_once_with(
        history_fetcher=cli.wiring.history_fetcher,
        fundamental_fetcher=cli.wiring.fundamental_fetcher,
        market_data=cli.wiring.market_data if use_store else None,
    )
    common = dict(
        hypotheses=resolve_factors(args.factors), test_period=(args.start_date, args.end_date),
        split_date=args.split_date, num_layers=args.num_layers, rebalance_days=args.rebalance_days,
        objective=getattr(args, "objective", "long_short"), cost_rate=getattr(args, "cost_rate", 0.003),
    )
    if use_store:
        cli.service.run_batch_panel.assert_called_once_with(panel=cli.panel, **common)
    else:
        cli.service.run_batch.assert_called_once_with(
            snapshots_by_date=cli.snapshots, returns_by_date=cli.returns, prices_by_date=cli.prices, **common,
        )

    assert len(cli.store.calls) == 1
    run_id, params, rows = cli.store.calls[0]
    assert isinstance(run_id, str) and run_id
    assert params == {
        "start": args.start_date, "end": args.end_date, "split": args.split_date,
        "rebalance_days": args.rebalance_days, "num_layers": args.num_layers,
        "objective": common["objective"], "cost_rate": common["cost_rate"],
        "feature_version": FEATURE_VERSION, "universe_count": len(cli.symbols),
        "store_path": "db" if use_store else "memory",
    }
    assert len(rows) == 1
    assert rows[0]["factor_id"] == cli.verdict.factor_id
    assert rows[0]["ic_mean"] == cli.verdict.ic_mean
    assert rows[0]["passed"] is True
    assert rows[0]["reasons"] == cli.verdict.reasons
    assert rows[0]["objective"] == cli.verdict.objective


class TestFactorTestCLI:
    def test_db_path_calls_vectorized(self, cli: _CLIContext) -> None:
        """默认(DB)路径调用 prepare_panel + run_batch_panel(列式向量化)。"""
        args = _args(factors="F01,F02")

        run_factor_test(args)

        cli.service.prepare_panel.assert_called_once_with(cli.symbols, args.start_date, args.end_date)
        cli.service.prepare_snapshots.assert_not_called()
        cli.service.run_batch.assert_not_called()
        _assert_wiring_and_persistence(cli, args)

    def test_no_store_calls_object_path(self, cli: _CLIContext) -> None:
        """--no-store 回退对象路径 prepare_snapshots + run_batch。"""
        args = _args(no_store=True)

        run_factor_test(args)

        cli.service.prepare_snapshots.assert_called_once_with(cli.symbols, args.start_date, args.end_date)
        cli.service.prepare_panel.assert_not_called()
        cli.service.run_batch_panel.assert_not_called()
        _assert_wiring_and_persistence(cli, args)

    def test_passes_rebalance_days(self, cli: _CLIContext) -> None:
        """--rebalance-days 应透传给 run_batch_panel。"""
        args = _args(rebalance_days=5, num_layers=7, config="fixture-backtest.yaml")

        run_factor_test(args)

        cli.service.prepare_panel.assert_called_once_with(cli.symbols, args.start_date, args.end_date)
        _assert_wiring_and_persistence(cli, args)

    def test_passes_objective_and_cost_rate(self, cli: _CLIContext) -> None:
        """--objective/--cost-rate 应透传给 run_batch_panel。"""
        args = _args(
            end_date="2026-06-11", split_date="2024-06-30", rebalance_days=5,
            objective="long_only", cost_rate=0.005,
        )
        cli.verdict = replace(cli.verdict, objective="long_only")
        cli.service.run_batch_panel.return_value = [SimpleNamespace(verdict=cli.verdict)]

        run_factor_test(args)

        cli.service.prepare_panel.assert_called_once_with(cli.symbols, args.start_date, args.end_date)
        _assert_wiring_and_persistence(cli, args)

    def test_refresh_flag_enables_write_market_and_online_wiring(self, cli: _CLIContext) -> None:
        """显式 --refresh 时才请求 write_market=True 与在线源，默认只读不加锁。"""
        args = _args(refresh=True)

        run_factor_test(args)

        cli.service.prepare_panel.assert_called_once_with(cli.symbols, args.start_date, args.end_date)
        _assert_wiring_and_persistence(cli, args)
