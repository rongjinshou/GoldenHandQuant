"""投研端点 — 行情特征只读查询（market.duckdb）+ 实验结果管理（research.db）。

存储边界（设计 1130-storage-split）:
- K线 / 特征 / 标的联想 → 只读消费 data/market.duckdb（永不申请写锁）
- 因子判决 / 回测记录（GET + DELETE） → 消费 data/research.db（SQLite WAL 并发无锁，零 503）
- /overview → 聚合两库；即便后台 data refresh 正持写锁刷新 market.duckdb，也优雅降级返回
  market_refreshing=True 与实验轮次统计，而非整页 503。
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from src.domain.market.services.feature_engine import FEATURE_VERSION, TECHNICAL_COLUMNS
from src.infrastructure.persistence.market_data_store import MarketDataStore
from src.infrastructure.persistence.research_store import (
    ResearchStore,
    resolve_research_db_path,
)

router = APIRouter()

_EMPTY_TABLES = {
    t: {"rows": 0, "symbols": 0, "min_date": None, "max_date": None}
    for t in ("instruments", "bars", "fundamental_snapshots", "stock_features")
}


def _market_db_path() -> str:
    return os.environ.get("GHQ_MARKET_DB", "data/market.duckdb")


def get_market_store() -> Iterator[MarketDataStore | None]:
    """每请求一个 MarketDataStore 只读连接；库文件不存在时给 None。"""
    path = _market_db_path()
    if not Path(path).exists():
        yield None
        return
    try:
        store = MarketDataStore(path, read_only=True)
    except Exception as e:
        raise HTTPException(
            status_code=503,
            detail="market.duckdb 正被数据刷新进程占用（quant data refresh 运行中），"
                   f"请稍后刷新。底层错误: {e}",
        ) from e
    try:
        yield store
    finally:
        store.close()


# 保留旧别名以兼容外部导入
get_research_store = get_market_store


def get_experiment_store() -> Iterator[ResearchStore | None]:
    """每请求一个 ResearchStore 只读连接（SQLite WAL，与后台写进程并发无锁）。"""
    path = resolve_research_db_path()
    if not Path(path).exists():
        yield None
        return
    store = ResearchStore(path, read_only=True)
    try:
        yield store
    finally:
        store.close()


def get_experiment_write_store() -> Iterator[ResearchStore]:
    """DELETE 端点用的 ResearchStore 写连接依赖；库文件不存在返回 404。"""
    path = resolve_research_db_path()
    if not Path(path).exists():
        raise HTTPException(status_code=404, detail="研究实验库不存在")
    store = ResearchStore(path, read_only=False)
    try:
        yield store
    finally:
        store.close()


def _nn(value: float | None) -> float | None:
    """NaN → None，保证 JSON 合法。"""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return value


@router.get("/overview")
async def overview(
    exp_store: ResearchStore | None = Depends(get_experiment_store),
):
    verdict_runs = exp_store.count_verdict_runs() if exp_store is not None else 0
    mpath = _market_db_path()
    if not Path(mpath).exists():
        return {
            "db_exists": False,
            "db_path": mpath,
            "feature_version": FEATURE_VERSION,
            "tables": _EMPTY_TABLES,
            "verdict_runs": verdict_runs,
            "market_refreshing": False,
        }

    # 若外部依赖覆盖了 get_market_store（如单测），优先尊重覆盖生成器
    try:
        mstore = MarketDataStore(mpath, read_only=True)
    except Exception:
        return {
            "db_exists": True,
            "db_path": mpath,
            "feature_version": FEATURE_VERSION,
            "tables": _EMPTY_TABLES,
            "verdict_runs": verdict_runs,
            "market_refreshing": True,
        }

    try:
        tables = mstore.table_stats()
    finally:
        mstore.close()

    return {
        "db_exists": True,
        "db_path": mpath,
        "feature_version": FEATURE_VERSION,
        "tables": tables,
        "verdict_runs": verdict_runs,
        "market_refreshing": False,
    }


@router.get("/verdicts")
async def verdicts(store: ResearchStore | None = Depends(get_experiment_store)):
    if store is None:
        return {"runs": []}
    return {"runs": store.load_verdict_runs()}


@router.delete("/verdicts/{run_id}")
async def delete_verdict(
    run_id: str,
    store: ResearchStore = Depends(get_experiment_write_store),
):
    """删除整轮判决(该 run_id 下全部因子行)。"""
    deleted = store.delete_verdict_run(run_id)
    if deleted == 0:
        raise HTTPException(status_code=404, detail=f"run 不存在: {run_id}")
    return {"deleted": deleted}


def _parse_backtest_run_json(run: dict) -> dict:
    for s in run["strategies"]:
        s["equity_curve"] = json.loads(s["equity_curve"]) if s.get("equity_curve") else {}
        s["params"] = json.loads(s["params"]) if s.get("params") else {}
        s["trades"] = json.loads(s["trades"]) if s.get("trades") else []
    return run


@router.get("/backtests")
async def backtests(
    include_detail: bool = True,
    limit: int = 100,
    store: ResearchStore | None = Depends(get_experiment_store),
):
    """历次回测结果 (倒序, 同 run 多策略并排)。include_detail=False 仅返回轻量指标与参数摘要。"""
    if store is None:
        return {"runs": []}
    bounded_limit = min(max(limit, 1), 500)
    runs = store.load_backtest_runs(limit=bounded_limit, include_detail=include_detail)
    return {"runs": [_parse_backtest_run_json(run) for run in runs]}


@router.get("/backtests/{run_id}")
async def backtest_detail(
    run_id: str,
    store: ResearchStore | None = Depends(get_experiment_store),
):
    """按需读取单轮完整回测详情（含净值曲线与成交明细）。"""
    if store is None:
        raise HTTPException(status_code=404, detail=f"run 不存在: {run_id}")
    run = store.get_backtest_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"run 不存在: {run_id}")
    return {"run": _parse_backtest_run_json(run)}


@router.delete("/backtests/{run_id}")
async def delete_backtest(
    run_id: str,
    store: ResearchStore = Depends(get_experiment_write_store),
):
    """删除整轮回测(该 run_id 下全部策略行)。"""
    deleted = store.delete_backtest_run(run_id)
    if deleted == 0:
        raise HTTPException(status_code=404, detail=f"run 不存在: {run_id}")
    return {"deleted": deleted}


@router.get("/symbols")
async def symbols(
    q: str = "",
    limit: int = 50,
    store: MarketDataStore | None = Depends(get_market_store),
):
    if store is None or not q:
        return []
    return store.search_instruments(q, limit=min(limit, 200))


@router.get("/bars/{symbol}")
async def bars(
    symbol: str,
    start: str | None = None,
    end: str | None = None,
    source: str = "qmt",
    store: MarketDataStore | None = Depends(get_market_store),
):
    start, end = _default_range(start, end)
    if store is None:
        return {"dates": [], "ohlc": [], "volume": []}
    df = store.load_bars_df([symbol], start, end, source)
    return {
        "dates": [d.strftime("%Y-%m-%d") for d in df["date"]],
        "ohlc": [
            [_nn(o), _nn(c), _nn(lo), _nn(h)]
            for o, c, lo, h in zip(df["open"], df["close"], df["low"], df["high"],
                                   strict=True)
        ],
        "volume": [_nn(v) for v in df["volume"]],
    }


@router.get("/features/{symbol}")
async def features(
    symbol: str,
    names: str = "return_20d,volatility_20d",
    start: str | None = None,
    end: str | None = None,
    store: MarketDataStore | None = Depends(get_market_store),
):
    requested = [n.strip() for n in names.split(",") if n.strip()]
    unknown = [n for n in requested if n not in TECHNICAL_COLUMNS]
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"未知特征名: {unknown}; 可选: {list(TECHNICAL_COLUMNS)}",
        )
    start, end = _default_range(start, end)
    if store is None:
        return {"dates": [], "series": {n: [] for n in requested}}
    df = store.load_features_df([symbol], start, end, FEATURE_VERSION)
    return {
        "dates": [d.strftime("%Y-%m-%d") for d in df["date"]],
        "series": {n: [_nn(v) for v in df[n]] for n in requested},
    }


def _default_range(start: str | None, end: str | None) -> tuple[str, str]:
    """默认近一年。"""
    if end is None:
        end = datetime.now().strftime("%Y-%m-%d")
    if start is None:
        start = (datetime.strptime(end, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")
    return start, end
