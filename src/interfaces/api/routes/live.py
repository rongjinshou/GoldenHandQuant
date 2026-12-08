"""实盘留痕只读端点 — 读 data/trading.db (SQLite, 与交易进程 WAL 并发安全)。

驾驶舱实盘页消费; 不触 QMT、不做写操作。库文件不存在时显式空态。
支持单连接聚合端点 `/snapshot`（核销债 D5，消除多端点重复开库与重复解析 YAML），
同时保留各细粒度子端点供独立查询与兼容消费；配置读取统一复用强类型 `load_trading_config`。
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError

from src.infrastructure.config.settings import load_trading_config

router = APIRouter()

# 镜像 src/infrastructure/persistence/trading_store.py::_BUDGET_STATUSES —
# 预算口径跨 mode 统计(dry/live 同一真实账户), REJECTED/FAILED 不计;
# PENDING/FAILED_AFTER_SUBMIT 为 H1 幂等新增(2026-07-10), 券商侧可能有真单故计入
_BUDGET_STATUSES = (
    "DRY_RUN",
    "SUBMITTED",
    "FILLED",
    "PARTIAL",
    "CANCELED",
    "TIMEOUT_CANCELED",
    "TIMEOUT_UNCANCELED",
    "ALIVE",
    "PENDING",
    "FAILED_AFTER_SUBMIT",
)

_AUTO_TRADE_EXPORT_KEYS = (
    "enabled",
    "mode",
    "strategy",
    "symbols",
    "execution_times",
    "min_confidence",
    "max_orders_per_cycle",
    "per_order_notional_cap",
    "daily_notional_cap",
    "daily_loss_limit_ratio",
)


def get_trading_db_path() -> str:
    return os.environ.get("GHQ_TRADING_DB", "data/trading.db")


def get_trading_config_path() -> str:
    return os.environ.get("GHQ_TRADING_CONFIG", "resources/trading.yaml")


def get_trade_logs_dir() -> str:
    return os.environ.get("GHQ_TRADE_LOGS_DIR", "data/trade_logs")


def _connect_ro(path: str) -> sqlite3.Connection | None:
    if not Path(path).exists():
        return None
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _load_auto_trade_section(path: str) -> dict:
    """复用强类型 load_trading_config 提取 auto_trade 白名单摘要；文件缺失或非字典 YAML 安全回退空字典。"""
    p = Path(path)
    if not p.exists():
        return {}
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    if not isinstance(raw, dict) or not isinstance(raw.get("auto_trade", {}), (dict, type(None))):
        return {}
    try:
        settings = load_trading_config(str(p))
        dumped = settings.auto_trade.model_dump()
        return {k: dumped[k] for k in _AUTO_TRADE_EXPORT_KEYS}
    except (OSError, yaml.YAMLError, ValidationError):
        section = raw.get("auto_trade") or {}
        if not isinstance(section, dict):
            return {}
        return {k: section[k] for k in _AUTO_TRADE_EXPORT_KEYS if k in section}


def _query_overview(conn: sqlite3.Connection | None) -> dict:
    if conn is None:
        return {
            "db_exists": False,
            "latest_account": None,
            "cycles_today": 0,
            "executions_today": 0,
        }
    today = date.today().isoformat()
    try:
        acct = _rows(conn, "SELECT * FROM account_snapshots ORDER BY snapshot_time DESC LIMIT 1")
    except sqlite3.OperationalError:
        acct = []
    try:
        cycles_cnt = conn.execute(
            "SELECT COUNT(*) FROM trading_cycles WHERE date(cycle_time)=?",
            (today,),
        ).fetchone()[0]
    except sqlite3.OperationalError:
        cycles_cnt = 0
    try:
        execs_cnt = conn.execute(
            "SELECT COUNT(*) FROM execution_records WHERE date(submitted_at)=?",
            (today,),
        ).fetchone()[0]
    except sqlite3.OperationalError:
        execs_cnt = 0
    return {
        "db_exists": True,
        "latest_account": acct[0] if acct else None,
        "cycles_today": cycles_cnt,
        "executions_today": execs_cnt,
    }


def _query_cycles(conn: sqlite3.Connection | None, limit: int) -> dict:
    if conn is None:
        return {"cycles": []}
    try:
        return {
            "cycles": _rows(
                conn,
                "SELECT * FROM trading_cycles ORDER BY cycle_time DESC LIMIT ?",
                (limit,),
            )
        }
    except sqlite3.OperationalError:
        return {"cycles": []}


def _query_executions(conn: sqlite3.Connection | None, limit: int) -> dict:
    if conn is None:
        return {"executions": []}
    try:
        return {
            "executions": _rows(
                conn,
                "SELECT * FROM execution_records ORDER BY submitted_at DESC LIMIT ?",
                (limit,),
            )
        }
    except sqlite3.OperationalError:
        return {"executions": []}


def _query_positions(conn: sqlite3.Connection | None, mode: str) -> dict:
    if conn is None:
        return {"positions": [], "snapshot_time": None}
    try:
        if mode:
            rows = _rows(
                conn,
                """SELECT * FROM position_snapshots
                   WHERE mode=? AND snapshot_time=(
                     SELECT MAX(snapshot_time) FROM position_snapshots WHERE mode=?
                   )
                   ORDER BY symbol""",
                (mode, mode),
            )
        else:
            rows = _rows(
                conn,
                """SELECT * FROM position_snapshots
                   WHERE snapshot_time=(SELECT MAX(snapshot_time) FROM position_snapshots)
                   ORDER BY symbol""",
            )
    except sqlite3.OperationalError:
        rows = []
    return {
        "positions": rows,
        "snapshot_time": rows[0]["snapshot_time"] if rows else None,
    }


def _query_equity(conn: sqlite3.Connection | None, mode: str, limit: int) -> dict:
    if conn is None:
        return {"series": []}
    try:
        if mode:
            rows = _rows(
                conn,
                """SELECT * FROM (
                     SELECT * FROM account_snapshots WHERE mode=?
                     ORDER BY snapshot_time DESC LIMIT ?
                   ) ORDER BY snapshot_time ASC""",
                (mode, limit),
            )
        else:
            rows = _rows(
                conn,
                """SELECT * FROM (
                     SELECT * FROM account_snapshots
                     ORDER BY snapshot_time DESC LIMIT ?
                   ) ORDER BY snapshot_time ASC""",
                (limit,),
            )
    except sqlite3.OperationalError:
        rows = []
    return {"series": rows}


def _query_audit(conn: sqlite3.Connection | None, action: str, limit: int) -> dict:
    if conn is None:
        return {"logs": []}
    sql = "SELECT * FROM audit_logs"
    params: tuple = ()
    if action:
        sql += " WHERE action=?"
        params = (action,)
    sql += " ORDER BY timestamp DESC LIMIT ?"
    try:
        return {"logs": _rows(conn, sql, (*params, limit))}
    except sqlite3.OperationalError:
        return {"logs": []}


def _query_budget(conn: sqlite3.Connection | None, cfg: dict) -> dict:
    today = date.today().isoformat()
    submitted = 0.0
    if conn is not None:
        placeholders = ", ".join("?" for _ in _BUDGET_STATUSES)
        try:
            cur = conn.execute(
                f"SELECT COALESCE(SUM(notional), 0) FROM execution_records "
                f"WHERE date(submitted_at)=? AND mode=? AND status IN ({placeholders})",
                (today, str(cfg.get("mode", "dry_run")), *_BUDGET_STATUSES),
            )
            submitted = float(cur.fetchone()[0])
        except sqlite3.OperationalError:
            pass
    daily_cap = cfg.get("daily_notional_cap")
    remaining = float(daily_cap) - submitted if isinstance(daily_cap, (int, float)) else None
    return {
        "date": today,
        "submitted_notional": submitted,
        "daily_notional_cap": daily_cap,
        "per_order_notional_cap": cfg.get("per_order_notional_cap"),
        "remaining": remaining,
    }


def _query_config(conn: sqlite3.Connection | None, cfg: dict) -> dict:
    cycles_today = 0
    if conn is not None:
        try:
            cycles_today = conn.execute(
                "SELECT COUNT(*) FROM trading_cycles WHERE date(cycle_time)=?",
                (date.today().isoformat(),),
            ).fetchone()[0]
        except sqlite3.OperationalError:
            pass
    return {
        "config_exists": bool(cfg),
        "auto_trade": cfg,
        "today": {
            "expected_slots": cfg.get("execution_times") or [],
            "cycles_today": cycles_today,
        },
    }


def _read_tickets(logs_dir: str, limit: int) -> dict:
    root = Path(logs_dir)
    if not root.is_dir():
        return {"tickets": []}
    out = []
    for fp in sorted(root.glob("*.json"), reverse=True)[:limit]:
        try:
            content = json.loads(fp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            content = None
        out.append({"file": fp.name, "content": content})
    return {"tickets": out}


@router.get("/snapshot")
def snapshot(
    mode: str = "",
    audit_action: str = "",
    cycles_limit: int = Query(default=500, ge=1, le=500),
    executions_limit: int = Query(default=1000, ge=1, le=1000),
    equity_limit: int = Query(default=2000, ge=1, le=2000),
    audit_limit: int = Query(default=500, ge=1, le=500),
    tickets_limit: int = Query(default=50, ge=1, le=200),
    db_path: str = Depends(get_trading_db_path),
    cfg_path: str = Depends(get_trading_config_path),
    logs_dir: str = Depends(get_trade_logs_dir),
) -> dict:
    """实盘页聚合快照（单次 SQLite 只读连接 + 单次强类型配置解析，核销债 D5）。"""
    cfg = _load_auto_trade_section(cfg_path)
    conn = _connect_ro(db_path)
    try:
        return {
            "overview": _query_overview(conn),
            "positions": _query_positions(conn, mode),
            "equity": _query_equity(conn, mode, equity_limit),
            "budget": _query_budget(conn, cfg),
            "config": _query_config(conn, cfg),
            "cycles": _query_cycles(conn, cycles_limit),
            "executions": _query_executions(conn, executions_limit),
            "audit": _query_audit(conn, audit_action, audit_limit),
            "tickets": _read_tickets(logs_dir, tickets_limit),
        }
    finally:
        if conn is not None:
            conn.close()


@router.get("/overview")
def overview(db_path: str = Depends(get_trading_db_path)) -> dict:
    conn = _connect_ro(db_path)
    try:
        return _query_overview(conn)
    finally:
        if conn is not None:
            conn.close()


@router.get("/cycles")
def cycles(
    limit: int = Query(default=50, ge=1, le=500),
    db_path: str = Depends(get_trading_db_path),
) -> dict:
    conn = _connect_ro(db_path)
    try:
        return _query_cycles(conn, limit)
    finally:
        if conn is not None:
            conn.close()


@router.get("/executions")
def executions(
    limit: int = Query(default=200, ge=1, le=1000),
    db_path: str = Depends(get_trading_db_path),
) -> dict:
    conn = _connect_ro(db_path)
    try:
        return _query_executions(conn, limit)
    finally:
        if conn is not None:
            conn.close()


@router.get("/positions")
def positions(mode: str = "", db_path: str = Depends(get_trading_db_path)) -> dict:
    conn = _connect_ro(db_path)
    try:
        return _query_positions(conn, mode)
    finally:
        if conn is not None:
            conn.close()


@router.get("/equity")
def equity(
    limit: int = Query(default=500, ge=1, le=2000),
    mode: str = "",
    db_path: str = Depends(get_trading_db_path),
) -> dict:
    conn = _connect_ro(db_path)
    try:
        return _query_equity(conn, mode, limit)
    finally:
        if conn is not None:
            conn.close()


@router.get("/audit")
def audit(
    limit: int = Query(default=100, ge=1, le=500),
    action: str = "",
    db_path: str = Depends(get_trading_db_path),
) -> dict:
    conn = _connect_ro(db_path)
    try:
        return _query_audit(conn, action, limit)
    finally:
        if conn is not None:
            conn.close()


@router.get("/budget")
def budget(
    db_path: str = Depends(get_trading_db_path),
    cfg_path: str = Depends(get_trading_config_path),
) -> dict:
    cfg = _load_auto_trade_section(cfg_path)
    conn = _connect_ro(db_path)
    try:
        return _query_budget(conn, cfg)
    finally:
        if conn is not None:
            conn.close()


@router.get("/config")
def config(
    db_path: str = Depends(get_trading_db_path),
    cfg_path: str = Depends(get_trading_config_path),
) -> dict:
    cfg = _load_auto_trade_section(cfg_path)
    conn = _connect_ro(db_path)
    try:
        return _query_config(conn, cfg)
    finally:
        if conn is not None:
            conn.close()


@router.get("/cycles/{cycle_id}/executions")
def cycle_executions(
    cycle_id: str,
    db_path: str = Depends(get_trading_db_path),
) -> dict:
    conn = _connect_ro(db_path)
    if conn is None:
        return {"executions": []}
    try:
        return {
            "executions": _rows(
                conn,
                "SELECT * FROM execution_records WHERE cycle_id=? ORDER BY submitted_at",
                (cycle_id,),
            )
        }
    finally:
        conn.close()


@router.get("/tickets")
def tickets(
    limit: int = Query(default=50, ge=1, le=200),
    logs_dir: str = Depends(get_trade_logs_dir),
) -> dict:
    return _read_tickets(logs_dir, limit)
