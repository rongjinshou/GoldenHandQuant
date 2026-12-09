"""交易所日历多源同步薄壳 → market.duckdb `trade_calendar`。

源优先级：
1. Tushare `trade_cal(exchange="SSE")`（配置了有效 `TUSHARE_TOKEN` 时使用）；
2. AkShare 新浪沪市全史交易日历 `tool_trade_date_hist_sina`（免 Token，与上交所全史 100% 吻合）；
3. 深交所官方月度日历 JSON 接口 `szse.cn`（免 Token、免 JS 运行时直连兜底）。
年末当在线源仅覆盖至当年 12-31 时，自动续接已核实的中国政府网次年法定节假日安排（如 2027）。

用法：
  python scripts/sync_trade_calendar.py [--start 2015-01-01] [--db data/market.duckdb]
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.infrastructure.persistence.market_data_store import MarketDataStore  # noqa: E402
from src.infrastructure.persistence.trade_calendar_sync import (  # noqa: E402
    expand_open_dates_to_calendar,
    sync_trade_calendar_to_store,
)

_SZSE_MONTH_URL = "https://www.szse.cn/api/report/exchange/onepersistenthour/monthList"


def _fetch_tushare(start: date) -> list[tuple[date, bool]] | None:
    token = os.environ.get("TUSHARE_TOKEN")
    if not token:
        return None
    try:
        import tushare as ts

        pro = ts.pro_api(token)
        pro._DataApi__token = token
        if os.environ.get("TUSHARE_HTTP_URL"):
            pro._DataApi__http_url = os.environ["TUSHARE_HTTP_URL"]
        df = pro.trade_cal(
            exchange="SSE",
            start_date=start.strftime("%Y%m%d"),
            end_date="20991231",
        )
        if df is None or df.empty:
            return None
        return [
            (datetime.strptime(str(r["cal_date"]), "%Y%m%d").date(), int(r["is_open"]) == 1)
            for _, r in df.iterrows()
        ]
    except Exception as exc:
        print(f"[sync-calendar] tushare 跳过: {exc!r}"[:160])
        return None


def _fetch_akshare_sina(start: date) -> list[tuple[date, bool]] | None:
    try:
        import akshare as ak

        df = ak.tool_trade_date_hist_sina()
        if df is None or df.empty or "trade_date" not in df.columns:
            return None
        open_dates = [
            d
            if isinstance(d, date) and not isinstance(d, datetime)
            else datetime.strptime(str(d)[:10], "%Y-%m-%d").date()
            for d in df["trade_date"].tolist()
        ]
        return expand_open_dates_to_calendar(open_dates, start=start)
    except Exception as exc:
        print(f"[sync-calendar] akshare_sina 失败: {exc!r}"[:160])
        return None


def _fetch_szse_official(start: date) -> list[tuple[date, bool]] | None:
    """直连深交所官方月度日历接口逐月拉取（免 Token、免第三方收割 SDK）。"""
    today = date.today()
    max_year = today.year + 2
    rows: list[tuple[date, bool]] = []
    try:
        with requests.Session() as session:
            session.headers.update({"User-Agent": "Mozilla/5.0"})
            year, month = start.year, start.month
            while year <= max_year:
                ym = f"{year:04d}-{month:02d}"
                resp = session.get(_SZSE_MONTH_URL, params={"month": ym}, timeout=10)
                resp.raise_for_status()
                data = resp.json().get("data") or []
                if not data:
                    if (year, month) > (today.year, today.month):
                        break
                    raise ValueError(f"深交所 {ym} 返回空日历")
                for item in data:
                    d = datetime.strptime(str(item["jyrq"]), "%Y-%m-%d").date()
                    if d >= start:
                        rows.append((d, str(item.get("jybz")) == "1"))
                if month == 12:
                    year += 1
                    month = 1
                else:
                    month += 1
        return rows or None
    except Exception as exc:
        print(f"[sync-calendar] szse_official 失败: {exc!r}"[:160])
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description="交易所日历多源同步")
    ap.add_argument("--db", default="data/market.duckdb")
    ap.add_argument("--start", default="2015-01-01")
    ap.add_argument(
        "--no-statutory-supplement",
        action="store_true",
        help="禁用国务院已发布次年法定休市续接，仅入库在线交易所源原始区间",
    )
    ap.add_argument(
        "--allow-shrink",
        action="store_true",
        help="允许新日历已知末端早于库内现有最大日期",
    )
    args = ap.parse_args()
    start_date = datetime.strptime(args.start, "%Y-%m-%d").date()

    with MarketDataStore(args.db, read_only=False) as store:
        summary = sync_trade_calendar_to_store(
            store,
            start=start_date,
            fetch_primary=_fetch_tushare,
            fetch_secondary=_fetch_akshare_sina,
            fetch_tertiary=_fetch_szse_official,
            supplement_statutory=not args.no_statutory_supplement,
            allow_shrink=args.allow_shrink,
        )

    print(
        f"trade_calendar 入库 {summary['written']} 天(开市 {summary['open_days']}), "
        f"区间 {summary['start_date']} ~ {summary['known_until']}, "
        f"来源 {summary['source']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
