"""ResearchStore 单元测试 — schema 版本迁移、判决/回测/任务 CRUD 与 WAL 并发读写。"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

import pytest

from src.domain.backtest.entities.backtest_report import BacktestReport
from src.infrastructure.persistence.backtest_run_mapper import build_backtest_run_row
from src.infrastructure.persistence.research_store import (
    ResearchStore,
    resolve_research_db_path,
)


def _sample_verdicts() -> list[dict]:
    return [
        {
            "factor_id": "F04",
            "factor_name": "低波动",
            "expression": "0 - volatility_20d",
            "ic_mean": 0.05,
            "ir": 0.31,
            "ic_positive_rate": 0.62,
            "monotonicity_score": 1.0,
            "long_short_return": 0.15,
            "score": 88.0,
            "grade": "A",
            "oos_ic_mean": 0.05,
            "oos_ir": 0.30,
            "oos_long_short_return": -0.01,
            "passed": False,
            "reasons": ["样本外多空收益<=0"],
        },
        {
            "factor_id": "F01",
            "factor_name": "小市值",
            "expression": "0 - log(market_cap)",
            "ic_mean": 0.03,
            "ir": 0.10,
            "ic_positive_rate": 0.55,
            "monotonicity_score": 0.80,
            "long_short_return": 0.0,
            "score": 70.0,
            "grade": "B",
            "oos_ic_mean": 0.02,
            "oos_ir": 0.10,
            "oos_long_short_return": 0.0,
            "objective": "long_only",
            "top_excess_return": 0.06,
            "oos_top_excess_return": 0.04,
            "excess_ir": 0.70,
            "excess_positive_rate": 0.60,
            "passed": True,
            "reasons": ["ok"],
        },
    ]


def _sample_report() -> BacktestReport:
    return BacktestReport(
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 12, 31),
        initial_capital=100_000.0,
        final_capital=112_000.0,
        total_return=0.12,
        annualized_return=0.12,
        max_drawdown=0.08,
        win_rate=0.55,
        profit_loss_ratio=1.6,
        trade_count=42,
        dates=[datetime(2024, 1, 2), datetime(2024, 1, 3)],
        equity_curve=[100_000.0, 100_500.0],
        daily_returns=[0.0, 0.005],
        strategy_name="dual_ma",
    )


class TestSchemaAndPathResolution:
    def test_init_applies_schema_migrations_idempotently(self, tmp_path: Path) -> None:
        db = tmp_path / "r.db"

        with ResearchStore(db) as s1:
            assert s1.schema_versions() == [1]
        with ResearchStore(db) as s2:
            assert s2.schema_versions() == [1]

    def test_resolve_path_prefers_explicit_then_env_then_default(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("GHQ_RESEARCH_DB", str(tmp_path / "env.db"))
        assert resolve_research_db_path(tmp_path / "exp.db") == str(tmp_path / "exp.db")
        assert resolve_research_db_path() == str(tmp_path / "env.db")
        monkeypatch.delenv("GHQ_RESEARCH_DB")
        assert resolve_research_db_path() == "data/research.db"

    def test_read_only_missing_file_raises_file_not_found(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            ResearchStore(tmp_path / "missing.db", read_only=True)

    def test_read_only_empty_sqlite_file_returns_empty_lists(self, tmp_path: Path) -> None:
        db = tmp_path / "empty.db"
        sqlite3.connect(db).close()

        with ResearchStore(db, read_only=True) as ro:
            assert ro.load_verdict_runs() == []
            assert ro.load_backtest_runs() == []
            assert ro.load_jobs() == []
            assert ro.count_verdict_runs() == 0


class TestVerdictsCrud:
    def test_insert_load_and_delete_verdict_runs_preserve_types(self, tmp_path: Path) -> None:
        with ResearchStore(tmp_path / "r.db") as store:
            store.insert_verdicts(
                "run-1",
                {"start": "2021-01-01", "objective": "long_only"},
                _sample_verdicts(),
                created_at="2026-07-12 23:12:29",
            )
            store.insert_verdicts("run-2", {}, [_sample_verdicts()[0]], created_at="2026-07-13 10:00:00")

            assert store.count_verdict_runs() == 2
            runs = store.load_verdict_runs()
            assert [r["run_id"] for r in runs] == ["run-2", "run-1"]
            f01, f04 = runs[1]["factors"]
            assert f01["factor_id"] == "F01"
            assert f01["passed"] is True
            assert f01["top_excess_return"] == 0.06
            assert f01["objective"] == "long_only"
            assert f04["factor_id"] == "F04"
            assert f04["passed"] is False
            assert f04["reasons"] == ["样本外多空收益<=0"]

            assert store.delete_verdict_run("run-1") == 2
            assert store.delete_verdict_run("nope") == 0
            assert [r["run_id"] for r in store.load_verdict_runs()] == ["run-2"]


class TestBacktestsAndJobsCrud:
    def test_backtest_runs_roundtrip_and_nan_sanitized(self, tmp_path: Path) -> None:
        row = build_backtest_run_row(_sample_report(), run_id="bt-1", params={"source": "test"})
        row["sharpe_ratio"] = float("nan")

        with ResearchStore(tmp_path / "r.db") as store:
            store.insert_backtest_runs([row], created_at="2026-07-10 12:00:00")
            runs = store.load_backtest_runs()

        assert len(runs) == 1
        assert runs[0]["created_at"] == "2026-07-10 12:00:00"
        s = runs[0]["strategies"][0]
        assert s["sharpe_ratio"] is None
        assert json.loads(s["equity_curve"])["values"] == [100_000.0, 100_500.0]

    def test_concurrent_read_only_and_writer_do_not_conflict(self, tmp_path: Path) -> None:
        db = tmp_path / "concurrent.db"
        with ResearchStore(db) as init_store:
            init_store.insert_verdicts("seed", {}, [_sample_verdicts()[0]])

        errors: list[Exception] = []

        def writer() -> None:
            try:
                with ResearchStore(db) as w:
                    for i in range(25):
                        row = build_backtest_run_row(_sample_report(), run_id=f"bt-{i}", params={})
                        w.insert_backtest_runs([row])
            except Exception as exc:
                errors.append(exc)

        def reader() -> None:
            try:
                for _ in range(25):
                    with ResearchStore(db, read_only=True) as r:
                        assert r.count_verdict_runs() >= 1
                        _ = r.load_backtest_runs()
            except Exception as exc:
                errors.append(exc)

        t_w = threading.Thread(target=writer)
        t_r = threading.Thread(target=reader)
        t_w.start()
        t_r.start()
        t_w.join()
        t_r.join()

        assert errors == []
