"""migrate_research_store 单元测试 — 历史列兼容、幂等迁移、对账与源库零改动保证。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import duckdb

from scripts.migrate_research_store import migrate_research_data
from src.infrastructure.persistence.research_store import ResearchStore


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _seed_legacy_duckdb(path: Path) -> None:
    con = duckdb.connect(str(path))
    con.execute(
        """CREATE TABLE factor_verdicts (
            run_id VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL,
            factor_id VARCHAR NOT NULL,
            factor_name VARCHAR,
            expression VARCHAR,
            ic_mean DOUBLE,
            ir DOUBLE,
            ic_positive_rate DOUBLE,
            monotonicity_score DOUBLE,
            long_short_return DOUBLE,
            score DOUBLE,
            grade VARCHAR,
            oos_ic_mean DOUBLE,
            oos_ir DOUBLE,
            oos_long_short_return DOUBLE,
            top_excess_return DOUBLE,
            oos_top_excess_return DOUBLE,
            excess_ir DOUBLE,
            excess_positive_rate DOUBLE,
            objective VARCHAR,
            passed BOOLEAN,
            reasons VARCHAR,
            params VARCHAR,
            PRIMARY KEY (run_id, factor_id)
        )"""
    )
    con.execute(
        """INSERT INTO factor_verdicts VALUES (
            '20260724-123430', '2026-07-24 12:34:30', 'F01', '小市值', '0 - log(market_cap)',
            0.031, 0.25, 0.56, 0.9, 0.12, 82.0, 'A', 0.02, 0.18, 0.08,
            0.06, 0.04, 0.72, 0.61, 'long_only', true, '["过闸"]', '{"split":"2024-06-30"}'
        )"""
    )
    con.execute(
        """CREATE TABLE backtest_runs (
            run_id VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL,
            strategy VARCHAR NOT NULL,
            start_date DATE,
            end_date DATE,
            initial_capital DOUBLE,
            params VARCHAR,
            total_return DOUBLE,
            annualized_return DOUBLE,
            max_drawdown DOUBLE,
            sharpe_ratio DOUBLE,
            sortino_ratio DOUBLE,
            calmar_ratio DOUBLE,
            win_rate DOUBLE,
            trade_count INTEGER,
            turnover_rate DOUBLE,
            equity_curve VARCHAR,
            trades VARCHAR,
            PRIMARY KEY (run_id, strategy)
        )"""
    )
    con.execute(
        """INSERT INTO backtest_runs VALUES (
            'SHADOW-PAPER-20260715', '2026-07-15 15:12:00', 'micro_value',
            '2026-07-04', '2026-07-15', 146000.0, '{"kind":"shadow"}',
            0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0.0,
            '{"dates":["2026-07-04"],"values":[146000.0]}', '[]'
        )"""
    )
    con.close()


def test_migrate_is_idempotent_and_preserves_source_duckdb_bytes(tmp_path: Path) -> None:
    src = tmp_path / "legacy_market.duckdb"
    dst = tmp_path / "research.db"
    _seed_legacy_duckdb(src)
    before_hash = _sha256(src)

    dry = migrate_research_data(src, dst, dry_run=True)
    assert dry["verdict_rows"] == 1 and dry["backtest_rows"] == 1
    assert not dst.exists()

    res1 = migrate_research_data(src, dst)
    res2 = migrate_research_data(src, dst)

    assert _sha256(src) == before_hash
    assert res1["verified_verdict_keys"] == 1
    assert res2["verified_backtest_keys"] == 1

    with ResearchStore(dst, read_only=True) as ro:
        v_runs = ro.load_verdict_runs()
        b_runs = ro.load_backtest_runs()

    assert len(v_runs) == 1
    assert v_runs[0]["run_id"] == "20260724-123430"
    assert v_runs[0]["created_at"].startswith("2026-07-24 12:34:30")
    assert v_runs[0]["params"] == {"split": "2024-06-30"}
    assert v_runs[0]["factors"][0]["passed"] is True

    assert len(b_runs) == 1
    assert b_runs[0]["run_id"] == "SHADOW-PAPER-20260715"
    assert b_runs[0]["created_at"].startswith("2026-07-15 15:12:00")
