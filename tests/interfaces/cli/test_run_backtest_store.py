"""store_backtest_reports 可复现元数据测试（C2 + 1130-storage-split）。"""

import json
from datetime import datetime

from src.domain.backtest.entities.backtest_report import BacktestReport
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.timeframe import Timeframe
from src.infrastructure.persistence.market_data_store import MarketDataStore
from src.infrastructure.persistence.research_store import ResearchStore
from src.interfaces.cli.run_backtest import store_backtest_reports


def _report() -> BacktestReport:
    return BacktestReport(
        start_date=datetime(2024, 1, 1), end_date=datetime(2024, 6, 30),
        initial_capital=100000.0, final_capital=110000.0,
        total_return=0.1, annualized_return=0.2, max_drawdown=0.05,
        win_rate=0.6, profit_loss_ratio=1.5, trade_count=10,
        strategy_name="micro_value",
    )


class TestReproducibilityMetadata:
    def test_params_enriched_with_repro_block(self, tmp_path, monkeypatch):
        market_db = str(tmp_path / "m.duckdb")
        research_db = str(tmp_path / "r.db")
        with MarketDataStore(market_db, read_only=False) as ms:
            ms.upsert_bars([
                Bar(
                    symbol="000001.SZ",
                    timeframe=Timeframe.DAY_1,
                    timestamp=datetime(2024, 1, 2),
                    open=10.0, high=10.5, low=9.8, close=10.2,
                    volume=1000.0, prev_close=10.0,
                )
            ], "qmt")

        monkeypatch.setenv("GHQ_MARKET_DB", market_db)
        monkeypatch.setenv("GHQ_RESEARCH_DB", research_db)
        monkeypatch.delenv("GHQ_NO_STORE", raising=False)

        store_backtest_reports([_report()], params={"source": "unit-test"})

        with ResearchStore(research_db, read_only=True) as store:
            runs = store.load_backtest_runs()
        assert len(runs) == 1
        raw = runs[0]["strategies"][0]["params"]
        params = json.loads(raw) if isinstance(raw, str) else raw
        repro = params["repro"]
        assert repro["feature_version"] >= 1
        assert "git_sha" in repro
        assert "git_dirty" in repro
        assert repro["bars_rows"] == 1
        assert repro["bars_max_date"] == "2024-01-02"
        assert params["survivorship"] == "unspecified"
        assert params["source"] == "unit-test"

    def test_caller_survivorship_is_kept_when_market_db_absent(self, tmp_path, monkeypatch):
        research_db = str(tmp_path / "r.db")
        monkeypatch.setenv("GHQ_MARKET_DB", str(tmp_path / "absent.duckdb"))
        monkeypatch.setenv("GHQ_RESEARCH_DB", research_db)
        monkeypatch.delenv("GHQ_NO_STORE", raising=False)

        store_backtest_reports(
            [_report()], params={"survivorship": "qmt+akshare(含退市)"})

        with ResearchStore(research_db, read_only=True) as store:
            runs = store.load_backtest_runs()
        raw = runs[0]["strategies"][0]["params"]
        params = json.loads(raw) if isinstance(raw, str) else raw
        assert params["survivorship"] == "qmt+akshare(含退市)"
        assert params["repro"]["bars_rows"] is None
