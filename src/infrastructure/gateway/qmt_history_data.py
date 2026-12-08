"""QMT 历史数据获取器实现（纯 xtquant.xtdata 直连，无本地 CSV 冗余缓存）。

存储职责：QMT 客户端本地库（download_history_data 幂等）+ market.duckdb（fetch_meta 履约账本）；
早期每股 CSV 透明缓存与 `_fetch_meta.json` 已于 1201-legacy-data-retirement 彻底移除。
"""

from __future__ import annotations

import logging

import pandas as pd

from src.domain.market.interfaces.gateways.history_fetcher import IHistoryDataFetcher
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.timeframe import Timeframe

from .xtquant_client import xtdata

logger = logging.getLogger(__name__)


class QmtHistoryDataFetcher(IHistoryDataFetcher):
    """基于 xtquant.xtdata 的历史 K 线获取器。"""

    def fetch_history_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        start_date: str,
        end_date: str,
    ) -> list[Bar]:
        """获取指定区间前复权历史 K 线及不复权收盘价。"""
        if xtdata is None:
            raise ImportError("xtquant module not found. Please install it on Windows with QMT.")

        qmt_start_date = start_date.replace("-", "")
        qmt_end_date = end_date.replace("-", "")

        try:
            xtdata.download_history_data(
                stock_code=symbol,
                period=timeframe.value,
                start_time=qmt_start_date,
                end_time=qmt_end_date,
            )
        except Exception as e:
            logger.warning("download_history_data failed for %s: %s", symbol, e)

        data_map = xtdata.get_market_data_ex(
            field_list=["open", "high", "low", "close", "volume"],
            stock_list=[symbol],
            period=timeframe.value,
            start_time=qmt_start_date,
            end_time=qmt_end_date,
            dividend_type="front",
            fill_data=False,
        )

        if symbol not in data_map or data_map[symbol].empty:
            logger.debug("No data found for %s via QMT.", symbol)
            return []

        raw_df = data_map[symbol]
        raw_df.index.name = "datetime"
        try:
            if raw_df.index.dtype == "int64":
                raw_df.index = pd.to_datetime(raw_df.index, unit="ms")
            else:
                raw_df.index = pd.to_datetime(raw_df.index)
        except Exception as e:
            logger.warning("[%s] Error parsing dates: %s", symbol, e)

        df = raw_df.reset_index().sort_values("datetime")
        if df.empty:
            return []

        unadjusted_close_map: dict = {}
        try:
            unadj_map = xtdata.get_market_data_ex(
                field_list=["close"],
                stock_list=[symbol],
                period=timeframe.value,
                start_time=qmt_start_date,
                end_time=qmt_end_date,
                dividend_type="none",
                fill_data=False,
            )
            if symbol in unadj_map and not unadj_map[symbol].empty:
                unadjusted_close_map = unadj_map[symbol]["close"].to_dict()
        except Exception as e:
            logger.warning(
                "unadjusted close fetch failed for %s: %s; unadjusted_close=0.0",
                symbol, e,
            )

        bars: list[Bar] = []
        for _, row in df.iterrows():
            try:
                vol = int(row["volume"])
                ts = row["datetime"]
                unadj_close = float(unadjusted_close_map.get(ts, 0.0))
                bars.append(
                    Bar(
                        symbol=symbol,
                        timeframe=timeframe,
                        timestamp=ts.to_pydatetime(),
                        open=float(row["open"]),
                        high=float(row["high"]),
                        low=float(row["low"]),
                        close=float(row["close"]),
                        volume=float(vol),
                        unadjusted_close=unadj_close,
                    )
                )
            except (KeyError, ValueError):
                continue

        return bars

    def fetch(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
    ) -> dict[str, list[Bar]]:
        """批量获取多只标的的日线历史 K 线。"""
        result: dict[str, list[Bar]] = {}
        for sym in symbols:
            bars = self.fetch_history_bars(
                symbol=sym,
                timeframe=Timeframe.DAY_1,
                start_date=start_date,
                end_date=end_date,
            )
            if bars:
                result[sym] = bars
        return result
