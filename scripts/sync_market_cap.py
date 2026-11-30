"""日增量市值同步薄壳: bars 最新交易日的 market_cap ← 时点总市值。

源优先级: tushare daily_basic → akshare 东方财富快照 → 新浪快照(盘后≈收盘)。
全部来源失败时退出码 1(口径漂移必须显性, 设计 DD-3)。影子盘编排上午段自动调用。
用法: python scripts/sync_market_cap.py [--db data/market.duckdb]
"""
import argparse
import math
import os
import re
import sys
from pathlib import Path

import demjson3
import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import duckdb  # noqa: E402

from src.infrastructure.persistence.cap_regime import (  # noqa: E402
    apply_market_cap_update,
    fetch_recent_bar_dates,
    resolve_market_cap_payload,
)

_SINA_COUNT_URL = (
    "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "Market_Center.getHQNodeStockCount?node=hs_a"
)
_SINA_DATA_URL = (
    "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "Market_Center.getHQNodeData"
)
_SINA_PAGE_SIZE = 80


def _fetch_tushare(day: str) -> dict[str, float] | None:
    token = os.environ.get("TUSHARE_TOKEN")
    if not token:
        return None
    try:
        import tushare as ts
        pro = ts.pro_api(token)
        pro._DataApi__token = token
        if os.environ.get("TUSHARE_HTTP_URL"):
            pro._DataApi__http_url = os.environ["TUSHARE_HTTP_URL"]
        df = pro.daily_basic(trade_date=day)
        if df is None or df.empty:
            return None
        return {str(r["ts_code"]): float(r["total_mv"]) * 10000.0
                for _, r in df.iterrows() if r.get("total_mv")}
    except Exception as exc:
        print(f"[sync-cap] tushare 失败: {exc!r}"[:120])
        return None


def _fetch_akshare() -> dict[str, float] | None:
    try:
        import akshare as ak
        df = ak.stock_zh_a_spot_em()
        if df is None or df.empty or "总市值" not in df.columns:
            return None
        out: dict[str, float] = {}
        for _, r in df.iterrows():
            code = str(r["代码"])
            mv = r["总市值"]
            if mv is None or mv != mv:  # NaN
                continue
            suffix = ".SH" if code.startswith(("6",)) else (".BJ" if code.startswith(("4", "8", "9")) else ".SZ")
            out[f"{code}{suffix}"] = float(mv)
        return out or None
    except Exception as exc:
        print(f"[sync-cap] akshare 失败: {exc!r}"[:120])
        return None


def _sina_symbol(raw: object) -> str | None:
    value = str(raw).lower()
    suffixes = {"sh": ".SH", "sz": ".SZ", "bj": ".BJ"}
    prefix = value[:2]
    if prefix not in suffixes or len(value) != 8 or not value[2:].isdigit():
        return None
    return f"{value[2:]}{suffixes[prefix]}"


def _fetch_sina(
    *,
    min_count: int = 4000,
    min_ratio: float = 0.95,
) -> dict[str, float] | None:
    """读取新浪 A 股快照总市值，完整性不足时整源失败。"""
    try:
        with requests.Session() as session:
            count_response = session.get(_SINA_COUNT_URL, timeout=15)
            count_response.raise_for_status()
            match = re.search(r"\d+", count_response.text)
            if match is None:
                raise ValueError("声明总数不可解析")
            declared_count = int(match.group())
            page_count = math.ceil(declared_count / _SINA_PAGE_SIZE)
            payload = {
                "num": str(_SINA_PAGE_SIZE),
                "sort": "symbol",
                "asc": "1",
                "node": "hs_a",
                "symbol": "",
                "_s_r_a": "page",
            }
            rows: list[dict] = []
            for page in range(1, page_count + 1):
                response = session.get(
                    _SINA_DATA_URL,
                    params={**payload, "page": str(page)},
                    timeout=15,
                )
                response.raise_for_status()
                batch = demjson3.decode(response.text)
                if not isinstance(batch, list):
                    raise ValueError(f"第 {page} 页响应不是列表")
                rows.extend(batch)

        caps: dict[str, float] = {}
        for row in rows:
            symbol = _sina_symbol(row.get("symbol"))
            try:
                market_cap = float(row.get("mktcap")) * 10_000.0
            except (TypeError, ValueError):
                continue
            if symbol is not None and market_cap > 0:
                caps[symbol] = market_cap

        required = max(min_count, math.ceil(declared_count * min_ratio))
        if len(caps) < required:
            raise ValueError(f"有效总市值仅 {len(caps)}/{declared_count}, 要求至少 {required}")
        return caps
    except Exception as exc:
        print(f"[sync-cap] sina 失败: {exc!r}"[:160])
        return None


def sync_market_cap_file(
    db_path: str,
    *,
    fetch_primary=_fetch_tushare,
    fetch_fallback=_fetch_akshare,
    fetch_tertiary=_fetch_sina,
) -> dict:
    """分阶段同步：只读取最新交易日并释放连接 → 无锁网络拉取 → 极短写连接落库。"""
    ro_con = duckdb.connect(db_path, read_only=True)
    try:
        days = fetch_recent_bar_dates(ro_con)
    finally:
        ro_con.close()

    day, caps, source = resolve_market_cap_payload(
        days,
        fetch_primary=fetch_primary,
        fetch_fallback=fetch_fallback,
        fetch_tertiary=fetch_tertiary,
    )

    rw_con = duckdb.connect(db_path, read_only=False)
    try:
        updated = apply_market_cap_update(rw_con, day, caps)
    finally:
        rw_con.close()
    return {"day": day.isoformat(), "updated": updated, "source": source}


def main() -> int:
    parser = argparse.ArgumentParser(description="日增量市值同步")
    parser.add_argument("--db", default="data/market.duckdb")
    args = parser.parse_args()
    try:
        result = sync_market_cap_file(args.db)
    except RuntimeError as exc:
        print(f"[sync-cap] ✗ {exc}")
        return 1
    print(f"[sync-cap] ✓ {result['day']} 覆写 {result['updated']} 行 (源: {result['source']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
