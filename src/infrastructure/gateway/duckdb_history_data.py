"""DuckDB 历史数据源 — 回测直接消费 market.duckdb 前复权日线（含全市场单次批量查询）。

与因子研究共库（同一份数据口径），QMT 不在线也能跑全市场回测；
库内缺失的标的（如指数）自动回退既有 fetcher。
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time

import duckdb

from src.domain.market.interfaces.gateways.history_fetcher import IHistoryDataFetcher
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.timeframe import Timeframe

logger = logging.getLogger(__name__)
_MIN_TIME = time.min


class DuckDBHistoryDataFetcher(IHistoryDataFetcher):
    """从 market.duckdb 只读加载前复权日线。"""

    def __init__(
        self,
        db_path: str = "data/market.duckdb",
        fallback: IHistoryDataFetcher | None = None,
    ) -> None:
        self._conn = duckdb.connect(db_path, read_only=True)
        self._fallback = fallback

    def close(self) -> None:
        self._conn.close()

    def fetch_history_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        start_date: str,
        end_date: str,
    ) -> list[Bar]:
        if timeframe != Timeframe.DAY_1:
            return self._fall_back(
                symbol, timeframe, start_date, end_date,
                reason=f"库仅日线, 请求 {timeframe.value}",
            )

        rows = self._conn.execute(
            """SELECT date, open, high, low, close, volume, prev_close
               FROM bars WHERE symbol = ? AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
               ORDER BY date""",
            [symbol, start_date, end_date],
        ).fetchall()

        if not rows:
            return self._fall_back(
                symbol, timeframe, start_date, end_date,
                reason="库内无该标的区间数据",
            )

        return [
            Bar(
                symbol=symbol,
                timeframe=Timeframe.DAY_1,
                timestamp=datetime.combine(row[0], _MIN_TIME),
                open=row[1],
                high=row[2],
                low=row[3],
                close=row[4],
                volume=row[5],
                prev_close=row[6],
            )
            for row in rows
        ]

    def fetch_history_bars_batch(
        self,
        symbols: list[str],
        timeframe: Timeframe,
        start_date: str,
        end_date: str,
    ) -> list[Bar]:
        """单次列存扫描加载全部请求标的的日线，仅对库内缺失标的回退 fallback。"""
        if not symbols:
            return []
        if timeframe != Timeframe.DAY_1:
            out: list[Bar] = []
            for sym in symbols:
                out.extend(
                    self._fall_back(
                        sym, timeframe, start_date, end_date,
                        reason=f"库仅日线, 请求 {timeframe.value}",
                    )
                )
            return out

        unique_symbols = list(dict.fromkeys(symbols))
        rows = self._conn.execute(
            """SELECT symbol, date, open, high, low, close, volume, prev_close
               FROM bars
               WHERE symbol = ANY(?)
                 AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
               ORDER BY symbol, date""",
            [unique_symbols, start_date, end_date],
        ).fetchall()

        dt_cache: dict[date, datetime] = {}
        found_symbols: set[str] = set()
        bars: list[Bar] = []
        tf_day = Timeframe.DAY_1

        for sym, d, o, h, low_p, c, vol, pc in rows:
            found_symbols.add(sym)
            ts = dt_cache.get(d)
            if ts is None:
                ts = datetime.combine(d, _MIN_TIME)
                dt_cache[d] = ts
            bars.append(
                Bar(
                    symbol=sym,
                    timeframe=tf_day,
                    timestamp=ts,
                    open=o,
                    high=h,
                    low=low_p,
                    close=c,
                    volume=vol,
                    prev_close=pc,
                )
            )

        for sym in unique_symbols:
            if sym not in found_symbols:
                bars.extend(
                    self._fall_back(
                        sym, timeframe, start_date, end_date,
                        reason="库内无该标的区间数据",
                    )
                )
        return bars

    def _fall_back(
        self,
        symbol: str,
        timeframe: Timeframe,
        start_date: str,
        end_date: str,
        *,
        reason: str,
    ) -> list[Bar]:
        if self._fallback is None:
            logger.warning("DuckDB 数据源缺数且无回退: %s (%s)", symbol, reason)
            return []
        logger.info("DuckDB 数据源回退 %s: %s", symbol, reason)
        return self._fallback.fetch_history_bars(symbol, timeframe, start_date, end_date)
