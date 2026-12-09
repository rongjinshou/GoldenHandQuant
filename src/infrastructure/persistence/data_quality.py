"""数据质量门禁 — `quant data status --check` 的检查引擎。

背景（2026-07-10 六西格玛体检 B3, 债务台账「面板级数据质量抽查未做」项）:
2025-11-25→2026-02-26 曾有 103,466 行特征 NULL 静默固化, 潜伏数周靠人肉偶然
发现。本模块把该事故的检测自动化为可挂验收链的门禁: 任一 FAIL 退出码非零。

阈值校准依据（2026-07-10 对生产 market.duckdb 实测）:
- 成熟区 NULL ma_20 = 0（修复后全年份为 0）→ 零容忍 FAIL 线;
- 预热区(距库内首根 bar < WARMUP_DAYS) NULL 属次新股合法, 不计。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

from src.domain.market.services.feature_engine import FEATURE_VERSION, WARMUP_DAYS

if TYPE_CHECKING:
    from src.infrastructure.persistence.market_data_store import MarketDataStore

PASS = "PASS"
WARN = "WARN"
FAIL = "FAIL"
SKIP = "SKIP"  # 外部对照源不可用: 不判定也不失败(门禁不绑死 tushare 库存在)

# 近窗常数列检查覆盖的列（全市场 60 日方差为 0 = 计算/入库退化）
_VARIANCE_SENTINEL_COLUMNS = ("close", "volume", "ma_20", "rsi_14", "atr_14")


@dataclass(slots=True, kw_only=True)
class CheckResult:
    name: str
    status: str  # PASS / WARN / FAIL
    detail: str


def has_failure(results: list[CheckResult]) -> bool:
    return any(r.status == FAIL for r in results)


def _one(conn: Any, sql: str, params: list[Any] | None = None) -> tuple[Any, ...]:
    row = conn.execute(sql, params).fetchone() if params is not None else conn.execute(sql).fetchone()
    assert row is not None
    return row


def run_quality_checks(
    store: MarketDataStore,
    *,
    today: date,
    warn_staleness_days: int = 6,
    fail_staleness_days: int = 10,
    ts_db_path: str = "data/tushare.duckdb",
) -> list[CheckResult]:
    """执行全部数据质量检查。today 注入以便测试与离线复核。"""
    conn = store._conn
    results: list[CheckResult] = []

    # 1) 固化事故哨兵: 成熟区(距库内首根 bar >= WARMUP_DAYS) NULL ma_20, 零容忍
    mature_null = _one(
        conn,
        f"""WITH firsts AS (SELECT symbol, MIN(date) AS d0 FROM bars GROUP BY symbol)
            SELECT COUNT(*) FROM stock_features f
            JOIN firsts b USING (symbol)
            WHERE f.date >= b.d0 + INTERVAL {int(WARMUP_DAYS)} DAY
              AND f.ma_20 IS NULL""",
    )[0]
    results.append(CheckResult(
        name="特征成熟区 NULL(固化哨兵)",
        status=PASS if mature_null == 0 else FAIL,
        detail=f"{mature_null} 行 (预热区次新股 NULL 不计; 零容忍)",
    ))

    # 2) bars 关键列完整性
    null_close = _one(conn, "SELECT COUNT(*) FROM bars WHERE close IS NULL")[0]
    results.append(CheckResult(
        name="bars NULL close",
        status=PASS if null_close == 0 else FAIL,
        detail=f"{null_close} 行",
    ))

    # 3) 新鲜度（bars 最新日期距今）
    max_bar = _one(conn, "SELECT MAX(date) FROM bars")[0]
    if max_bar is None:
        results.append(CheckResult(
            name="数据新鲜度", status=FAIL, detail="bars 为空库"))
    else:
        staleness = (today - max_bar).days
        if staleness > fail_staleness_days:
            status = FAIL
        elif staleness > warn_staleness_days:
            status = WARN
        else:
            status = PASS
        results.append(CheckResult(
            name="数据新鲜度", status=status,
            detail=(f"bars 最新 {max_bar}, 滞后 {staleness} 天 "
                    f"(WARN>{warn_staleness_days}, FAIL>{fail_staleness_days})"),
        ))

    # 4) features 与 bars 对齐（bars 刷了、特征没跟上 → 提示重跑 refresh）
    max_feat = _one(conn, "SELECT MAX(date) FROM stock_features")[0]
    if max_bar is not None:
        if max_feat is None:
            results.append(CheckResult(
                name="features 对齐 bars", status=WARN, detail="stock_features 为空"))
        else:
            lag = (max_bar - max_feat).days
            results.append(CheckResult(
                name="features 对齐 bars",
                status=PASS if lag <= 3 else WARN,
                detail=f"features 最新 {max_feat}, 落后 bars {lag} 天",
            ))

    # 5) 最新 QMT 交易日可投资股票逐标覆盖。只比 MAX(date) 会被少数股票更新制造假绿:
    # 2026-07-20 曾有 5,198 只最新 bars、仅 82 只同日 features, 旧门禁仍 PASS。
    # 指数等只服务趋势闸的 bars 不在 instruments，不应要求基本面/股票特征。
    latest_qmt_bar = _one(conn, "SELECT MAX(date) FROM bars WHERE source = 'qmt'")[0]
    if latest_qmt_bar is None:
        results.append(CheckResult(
            name="最新交易日特征覆盖率",
            status=SKIP,
            detail="无 QMT bars",
        ))
    else:
        eligible, covered = _one(
            conn,
            """WITH eligible AS (
                   SELECT b.symbol
                   FROM bars b
                   JOIN instruments i
                     ON i.symbol = b.symbol AND i.source = b.source
                   WHERE b.source = 'qmt'
                   GROUP BY b.symbol
                   HAVING MAX(b.date) = ? AND COUNT(*) >= 2
               ),
               covered AS (
                   SELECT DISTINCT symbol
                   FROM stock_features
                   WHERE feature_version = ? AND date = ?
               )
               SELECT COUNT(*), COUNT(c.symbol)
               FROM eligible e
               LEFT JOIN covered c USING (symbol)""",
            [latest_qmt_bar, FEATURE_VERSION, latest_qmt_bar],
        )
        eligible = int(eligible)
        covered = int(covered)
        missing = eligible - covered
        coverage = covered / eligible if eligible else 1.0
        results.append(CheckResult(
            name="最新交易日特征覆盖率",
            status=PASS if missing == 0 else FAIL,
            detail=(
                f"{latest_qmt_bar}: {covered}/{eligible} ({coverage:.2%}), "
                f"缺 {missing} 只 (instruments 内且至少 2 根 QMT bars; 零容忍)"
            ),
        ))

    # 6) fundamentals 与 bars 对齐
    max_fund = _one(conn, "SELECT MAX(date) FROM fundamental_snapshots")[0]
    if max_bar is not None:
        if max_fund is None:
            results.append(CheckResult(
                name="fundamentals 对齐 bars", status=WARN,
                detail="fundamental_snapshots 为空"))
        else:
            lag = (max_bar - max_fund).days
            results.append(CheckResult(
                name="fundamentals 对齐 bars",
                status=PASS if lag <= 3 else WARN,
                detail=f"fundamentals 最新 {max_fund}, 落后 bars {lag} 天",
            ))

    # 7) 近 60 日全市场常数列（方差=0/全 NULL = 退化, 台账「整窗方差=0 告警」项）
    if max_bar is not None and max_feat is not None:
        degenerate: list[str] = []
        for col in _VARIANCE_SENTINEL_COLUMNS:
            std = _one(
                conn,
                f"""SELECT stddev({col}) FROM stock_features
                    WHERE date >= ? - INTERVAL 60 DAY""",
                [max_feat],
            )[0]
            if std is None or std == 0:
                degenerate.append(col)
        results.append(CheckResult(
            name="近60日特征方差",
            status=PASS if not degenerate else WARN,
            detail="全部有效" if not degenerate else f"退化列: {', '.join(degenerate)}",
        ))

    # 8) 跨源重复（load 路径按 source 过滤, 重复无资金影响, 仅提示）
    cross_dup = _one(
        conn,
        """SELECT COUNT(*) FROM (
               SELECT symbol, date FROM bars GROUP BY 1, 2 HAVING COUNT(*) > 1)""",
    )[0]
    results.append(CheckResult(
        name="bars 跨源重复(symbol,date)",
        status=PASS if cross_dup == 0 else WARN,
        detail=f"{cross_dup} 组",
    ))

    # 9/10/11) 跨源对照(0712-mc1 DD-4) + 交易所日历前瞻余量(1209)
    results.append(check_cap_cross_source(conn, ts_db_path))
    results.append(check_name_freshness(conn, ts_db_path))
    results.append(check_trade_calendar_horizon(conn, today=today))

    return results


def check_trade_calendar_horizon(
    conn: Any,
    *,
    today: date,
    warn_ahead_days: int = 25,
) -> CheckResult:
    """交易所日历前瞻余量哨兵：表空 SKIP；已落后 today 则 FAIL；前瞻不足 warn_ahead_days 则 WARN。"""
    name = "trade_calendar 前瞻余量"
    try:
        total, max_cal = _one(conn, "SELECT COUNT(*), MAX(cal_date) FROM trade_calendar")
    except Exception as exc:
        return CheckResult(name=name, status=SKIP, detail=f"trade_calendar 不可读: {exc}")
    if not total or max_cal is None:
        return CheckResult(name=name, status=SKIP, detail="trade_calendar 为空(回退 bars 推导)")
    ahead = (max_cal - today).days
    if ahead < 0:
        return CheckResult(
            name=name,
            status=FAIL,
            detail=(
                f"trade_calendar 已过期: 最大已知 {max_cal} < {today} "
                "(请跑 scripts/sync_trade_calendar.py)"
            ),
        )
    if ahead < warn_ahead_days:
        return CheckResult(
            name=name,
            status=WARN,
            detail=(
                f"已知至 {max_cal}, 仅剩 {ahead} 天 < 预警线 {warn_ahead_days} 天 "
                "(年末请跑 scripts/sync_trade_calendar.py)"
            ),
        )
    return CheckResult(
        name=name,
        status=PASS,
        detail=f"已知至 {max_cal} (前瞻 {ahead} 天)",
    )


def _attach_ts(conn, ts_db_path: str, alias: str) -> bool:
    """挂载 tushare 对照库; 不可用返回 False(检查方 SKIP)。"""
    try:
        conn.execute(f"ATTACH '{ts_db_path}' AS {alias} (READ_ONLY)")
        return True
    except Exception:
        return False


def check_cap_cross_source(
    conn, ts_db_path: str = "data/tushare.duckdb", *,
    sample: int = 500, tol: float = 0.02, max_bad_ratio: float = 0.01,
) -> CheckResult:
    """C8 市值跨源偏差: 最新共同日抽样 |ours/theirs−1|>tol 的占比 > max_bad_ratio → FAIL。

    背景: MC-1(QMT 股本口径失真)由一次性审计发现, 此检查将其固化为常驻门禁——
    任一侧口径漂移回归(如 sync 断供后静默退回 QMT 值)在此被拦。
    """
    name = "市值跨源偏差(C8)"
    if not _attach_ts(conn, ts_db_path, "tsq"):
        return CheckResult(name=name, status=SKIP,
                           detail=f"对照库不可用({ts_db_path})")
    try:
        row = conn.execute(
            """WITH d AS (SELECT MAX(trade_date) AS md FROM tsq.ts_daily_basic),
               j AS (
                 SELECT f.market_cap / (t.total_mv * 10000.0) AS ratio
                 FROM fundamental_snapshots f
                 JOIN tsq.ts_daily_basic t
                   ON t.ts_code = f.symbol
                  AND t.trade_date = (SELECT md FROM d)
                  AND f.date = strptime(t.trade_date, '%Y%m%d')::DATE
                 WHERE f.market_cap > 0 AND t.total_mv > 0
                 ORDER BY random() LIMIT ?)
               SELECT COUNT(*),
                      SUM(CASE WHEN abs(ratio - 1) > ? THEN 1 ELSE 0 END)
               FROM j""",
            [sample, tol],
        ).fetchone()
        n, bad = int(row[0] or 0), int(row[1] or 0)
    finally:
        conn.execute("DETACH tsq")
    if n == 0:
        return CheckResult(name=name, status=SKIP, detail="无共同日可对照")
    ratio = bad / n
    return CheckResult(
        name=name,
        status=PASS if ratio <= max_bad_ratio else FAIL,
        detail=f"抽样 {n}, >{tol:.0%} 偏差 {bad} ({ratio:.1%}; 阈 {max_bad_ratio:.0%})",
    )


def check_name_freshness(
    conn, ts_db_path: str = "data/tushare.duckdb", *, warn_threshold: int = 50,
) -> CheckResult:
    """C9 名称新鲜度: instruments.name 落后交易所最新名的只数(观察级, 不 FAIL)。

    背景: 2026-04 戴帽潮 instruments 快照未跟上(228 只), 影响一切按当前名过滤的场景。
    """
    name = "instruments 名称新鲜度(C9)"
    if not _attach_ts(conn, ts_db_path, "tsn"):
        return CheckResult(name=name, status=SKIP,
                           detail=f"对照库不可用({ts_db_path})")
    try:
        stale = conn.execute(
            """SELECT COUNT(DISTINCT i.symbol)
               FROM instruments i
               JOIN tsn.ts_stock_basic s
                 ON s.ts_code = i.symbol AND s.list_status = 'L'
               WHERE i.delist_date IS NULL
                 AND replace(i.name, ' ', '') <> replace(s.name, ' ', '')"""
        ).fetchone()[0]
    except Exception as exc:
        conn.execute("DETACH tsn")
        return CheckResult(name=name, status=SKIP, detail=f"对照表不可用: {exc}")
    conn.execute("DETACH tsn")
    return CheckResult(
        name=name,
        status=PASS if stale <= warn_threshold else WARN,
        detail=f"{stale} 只名称落后交易所最新名(阈 {warn_threshold}; "
               f"scripts/refresh_instrument_names.py 可刷)",
    )
