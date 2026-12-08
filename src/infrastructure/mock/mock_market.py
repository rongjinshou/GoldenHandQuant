"""基于内存的模拟行情网关（bisect_right O(log N) 时间切片优化）。"""

from __future__ import annotations

from bisect import bisect_right
from datetime import datetime

import pandas as pd

from src.domain.market.interfaces.gateways.market_gateway import IMarketGateway
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.timeframe import Timeframe


class MockMarketGateway(IMarketGateway):
    """基于内存的模拟行情网关。"""

    def __init__(self, initial_data: dict[str, dict[Timeframe, list[Bar]]] | None = None) -> None:
        self.data: dict[str, dict[Timeframe, list[Bar]]] = initial_data or {}
        self._timestamps: dict[str, dict[Timeframe, list[datetime]]] = {}
        self._current_time: datetime = datetime.min
        for sym, tf_map in self.data.items():
            self._timestamps[sym] = {}
            for tf, bars in tf_map.items():
                bars.sort(key=lambda x: x.timestamp)
                self._timestamps[sym][tf] = [b.timestamp for b in bars]

    def set_current_time(self, dt: datetime) -> None:
        """设置当前模拟时间。"""
        self._current_time = dt

    def get_recent_bars(self, symbol: str, timeframe: Timeframe, limit: int) -> list[Bar]:
        """按二分查找在 O(log N) 内获取截至当前时间的最近 limit 根 K 线（防偷看）。"""
        if limit <= 0:
            return []
        tf_map = self.data.get(symbol)
        if tf_map is None:
            return []
        all_bars = tf_map.get(timeframe)
        if not all_bars:
            return []

        ts_map = self._timestamps.setdefault(symbol, {})
        ts_list = ts_map.get(timeframe)
        if ts_list is None or len(ts_list) != len(all_bars):
            ts_list = [b.timestamp for b in all_bars]
            ts_map[timeframe] = ts_list

        idx = bisect_right(ts_list, self._current_time)
        if idx == 0:
            return []
        start = idx - limit if idx > limit else 0
        return all_bars[start:idx]

    def load_bars(self, bars: list[Bar]) -> None:
        """批量加载 K 线数据（单遍按 symbol 分组）。"""
        if not bars:
            return
        grouped_bars: dict[str, list[Bar]] = {}
        for bar in bars:
            grouped_bars.setdefault(bar.symbol, []).append(bar)

        for symbol, symbol_bars in grouped_bars.items():
            self.add_bars(symbol, symbol_bars)

    def load_data(self, df: pd.DataFrame, timeframe: Timeframe = Timeframe.DAY_1) -> None:
        """从 DataFrame 加载数据。"""
        required_cols = {"datetime", "symbol", "open", "high", "low", "close", "volume"}
        if not required_cols.issubset(df.columns):
            missing = required_cols - set(df.columns)
            raise ValueError(f"DataFrame missing required columns: {missing}")

        has_unadjusted = "unadjusted_close" in df.columns
        for symbol, group in df.groupby("symbol"):
            bars: list[Bar] = []
            for _, row in group.iterrows():
                dt = row["datetime"]
                if not isinstance(dt, datetime):
                    dt = pd.to_datetime(dt).to_pydatetime()
                unadjusted_close = float(row["unadjusted_close"]) if has_unadjusted else 0.0
                bars.append(
                    Bar(
                        symbol=str(symbol),
                        timeframe=timeframe,
                        timestamp=dt,
                        open=float(row["open"]),
                        high=float(row["high"]),
                        low=float(row["low"]),
                        close=float(row["close"]),
                        volume=float(row["volume"]),
                        unadjusted_close=unadjusted_close,
                    )
                )
            self.add_bars(str(symbol), bars)

    def add_bars(self, symbol: str, bars: list[Bar]) -> None:
        """添加行情数据并同步更新升序时间戳索引。"""
        if not bars:
            return
        sym_map = self.data.setdefault(symbol, {})
        ts_map = self._timestamps.setdefault(symbol, {})
        touched_tfs: set[Timeframe] = set()
        for bar in bars:
            tf = bar.timeframe
            sym_map.setdefault(tf, []).append(bar)
            touched_tfs.add(tf)

        for tf in touched_tfs:
            bucket = sym_map[tf]
            bucket.sort(key=lambda x: x.timestamp)
            ts_map[tf] = [b.timestamp for b in bucket]

    def last_bar_timestamp(self, symbol: str, timeframe: Timeframe) -> datetime | None:
        """已加载数据的全局末根时间（不受 current_time 截断）— 回测退市强平判定专用。"""
        bars = self.data.get(symbol, {}).get(timeframe)
        return bars[-1].timestamp if bars else None

    def get_all_timestamps(self, timeframe: Timeframe) -> list[datetime]:
        """获取指定周期下的所有去重升序时间戳。"""
        timestamps: set[datetime] = set()
        for symbol_ts in self._timestamps.values():
            ts_list = symbol_ts.get(timeframe)
            if ts_list:
                timestamps.update(ts_list)
        # 防御性兜底：若外部直接构造/修改了 self.data 而未走 add_bars
        for sym, symbol_data in self.data.items():
            if timeframe in symbol_data and timeframe not in self._timestamps.get(sym, {}):
                for bar in symbol_data[timeframe]:
                    timestamps.add(bar.timestamp)
        return sorted(timestamps)
