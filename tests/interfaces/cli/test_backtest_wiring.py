"""build_backtest_cross_section 测试 — DuckDB 源全市场宇宙(无随机500截断) + 离线基本面。"""

from datetime import datetime

import duckdb
import pytest

from src.domain.market.services.fundamental_registry import FundamentalRegistry
from src.domain.market.value_objects.suspension import StockStatusRegistry
from src.domain.market.value_objects.timeframe import Timeframe
from src.domain.portfolio.services.equal_weight_sizer import EqualWeightSizer
from src.domain.portfolio.services.sizers.fixed_ratio_sizer import FixedRatioSizer
from src.domain.strategy.registry import create_strategy
from src.infrastructure.config.settings import (
    AppSettings,
    PositionSizingSettings,
    RiskSettings,
    StrategySettings,
    SystemGateSettings,
)
from src.interfaces.cli._backtest_wiring import (
    assemble_backtest_runtime,
    build_backtest_cross_section,
    build_sizers_from_settings,
    parse_strategy_params,
    prepare_backtest_data,
    resolve_strategy_name,
)


def _seed(path, n_symbols=600):
    """造 >500 只 instruments + 当日基本面, 验证不被随机 500 截断。"""
    con = duckdb.connect(str(path))
    con.execute(
        "CREATE TABLE instruments(symbol VARCHAR, source VARCHAR, name VARCHAR, "
        "list_date DATE, delist_date DATE, updated_at TIMESTAMP)"
    )
    con.execute(
        """CREATE TABLE fundamental_snapshots(
        symbol VARCHAR, date DATE, source VARCHAR, name VARCHAR, list_date DATE,
        market_cap DOUBLE, roe_ttm DOUBLE, ocf_ttm DOUBLE, pe_ratio DOUBLE,
        pb_ratio DOUBLE, earnings_growth DOUBLE, revenue_growth DOUBLE)"""
    )
    syms = [f"{i:06d}.SZ" for i in range(n_symbols)]
    con.executemany(
        "INSERT INTO instruments VALUES (?,?,?,?,?,?)",
        [(s, "qmt", s, None, None, None) for s in syms],
    )
    con.executemany(
        "INSERT INTO fundamental_snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (s, "2024-01-02", "qmt", s, None, 1e9 + i, None, None, None, None, None, None)
            for i, s in enumerate(syms)
        ],
    )
    con.close()


def test_duckdb_source_full_universe_no_500_cap(tmp_path):
    db = tmp_path / "m.duckdb"
    _seed(db, n_symbols=600)
    registry, universe = build_backtest_cross_section(
        "DuckDBHistoryDataFetcher", "2024-01-01", "2024-01-31",
        config_symbols=["000852.SH"], db_path=str(db),
    )
    assert len(universe) == 600  # 未被随机 500 截断
    assert len(registry.get_all_at_date(datetime(2024, 1, 2))) == 600


def _seed_akshare_delisted(path, n=3):
    """追加 akshare 源退市股(与 qmt 宇宙不重叠), 验证 include_sources 开关。"""
    con = duckdb.connect(str(path))
    syms = [f"9{i:05d}.SH" for i in range(n)]
    con.executemany(
        "INSERT INTO instruments VALUES (?,?,?,?,?,?)",
        [(s, "akshare", s, None, "2023-06-01", None) for s in syms],
    )
    con.executemany(
        "INSERT INTO fundamental_snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [(s, "2024-01-02", "akshare", s, None, 5e8, 0.1, 1e7, None, None, None, None)
         for s in syms],
    )
    con.close()


def test_include_sources_default_excludes_akshare(tmp_path):
    db = tmp_path / "m.duckdb"
    _seed(db, n_symbols=10)
    _seed_akshare_delisted(db, n=3)
    _, universe = build_backtest_cross_section(
        "DuckDBHistoryDataFetcher", "2024-01-01", "2024-01-31",
        config_symbols=[], db_path=str(db),
    )
    assert len(universe) == 10  # 默认行为零变化: akshare 源不进宇宙


def test_include_sources_extends_universe_with_delisted(tmp_path):
    db = tmp_path / "m.duckdb"
    _seed(db, n_symbols=10)
    _seed_akshare_delisted(db, n=3)
    registry, universe = build_backtest_cross_section(
        "DuckDBHistoryDataFetcher", "2024-01-01", "2024-01-31",
        config_symbols=[], db_path=str(db),
        include_sources=("qmt", "akshare"),
    )
    assert len(universe) == 13
    assert "900000.SH" in universe
    day_rows = registry.get_all_at_date(datetime(2024, 1, 2))
    assert any(s.symbol == "900000.SH" and s.roe_ttm == 0.1 for s in day_rows)


def test_max_universe_explicit_cap(tmp_path):
    db = tmp_path / "m.duckdb"
    _seed(db, n_symbols=600)
    _, universe = build_backtest_cross_section(
        "DuckDBHistoryDataFetcher", "2024-01-01", "2024-01-31",
        config_symbols=[], db_path=str(db), max_universe=100,
    )
    assert len(universe) <= 100


class _FakeFetcher:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.closed = False
        self.fetched: list[str] = []

    def fetch_history_bars(self, symbol: str, timeframe: Timeframe, start_date: str, end_date: str):
        self.fetched.append(symbol)
        if self.fail:
            raise RuntimeError("boom")
        return []

    def close(self) -> None:
        self.closed = True


class TestUnifiedBacktestWiring:
    """1130-config-and-wiring: 统一回测装配根契约测试。"""

    def test_resolve_strategy_name_maps_class_and_registry_names(self):
        assert resolve_strategy_name("DualMaStrategy") == "dual_ma"
        assert resolve_strategy_name("MicroValueStrategy") == "micro_value"
        assert resolve_strategy_name("MultiFactorStrategy") == "multi_factor"
        assert resolve_strategy_name("micro_value") == "micro_value"

    def test_parse_strategy_params_coerces_numbers_and_bools(self):
        parsed = parse_strategy_params("micro_value.top_n=20,multi_factor.alpha=0.25,dual_ma.fast=true,x.tag=v1")
        assert parsed == {
            "micro_value": {"top_n": 20},
            "multi_factor": {"alpha": 0.25},
            "dual_ma": {"fast": True},
            "x": {"tag": "v1"},
        }
        assert isinstance(parsed["micro_value"]["top_n"], int)

    def test_build_sizers_honors_equal_weight_and_keeps_single_fixed_ratio(self):
        settings = AppSettings(
            strategy=StrategySettings(name="MicroValueStrategy", top_n=20),
            position_sizing=PositionSizingSettings(type="EqualWeightSizer", ratio=0.15),
        )
        single_sizer, cs_sizer = build_sizers_from_settings(settings)
        assert isinstance(single_sizer, FixedRatioSizer)
        assert single_sizer.ratio == 0.15
        assert isinstance(cs_sizer, EqualWeightSizer)
        assert cs_sizer._n_symbols == 20

    def test_assemble_runtime_wires_equal_weight_risk_index_and_status_registry(self):
        settings = AppSettings(
            strategy=StrategySettings(name="MicroValueStrategy", top_n=15),
            position_sizing=PositionSizingSettings(type="EqualWeightSizer"),
            risk=RiskSettings(system_gate=SystemGateSettings(index_symbol="000852.SH", ma_period=20)),
        )
        fake_fetcher = _FakeFetcher()
        fake_status = StockStatusRegistry()
        fake_reg = FundamentalRegistry()

        runtime = assemble_backtest_runtime(
            strategy=create_strategy("micro_value", {"top_n": 15}),
            need_cross_section=True,
            symbols=["000001.SZ"],
            start_date="2024-01-01",
            end_date="2024-06-30",
            initial_capital=146_000.0,
            history_fetcher_type="DuckDBHistoryDataFetcher",
            settings=settings,
            single_strategy_only=False,
            fetcher_builder=lambda *_: fake_fetcher,
            cross_section_builder=lambda *_, **__: (fake_reg, ["000001.SZ", "600000.SH"]),
            status_loader=lambda **_: fake_status,
        )

        # 混合对比场景: 单标的 runner 用 FixedRatioSizer, 截面 runner 用 EqualWeightSizer
        bar_runner = runtime.app._build_runner(create_strategy("dual_ma"))
        cs_runner = runtime.app._build_runner(create_strategy("micro_value"))
        assert isinstance(bar_runner.sizer, FixedRatioSizer)
        assert isinstance(cs_runner.sizer, EqualWeightSizer)
        assert runtime.trade_gateway._stock_status_registry is fake_status
        assert runtime.app.risk_settings is settings.risk
        assert "000852.SH" in runtime.data_symbols
        assert runtime.backtest_symbols == ["000001.SZ", "600000.SH"]

        prepare_backtest_data(runtime, Timeframe.DAY_1, "2024-01-01", "2024-06-30")
        assert fake_fetcher.closed is True
        assert set(fake_fetcher.fetched) == {"000001.SZ", "600000.SH", "000852.SH"}

    def test_prepare_backtest_data_closes_fetcher_even_on_failure(self):
        failing_fetcher = _FakeFetcher(fail=True)
        runtime = assemble_backtest_runtime(
            strategy=create_strategy("dual_ma"),
            need_cross_section=False,
            symbols=["000001.SZ"],
            start_date="2024-01-01",
            end_date="2024-06-30",
            initial_capital=100_000.0,
            history_fetcher_type="DuckDBHistoryDataFetcher",
            settings=None,
            fetcher_builder=lambda *_: failing_fetcher,
            status_loader=lambda **_: StockStatusRegistry(),
        )
        with pytest.raises(RuntimeError, match="boom"):
            prepare_backtest_data(runtime, Timeframe.DAY_1, "2024-01-01", "2024-06-30")
        assert failing_fetcher.closed is True

    def test_assemble_runtime_wires_stored_feature_source_when_cross_section_uses_bar_history(
        self, tmp_path, monkeypatch
    ):
        """1201-backtest-engine-speedup: 多因子截面回测自动从 market.duckdb 挂载 StoredFeatureSource。"""
        import pandas as pd

        from src.domain.market.services.feature_engine import FEATURE_COLUMNS, FEATURE_VERSION
        from src.domain.market.services.snapshot_feature_source import StoredFeatureSource
        from src.infrastructure.persistence.market_data_store import MarketDataStore

        db = tmp_path / "feat.duckdb"
        with MarketDataStore(str(db), read_only=False) as store:
            row = {col: 0.01 for col in FEATURE_COLUMNS}
            row["symbol"] = "000001.SZ"
            row["date"] = pd.Timestamp("2024-01-03")
            store.upsert_features_df(pd.DataFrame([row]), FEATURE_VERSION)

        monkeypatch.setenv("GHQ_MARKET_DB", str(db))
        runtime = assemble_backtest_runtime(
            strategy=create_strategy("multi_factor", {"top_n": 2}),
            need_cross_section=True,
            symbols=["000001.SZ"],
            start_date="2024-01-01",
            end_date="2024-01-31",
            initial_capital=100_000.0,
            history_fetcher_type="DuckDBHistoryDataFetcher",
            fetcher_builder=lambda *_: _FakeFetcher(),
            cross_section_builder=lambda *_, **__: (FundamentalRegistry(), ["000001.SZ"]),
            status_loader=lambda **_: StockStatusRegistry(),
        )
        assert isinstance(runtime.app.feature_source, StoredFeatureSource)
