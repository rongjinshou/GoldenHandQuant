"""存量实验记录平滑迁移：从 market.duckdb 只读抽取 backtest_runs/factor_verdicts 写入 research.db。

特性:
- 对源库 market.duckdb 全程 read_only=True，不修改、不删除原库任何表（旧表留作冷备份）
- 对目标库 research.db 采用 INSERT OR REPLACE 幂等写入，保留原始 created_at 时间戳
- 内置逐键对账（行数、(run_id, key) 集合与核心指标一致性校验），失配返回退出码 1

用法:
    python scripts/migrate_research_store.py --dry-run
    python scripts/migrate_research_store.py
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import duckdb  # noqa: E402

from src.infrastructure.persistence.research_store import (  # noqa: E402
    _BACKTEST_COLS,
    _VERDICT_NUMERIC_COLS,
    ResearchStore,
    resolve_research_db_path,
)


def _table_columns(con: duckdb.DuckDBPyConnection, table_name: str) -> set[str]:
    rows = con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
        [table_name],
    ).fetchall()
    return {str(r[0]) for r in rows}


def _read_legacy_verdicts(con: duckdb.DuckDBPyConnection) -> list[dict]:
    present = _table_columns(con, "factor_verdicts")
    if not present:
        return []
    wanted = [
        "run_id", "created_at", "factor_id", "factor_name", "expression",
        *_VERDICT_NUMERIC_COLS, "grade", "passed", "reasons", "objective", "params",
    ]
    cols = [c for c in wanted if c in present]
    rows = con.execute(
        f"SELECT {', '.join(cols)} FROM factor_verdicts ORDER BY created_at ASC, factor_id ASC"
    ).fetchall()
    out: list[dict] = []
    for raw in rows:
        item = dict(zip(cols, raw, strict=True))
        item["created_at"] = str(item["created_at"])
        out.append(item)
    return out


def _read_legacy_backtests(con: duckdb.DuckDBPyConnection) -> list[dict]:
    present = _table_columns(con, "backtest_runs")
    if not present:
        return []
    wanted = ["run_id", "created_at", *_BACKTEST_COLS]
    cols = [c for c in wanted if c in present]
    rows = con.execute(
        f"SELECT {', '.join(cols)} FROM backtest_runs ORDER BY created_at ASC, strategy ASC"
    ).fetchall()
    out: list[dict] = []
    for raw in rows:
        item = dict(zip(cols, raw, strict=True))
        item["created_at"] = str(item["created_at"])
        for dc in ("start_date", "end_date"):
            if item.get(dc) is not None:
                item[dc] = str(item[dc])
        out.append(item)
    return out


def _same_num(a: object, b: object) -> bool:
    if a is None or (isinstance(a, float) and (math.isnan(a) or math.isinf(a))):
        return b is None
    if b is None:
        return False
    return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)  # type: ignore[arg-type]


def migrate_research_data(
    source_duckdb: str | Path,
    target_sqlite: str | Path,
    *,
    dry_run: bool = False,
) -> dict:
    source_path = Path(source_duckdb)
    if not source_path.exists():
        raise FileNotFoundError(f"源 DuckDB 不存在: {source_path}")

    con = duckdb.connect(str(source_path), read_only=True)
    try:
        verdict_rows = _read_legacy_verdicts(con)
        backtest_rows = _read_legacy_backtests(con)
    finally:
        con.close()

    summary = {
        "source": str(source_path),
        "target": str(target_sqlite),
        "verdict_rows": len(verdict_rows),
        "backtest_rows": len(backtest_rows),
        "dry_run": dry_run,
    }
    if dry_run:
        return summary

    # 按 run_id 分组写入 verdicts（保留各自 params 与行级 created_at）
    grouped_verdicts: dict[str, list[dict]] = {}
    for row in verdict_rows:
        grouped_verdicts.setdefault(str(row["run_id"]), []).append(row)

    with ResearchStore(target_sqlite, read_only=False) as store:
        for run_id, rows in grouped_verdicts.items():
            raw_params = rows[0].get("params")
            params = json.loads(raw_params) if isinstance(raw_params, str) and raw_params else {}
            store.insert_verdicts(run_id, params, rows, created_at=rows[0]["created_at"])
        if backtest_rows:
            store.insert_backtest_runs(backtest_rows)

    # 逐键对账（只读重开校验落盘事实）
    with ResearchStore(target_sqlite, read_only=True) as ro:
        loaded_verdicts = {
            (run["run_id"], f["factor_id"]): f
            for run in ro.load_verdict_runs()
            for f in run["factors"]
        }
        loaded_backtests = {
            (run["run_id"], s["strategy"]): s
            for run in ro.load_backtest_runs(limit=100_000)
            for s in run["strategies"]
        }

    for src_v in verdict_rows:
        key = (str(src_v["run_id"]), str(src_v["factor_id"]))
        if key not in loaded_verdicts:
            raise RuntimeError(f"判决对账缺失: {key}")
        dst_v = loaded_verdicts[key]
        if not _same_num(src_v.get("ic_mean"), dst_v.get("ic_mean")):
            raise RuntimeError(f"判决 ic_mean 失配 {key}: {src_v.get('ic_mean')} vs {dst_v.get('ic_mean')}")
        expected_passed = None if src_v.get("passed") is None else bool(src_v.get("passed"))
        if dst_v.get("passed") is not expected_passed:
            raise RuntimeError(f"判决 passed 失配 {key}")

    for src_b in backtest_rows:
        key = (str(src_b["run_id"]), str(src_b["strategy"]))
        if key not in loaded_backtests:
            raise RuntimeError(f"回测对账缺失: {key}")
        dst_b = loaded_backtests[key]
        if not _same_num(src_b.get("total_return"), dst_b.get("total_return")):
            raise RuntimeError(f"回测 total_return 失配 {key}")
        if src_b.get("equity_curve") != dst_b.get("equity_curve"):
            raise RuntimeError(f"回测 equity_curve 失配 {key}")

    summary["verified_verdict_keys"] = len(verdict_rows)
    summary["verified_backtest_keys"] = len(backtest_rows)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        default=os.environ.get("GHQ_MARKET_DB", "data/market.duckdb"),
        help="源 DuckDB 路径",
    )
    parser.add_argument(
        "--target",
        default=resolve_research_db_path(),
        help="目标 SQLite 实验库路径",
    )
    parser.add_argument("--dry-run", action="store_true", help="仅统计待迁移行数，不写目标库")
    args = parser.parse_args()

    try:
        result = migrate_research_data(args.source, args.target, dry_run=args.dry_run)
    except Exception as exc:
        print(f"[migrate-research] ✗ 失败: {exc}")
        return 1

    mode = "DRY-RUN" if args.dry_run else "DONE"
    print(
        f"[migrate-research] ✓ [{mode}] "
        f"factor_verdicts={result['verdict_rows']} 行, "
        f"backtest_runs={result['backtest_rows']} 行 "
        f"({result['source']} -> {result['target']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
