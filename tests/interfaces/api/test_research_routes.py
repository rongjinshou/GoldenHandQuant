"""/api/research/* 端点测试 — 双库隔离（market.duckdb 只读 + research.db WAL）与锁冲突降级。"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.domain.backtest.entities.backtest_report import BacktestReport
from src.domain.market.services.feature_engine import FEATURE_COLUMNS, FEATURE_VERSION
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.timeframe import Timeframe
from src.infrastructure.persistence.backtest_run_mapper import build_backtest_run_row
from src.infrastructure.persistence.market_data_store import MarketDataStore
from src.infrastructure.persistence.research_store import ResearchStore
from src.interfaces.api.app import app


def _bar(symbol: str, date: str, close: float) -> Bar:
    return Bar(
        symbol=symbol,
        timeframe=Timeframe.DAY_1,
        timestamp=datetime.strptime(date, "%Y-%m-%d"),
        open=close - 0.5, high=close + 1, low=close - 1, close=close,
        volume=1000.0, prev_close=close,
    )


def _feature_df(symbol: str, date: str) -> pd.DataFrame:
    row = dict.fromkeys(FEATURE_COLUMNS)
    row.update({
        "symbol": symbol, "date": date,
        "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0,
        "volume": 100.0, "prev_close": 1.0, "exec_close": 1.1,
        "return_20d": 0.05, "volatility_20d": 0.02,
    })
    return pd.DataFrame([row])


def _verdict_rows() -> list[dict]:
    return [{
        "factor_id": "F04", "factor_name": "低波动", "expression": "0 - volatility_20d",
        "ic_mean": 0.05, "ir": 0.31, "ic_positive_rate": 0.62,
        "monotonicity_score": 1.0, "long_short_return": 0.15,
        "score": 88.0, "grade": "A",
        "oos_ic_mean": 0.05, "oos_ir": 0.3, "oos_long_short_return": -0.01,
        "passed": False, "reasons": ["样本外多空收益<=0"],
    }]


def _sample_report() -> BacktestReport:
    return BacktestReport(
        start_date=datetime(2024, 1, 1), end_date=datetime(2024, 12, 31),
        initial_capital=100000.0, final_capital=112000.0,
        total_return=0.12, annualized_return=0.12, max_drawdown=0.08,
        win_rate=0.55, profit_loss_ratio=1.6, trade_count=42,
        dates=[datetime(2024, 1, 2), datetime(2024, 1, 3)],
        equity_curve=[100000.0, 100500.0], daily_returns=[0.0, 0.005],
        strategy_name="dual_ma",
    )


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    market_db = str(tmp_path / "m.duckdb")
    research_db = str(tmp_path / "r.db")
    monkeypatch.setenv("GHQ_MARKET_DB", market_db)
    monkeypatch.setenv("GHQ_RESEARCH_DB", research_db)

    with MarketDataStore(market_db, read_only=False) as ms:
        ms.upsert_instruments(
            [{"symbol": "000001.SZ", "name": "平安银行",
              "list_date": "1991-04-03", "delist_date": None}],
            "qmt",
        )
        ms.upsert_bars(
            [_bar("000001.SZ", f"2024-01-{d:02d}", 10.0 + d) for d in range(2, 12)], "qmt"
        )
        ms.upsert_features_df(
            _feature_df("000001.SZ", "2024-01-05"), feature_version=FEATURE_VERSION
        )

    with ResearchStore(research_db, read_only=False) as rs:
        rs.insert_verdicts("r1", {"start": "2021-01-01"}, _verdict_rows())

    yield TestClient(app)


class TestOverview:
    def test_overview(self, client: TestClient):
        resp = client.get("/api/research/overview")
        assert resp.status_code == 200
        body = resp.json()
        assert body["db_exists"] is True
        assert body["market_refreshing"] is False
        assert body["feature_version"] == FEATURE_VERSION
        assert body["tables"]["bars"]["rows"] == 10
        assert body["tables"]["bars"]["symbols"] == 1
        assert body["verdict_runs"] == 1

    def test_empty_db_overview_zero(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        market_db = str(tmp_path / "empty.duckdb")
        MarketDataStore(market_db, read_only=False).close()
        monkeypatch.setenv("GHQ_MARKET_DB", market_db)
        monkeypatch.setenv("GHQ_RESEARCH_DB", str(tmp_path / "absent.db"))

        resp = TestClient(app).get("/api/research/overview")
        assert resp.status_code == 200
        body = resp.json()
        assert body["tables"]["bars"]["rows"] == 0
        assert body["verdict_runs"] == 0


class TestVerdictsEndpoint:
    def test_verdicts_grouped(self, client: TestClient):
        resp = client.get("/api/research/verdicts")
        assert resp.status_code == 200
        runs = resp.json()["runs"]
        assert len(runs) == 1
        assert runs[0]["run_id"] == "r1"
        f = runs[0]["factors"][0]
        assert f["factor_id"] == "F04"
        assert f["passed"] is False
        assert f["reasons"] == ["样本外多空收益<=0"]


class TestBacktests:
    def test_empty_db_returns_empty_runs(self, client: TestClient):
        assert client.get("/api/research/backtests").json() == {"runs": []}

    def test_returns_runs_with_parsed_curve(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        research_db = str(tmp_path / "bt.db")
        monkeypatch.setenv("GHQ_RESEARCH_DB", research_db)
        with ResearchStore(research_db) as rs:
            rs.insert_backtest_runs([
                build_backtest_run_row(_sample_report(), run_id="r1", params={"timeframe": "1d"})
            ])

        runs = TestClient(app).get("/api/research/backtests").json()["runs"]
        assert runs[0]["run_id"] == "r1"
        strategy = runs[0]["strategies"][0]
        assert strategy["equity_curve"]["values"] == [100000.0, 100500.0]
        assert strategy["params"] == {"timeframe": "1d"}

    def test_slim_list_omits_heavy_curves_and_detail_endpoint_loads_on_demand(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        """1201-dashboard-slim (债 D5): include_detail=false 跳过曲线/成交大字段，/backtests/{run_id} 按需取全量。"""
        research_db = str(tmp_path / "bt_slim.db")
        monkeypatch.setenv("GHQ_RESEARCH_DB", research_db)
        with ResearchStore(research_db) as rs:
            rs.insert_backtest_runs([
                build_backtest_run_row(_sample_report(), run_id="r-slim", params={"timeframe": "1d"})
            ])

        tc = TestClient(app)
        slim_runs = tc.get("/api/research/backtests", params={"include_detail": "false"}).json()["runs"]
        assert len(slim_runs) == 1
        slim_strat = slim_runs[0]["strategies"][0]
        assert slim_strat["total_return"] == pytest.approx(0.12)
        assert slim_strat["equity_curve"] == {}
        assert slim_strat["trades"] == []

        detail_resp = tc.get("/api/research/backtests/r-slim")
        assert detail_resp.status_code == 200
        full_strat = detail_resp.json()["run"]["strategies"][0]
        assert full_strat["equity_curve"]["values"] == [100000.0, 100500.0]

        assert tc.get("/api/research/backtests/nonexistent").status_code == 404


class TestSymbols:
    def test_prefix_search(self, client: TestClient):
        resp = client.get("/api/research/symbols", params={"q": "000"})
        assert resp.status_code == 200
        assert resp.json() == [{"symbol": "000001.SZ", "name": "平安银行"}]

    def test_name_search(self, client: TestClient):
        resp = client.get("/api/research/symbols", params={"q": "平安"})
        assert resp.json()[0]["symbol"] == "000001.SZ"

    def test_no_match(self, client: TestClient):
        resp = client.get("/api/research/symbols", params={"q": "999"})
        assert resp.json() == []


class TestBars:
    def test_echarts_shape(self, client: TestClient):
        resp = client.get(
            "/api/research/bars/000001.SZ",
            params={"start": "2024-01-01", "end": "2024-12-31"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["dates"]) == len(body["ohlc"]) == len(body["volume"]) == 10
        assert body["dates"][0] == "2024-01-02"
        assert body["ohlc"][0] == [11.5, 12.0, 11.0, 13.0]

    def test_unknown_symbol_empty(self, client: TestClient):
        resp = client.get(
            "/api/research/bars/999999.SZ",
            params={"start": "2024-01-01", "end": "2024-12-31"},
        )
        assert resp.json()["dates"] == []


class TestFeatures:
    def test_series(self, client: TestClient):
        resp = client.get(
            "/api/research/features/000001.SZ",
            params={"names": "return_20d,volatility_20d",
                    "start": "2024-01-01", "end": "2024-12-31"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["dates"] == ["2024-01-05"]
        assert body["series"]["return_20d"] == [0.05]
        assert body["series"]["volatility_20d"] == [0.02]

    def test_unknown_feature_name_422(self, client: TestClient):
        resp = client.get(
            "/api/research/features/000001.SZ",
            params={"names": "not_a_feature"},
        )
        assert resp.status_code == 422


class TestDeleteBacktestRun:
    def test_delete_existing_run_returns_deleted_count_and_actually_removes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        research_db = str(tmp_path / "bt.db")
        monkeypatch.setenv("GHQ_RESEARCH_DB", research_db)
        with ResearchStore(research_db) as rs:
            rs.insert_backtest_runs([build_backtest_run_row(_sample_report(), run_id="r1", params={})])

        tc = TestClient(app)
        resp = tc.delete("/api/research/backtests/r1")
        assert resp.status_code == 200
        assert resp.json() == {"deleted": 1}
        assert tc.get("/api/research/backtests").json() == {"runs": []}

    def test_delete_nonexistent_run_returns_404(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        research_db = str(tmp_path / "bt.db")
        ResearchStore(research_db).close()
        monkeypatch.setenv("GHQ_RESEARCH_DB", research_db)

        resp = TestClient(app).delete("/api/research/backtests/does-not-exist")
        assert resp.status_code == 404

    def test_delete_when_db_missing_returns_404(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("GHQ_RESEARCH_DB", str(tmp_path / "nope.db"))
        resp = TestClient(app).delete("/api/research/backtests/r1")
        assert resp.status_code == 404


class TestDeleteVerdictRun:
    def test_delete_existing_run_returns_deleted_count_and_actually_removes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        research_db = str(tmp_path / "v.db")
        monkeypatch.setenv("GHQ_RESEARCH_DB", research_db)
        with ResearchStore(research_db) as rs:
            rs.insert_verdicts("r1", {}, _verdict_rows())

        tc = TestClient(app)
        resp = tc.delete("/api/research/verdicts/r1")
        assert resp.status_code == 200
        assert resp.json() == {"deleted": 1}
        assert tc.get("/api/research/verdicts").json() == {"runs": []}

    def test_delete_nonexistent_run_returns_404(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        research_db = str(tmp_path / "v.db")
        ResearchStore(research_db).close()
        monkeypatch.setenv("GHQ_RESEARCH_DB", research_db)

        resp = TestClient(app).delete("/api/research/verdicts/does-not-exist")
        assert resp.status_code == 404

    def test_delete_when_db_missing_returns_404(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("GHQ_RESEARCH_DB", str(tmp_path / "nope.db"))
        resp = TestClient(app).delete("/api/research/verdicts/r1")
        assert resp.status_code == 404


class TestConcurrencyAndLockDegradation:
    def test_concurrent_experiment_writes_and_market_reads_return_zero_503(
        self, client: TestClient, tmp_path: Path
    ):
        """AC-5: 后台回测/因子检验只读 market.duckdb + 写 research.db 时，API 全端点零 503。"""
        market_db = str(tmp_path / "m.duckdb")
        research_db = str(tmp_path / "r.db")
        statuses: list[int] = []
        errors: list[Exception] = []

        def background_research_task() -> None:
            try:
                with MarketDataStore(market_db, read_only=True) as ms, ResearchStore(
                    research_db, read_only=False
                ) as rs:
                    for i in range(15):
                        _ = ms.load_bars_df(["000001.SZ"], "2024-01-01", "2024-12-31", "qmt")
                        rs.insert_backtest_runs([
                            build_backtest_run_row(_sample_report(), run_id=f"bg-{i}", params={})
                        ])
                        rs.insert_verdicts(f"vd-{i}", {}, _verdict_rows())
            except Exception as exc:
                errors.append(exc)

        worker = threading.Thread(target=background_research_task)
        worker.start()
        for _ in range(15):
            statuses.append(client.get("/api/research/overview").status_code)
            statuses.append(client.get("/api/research/verdicts").status_code)
            statuses.append(client.get("/api/research/backtests").status_code)
            statuses.append(
                client.get(
                    "/api/research/bars/000001.SZ",
                    params={"start": "2024-01-01", "end": "2024-12-31"},
                ).status_code
            )
        worker.join()

        assert errors == []
        assert set(statuses) == {200}

    def test_external_etl_write_lock_degrades_overview_while_verdicts_stay_200(
        self, client: TestClient, tmp_path: Path
    ):
        """AC-5/D-6: 外部 data refresh 进程独占 market.duckdb 写锁期间，/verdicts 与
        /backtests 照常 200，/overview 优雅降级 market_refreshing=True，仅 /bars 返回 503。"""
        market_db = str(tmp_path / "m.duckdb")
        holder_code = (
            "import duckdb, sys, time; "
            f"con = duckdb.connect({market_db!r}, read_only=False); "
            "print('LOCKED', flush=True); "
            "sys.stdin.readline(); "
            "con.close()"
        )
        proc = subprocess.Popen(
            [sys.executable, "-s", "-c", holder_code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdout is not None
            ready = ""
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                ready = proc.stdout.readline().strip()
                if ready == "LOCKED":
                    break
            assert ready == "LOCKED"

            ov = client.get("/api/research/overview")
            assert ov.status_code == 200
            assert ov.json()["market_refreshing"] is True
            assert ov.json()["verdict_runs"] == 1

            vd = client.get("/api/research/verdicts")
            assert vd.status_code == 200
            assert len(vd.json()["runs"]) == 1

            bt = client.get("/api/research/backtests")
            assert bt.status_code == 200

            bars_resp = client.get("/api/research/bars/000001.SZ")
            assert bars_resp.status_code == 503
        finally:
            if proc.stdin is not None:
                try:
                    proc.stdin.write("\n")
                    proc.stdin.flush()
                except OSError:
                    pass
            proc.wait(timeout=10)
