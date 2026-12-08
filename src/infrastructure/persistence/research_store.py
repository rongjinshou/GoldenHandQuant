"""投研实验与任务持久化仓储 (SQLite WAL) — 判决/回测记录/后台任务。

与 market.duckdb（只读列存行情特征底座）和 trading.db（实盘/影子账本）物理分离：
本库承载高频增删查的千行级实验元数据与驾驶舱任务队列，利用 SQLite WAL 支持
多读单写并发无锁，彻底消除研究任务运行期间驾驶舱的 503 文件锁冲突。
设计文档: docs/feat/1130-storage-split/2026-11-30-storage-split-design.md
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from src.infrastructure.persistence.database import Database

DEFAULT_RESEARCH_DB = "data/research.db"

_BACKTEST_COLS = (
    "strategy", "start_date", "end_date", "initial_capital", "params",
    "total_return", "annualized_return", "max_drawdown", "sharpe_ratio",
    "sortino_ratio", "calmar_ratio", "win_rate", "trade_count",
    "turnover_rate", "equity_curve", "trades",
)

_VERDICT_NUMERIC_COLS = (
    "ic_mean", "ir", "ic_positive_rate", "monotonicity_score", "long_short_return",
    "score", "oos_ic_mean", "oos_ir", "oos_long_short_return",
    "top_excess_return", "oos_top_excess_return", "excess_ir", "excess_positive_rate",
)

_MIGRATIONS: tuple[tuple[int, str, tuple[str, ...]], ...] = (
    (
        1,
        "001_initial_research_store",
        (
            """CREATE TABLE IF NOT EXISTS factor_verdicts (
                run_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                factor_id TEXT NOT NULL,
                factor_name TEXT,
                expression TEXT,
                ic_mean REAL,
                ir REAL,
                ic_positive_rate REAL,
                monotonicity_score REAL,
                long_short_return REAL,
                score REAL,
                grade TEXT,
                oos_ic_mean REAL,
                oos_ir REAL,
                oos_long_short_return REAL,
                top_excess_return REAL,
                oos_top_excess_return REAL,
                excess_ir REAL,
                excess_positive_rate REAL,
                objective TEXT,
                passed INTEGER,
                reasons TEXT,
                params TEXT,
                PRIMARY KEY (run_id, factor_id)
            )""",
            """CREATE INDEX IF NOT EXISTS idx_factor_verdicts_created
               ON factor_verdicts(created_at DESC, factor_id)""",
            """CREATE TABLE IF NOT EXISTS backtest_runs (
                run_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                strategy TEXT NOT NULL,
                start_date TEXT,
                end_date TEXT,
                initial_capital REAL,
                params TEXT,
                total_return REAL,
                annualized_return REAL,
                max_drawdown REAL,
                sharpe_ratio REAL,
                sortino_ratio REAL,
                calmar_ratio REAL,
                win_rate REAL,
                trade_count INTEGER,
                turnover_rate REAL,
                equity_curve TEXT,
                trades TEXT,
                PRIMARY KEY (run_id, strategy)
            )""",
            """CREATE INDEX IF NOT EXISTS idx_backtest_runs_created
               ON backtest_runs(created_at DESC, strategy)""",
            """CREATE TABLE IF NOT EXISTS research_jobs (
                job_id TEXT PRIMARY KEY,
                job_type TEXT NOT NULL,
                params TEXT NOT NULL,
                argv TEXT NOT NULL,
                log_path TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT,
                return_code INTEGER,
                cancel_requested INTEGER NOT NULL DEFAULT 0
            )""",
            """CREATE INDEX IF NOT EXISTS idx_research_jobs_created
               ON research_jobs(created_at DESC)""",
        ),
    ),
)


def resolve_research_db_path(db_path: str | Path | None = None) -> str:
    """解析实验库路径：显式参数 > GHQ_RESEARCH_DB 环境变量 > data/research.db。"""
    if db_path is not None:
        return str(db_path)
    return os.environ.get("GHQ_RESEARCH_DB", DEFAULT_RESEARCH_DB)


def _clean_float(value: Any) -> float | None:
    if value is None:
        return None
    val = float(value)
    if math.isnan(val) or math.isinf(val):
        return None
    return val


def _format_ts(ts: str | datetime | None = None) -> str:
    if ts is None:
        return datetime.now().isoformat(sep=" ", timespec="microseconds")
    if isinstance(ts, datetime):
        return ts.isoformat(sep=" ", timespec="microseconds")
    return str(ts)


class ResearchStore:
    """投研实验结果与后台任务仓储（线程安全，支持 WAL 只读/读写连接）。"""

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        read_only: bool = False,
    ) -> None:
        resolved = resolve_research_db_path(db_path)
        self._path = resolved
        self._read_only = read_only and resolved != ":memory:"
        self._lock = threading.Lock()
        self._db: Database | None = None
        self._ro_conn: sqlite3.Connection | None = None

        if self._read_only:
            p = Path(resolved)
            if not p.exists():
                raise FileNotFoundError(f"研究实验库不存在: {resolved}")
            uri = f"{p.resolve().as_uri()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            self._ro_conn = conn
        else:
            self._db = Database(resolved)
            self._apply_migrations()

    def __enter__(self) -> ResearchStore:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            if self._ro_conn is not None:
                self._ro_conn.close()
                self._ro_conn = None
            if self._db is not None:
                self._db.close()
                self._db = None

    def _conn_execute(self, sql: str, params: tuple | list = ()) -> sqlite3.Cursor:
        if self._ro_conn is not None:
            return self._ro_conn.execute(sql, tuple(params))
        assert self._db is not None
        return self._db.execute(sql, tuple(params))

    def _commit(self) -> None:
        if self._db is not None:
            self._db.commit()

    def _apply_migrations(self) -> None:
        assert self._db is not None
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )"""
        )
        applied = {
            int(r[0])
            for r in self._db.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for version, name, statements in _MIGRATIONS:
            if version in applied:
                continue
            for stmt in statements:
                self._db.execute(stmt)
            self._db.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, _format_ts()),
            )
        self._db.commit()

    def schema_versions(self) -> list[int]:
        """返回已应用的 schema 迁移版本号列表。"""
        with self._lock:
            try:
                rows = self._conn_execute(
                    "SELECT version FROM schema_migrations ORDER BY version"
                ).fetchall()
            except sqlite3.OperationalError:
                return []
            return [int(r[0]) for r in rows]

    # ------------------------------------------------------------------ #
    # factor_verdicts（判决留痕）
    # ------------------------------------------------------------------ #

    def insert_verdicts(
        self,
        run_id: str,
        params: dict,
        rows: list[dict],
        *,
        created_at: str | datetime | None = None,
    ) -> None:
        """一次 factor-test run 的判决批量入库（同 (run_id, factor_id) 重写幂等）。"""
        if not rows:
            return
        ts_default = _format_ts(created_at)
        params_json = json.dumps(params, ensure_ascii=False)
        cols_sql = ", ".join(_VERDICT_NUMERIC_COLS)
        placeholders = ", ".join("?" for _ in _VERDICT_NUMERIC_COLS)
        sql = f"""INSERT OR REPLACE INTO factor_verdicts
            (run_id, created_at, factor_id, factor_name, expression,
             {cols_sql}, grade, passed, reasons, objective, params)
            VALUES (?, ?, ?, ?, ?, {placeholders}, ?, ?, ?, ?, ?)"""

        with self._lock:
            for r in rows:
                row_ts = _format_ts(r.get("created_at")) if r.get("created_at") else ts_default
                passed_raw = r.get("passed")
                passed_val = None if passed_raw is None else (1 if bool(passed_raw) else 0)
                reasons_raw = r.get("reasons", [])
                reasons_json = (
                    reasons_raw
                    if isinstance(reasons_raw, str)
                    else json.dumps(reasons_raw or [], ensure_ascii=False)
                )
                row_params = (
                    r["params"]
                    if "params" in r and isinstance(r["params"], str)
                    else params_json
                )
                self._conn_execute(
                    sql,
                    [
                        run_id,
                        row_ts,
                        r["factor_id"],
                        r.get("factor_name"),
                        r.get("expression"),
                        *[_clean_float(r.get(c)) for c in _VERDICT_NUMERIC_COLS],
                        r.get("grade"),
                        passed_val,
                        reasons_json,
                        r.get("objective") or "long_short",
                        row_params,
                    ],
                )
            self._commit()

    def delete_verdict_run(self, run_id: str) -> int:
        """删除整轮判决(该 run_id 下全部因子行)。返回删除行数。"""
        with self._lock:
            count = int(
                self._conn_execute(
                    "SELECT COUNT(*) FROM factor_verdicts WHERE run_id = ?", (run_id,)
                ).fetchone()[0]
            )
            if count:
                self._conn_execute(
                    "DELETE FROM factor_verdicts WHERE run_id = ?", (run_id,)
                )
                self._commit()
            return count

    def load_verdict_runs(self) -> list[dict]:
        """全部判决按 run 分组，created_at 倒序。"""
        with self._lock:
            try:
                rows = self._conn_execute(
                    f"""SELECT run_id, created_at, factor_id, factor_name, expression,
                               {", ".join(_VERDICT_NUMERIC_COLS)}, grade, passed, reasons,
                               objective, params
                        FROM factor_verdicts
                        ORDER BY created_at DESC, factor_id"""
                ).fetchall()
            except sqlite3.OperationalError:
                return []

        runs: dict[str, dict] = {}
        n = len(_VERDICT_NUMERIC_COLS)
        for row in rows:
            run_id = row[0]
            if run_id not in runs:
                runs[run_id] = {
                    "run_id": run_id,
                    "created_at": str(row[1]),
                    "params": json.loads(row[-1]) if row[-1] else {},
                    "factors": [],
                }
            passed_db = row[6 + n]
            factor = {
                "factor_id": row[2],
                "factor_name": row[3],
                "expression": row[4],
                **dict(zip(_VERDICT_NUMERIC_COLS, row[5:5 + n], strict=True)),
                "grade": row[5 + n],
                "passed": None if passed_db is None else bool(passed_db),
                "reasons": json.loads(row[7 + n] or "[]"),
                "objective": row[8 + n] or "long_short",
            }
            runs[run_id]["factors"].append(factor)
        return list(runs.values())

    def count_verdict_runs(self) -> int:
        """快速统计判决轮次数（供 /overview 使用，免全表反序列化）。"""
        with self._lock:
            try:
                row = self._conn_execute(
                    "SELECT COUNT(DISTINCT run_id) FROM factor_verdicts"
                ).fetchone()
            except sqlite3.OperationalError:
                return 0
            return int(row[0]) if row else 0

    # ------------------------------------------------------------------ #
    # backtest_runs（回测结果留痕）
    # ------------------------------------------------------------------ #

    def insert_backtest_runs(
        self,
        rows: list[dict],
        *,
        created_at: str | datetime | None = None,
    ) -> None:
        """一次回测(可多策略)的结果入库, 同 (run_id, strategy) 重写幂等。"""
        if not rows:
            return
        ts_default = _format_ts(created_at)
        numeric_cols = {
            "initial_capital", "total_return", "annualized_return", "max_drawdown",
            "sharpe_ratio", "sortino_ratio", "calmar_ratio", "win_rate", "turnover_rate",
        }
        sql = f"""INSERT OR REPLACE INTO backtest_runs
            (run_id, created_at, {", ".join(_BACKTEST_COLS)})
            VALUES (?, ?, {", ".join("?" for _ in _BACKTEST_COLS)})"""

        with self._lock:
            for r in rows:
                row_ts = _format_ts(r.get("created_at")) if r.get("created_at") else ts_default
                values: list[object] = [r["run_id"], row_ts]
                for col in _BACKTEST_COLS:
                    val = r.get(col)
                    if col in numeric_cols:
                        values.append(_clean_float(val))
                    elif col in ("start_date", "end_date") and val is not None:
                        values.append(str(val))
                    else:
                        values.append(val)
                self._conn_execute(sql, values)
            self._commit()

    def delete_backtest_run(self, run_id: str) -> int:
        """删除整轮回测(该 run_id 下全部策略行)。返回删除行数。"""
        with self._lock:
            count = int(
                self._conn_execute(
                    "SELECT COUNT(*) FROM backtest_runs WHERE run_id = ?", (run_id,)
                ).fetchone()[0]
            )
            if count:
                self._conn_execute(
                    "DELETE FROM backtest_runs WHERE run_id = ?", (run_id,)
                )
                self._commit()
            return count

    def load_backtest_runs(
        self,
        limit: int = 100,
        *,
        include_detail: bool = True,
    ) -> list[dict]:
        """按 run 分组, created_at 倒序。include_detail=False 时跳过大体积 equity_curve/trades 列。"""
        summary_cols = tuple(c for c in _BACKTEST_COLS if c not in ("equity_curve", "trades"))
        select_cols = _BACKTEST_COLS if include_detail else summary_cols
        with self._lock:
            try:
                rows = self._conn_execute(
                    f"""SELECT run_id, created_at, {", ".join(select_cols)}
                        FROM backtest_runs
                        ORDER BY created_at DESC, strategy
                        LIMIT ?""",
                    (limit,),
                ).fetchall()
            except sqlite3.OperationalError:
                return []

        runs: dict[str, dict] = {}
        for row in rows:
            run_id = row[0]
            if run_id not in runs:
                runs[run_id] = {
                    "run_id": run_id,
                    "created_at": str(row[1]),
                    "strategies": [],
                }
            strategy = dict(zip(select_cols, row[2:], strict=True))
            if not include_detail:
                strategy["equity_curve"] = "{}"
                strategy["trades"] = "[]"
            for col in ("start_date", "end_date"):
                if strategy[col] is not None:
                    strategy[col] = str(strategy[col])
            runs[run_id]["strategies"].append(strategy)
        return list(runs.values())

    def get_backtest_run(self, run_id: str) -> dict | None:
        """按 run_id 读取单轮完整回测结果（含完整 equity_curve 与 trades）。"""
        with self._lock:
            try:
                rows = self._conn_execute(
                    f"""SELECT run_id, created_at, {", ".join(_BACKTEST_COLS)}
                        FROM backtest_runs
                        WHERE run_id = ?
                        ORDER BY strategy""",
                    (run_id,),
                ).fetchall()
            except sqlite3.OperationalError:
                return None

        if not rows:
            return None

        run: dict = {
            "run_id": rows[0][0],
            "created_at": str(rows[0][1]),
            "strategies": [],
        }
        for row in rows:
            strategy = dict(zip(_BACKTEST_COLS, row[2:], strict=True))
            for col in ("start_date", "end_date"):
                if strategy[col] is not None:
                    strategy[col] = str(strategy[col])
            run["strategies"].append(strategy)
        return run

    # ------------------------------------------------------------------ #
    # research_jobs（驾驶舱后台任务持久化）
    # ------------------------------------------------------------------ #

    def save_job(self, row: dict) -> None:
        """幂等保存或更新单条后台任务状态。"""
        with self._lock:
            self._conn_execute(
                """INSERT OR REPLACE INTO research_jobs
                   (job_id, job_type, params, argv, log_path, status,
                    created_at, started_at, finished_at, return_code, cancel_requested)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    row["job_id"],
                    row["job_type"],
                    json.dumps(row["params"], ensure_ascii=False),
                    json.dumps(row["argv"], ensure_ascii=False),
                    row["log_path"],
                    row["status"],
                    row["created_at"],
                    row.get("started_at"),
                    row.get("finished_at"),
                    row.get("return_code"),
                    1 if row.get("cancel_requested") else 0,
                ),
            )
            self._commit()

    def load_jobs(self, limit: int = 200) -> list[dict]:
        """按创建时间正序返回最近 limit 条任务（供 JobManager 启动恢复）。"""
        with self._lock:
            try:
                rows = self._conn_execute(
                    """SELECT job_id, job_type, params, argv, log_path, status,
                              created_at, started_at, finished_at, return_code,
                              cancel_requested
                       FROM research_jobs
                       ORDER BY created_at DESC, rowid DESC
                       LIMIT ?""",
                    (limit,),
                ).fetchall()
            except sqlite3.OperationalError:
                return []

        out: list[dict] = []
        for r in reversed(rows):
            out.append({
                "job_id": r[0],
                "job_type": r[1],
                "params": json.loads(r[2]) if r[2] else {},
                "argv": json.loads(r[3]) if r[3] else [],
                "log_path": r[4],
                "status": r[5],
                "created_at": r[6],
                "started_at": r[7],
                "finished_at": r[8],
                "return_code": r[9],
                "cancel_requested": bool(r[10]),
            })
        return out
