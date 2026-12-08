from abc import ABC, abstractmethod

from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.timeframe import Timeframe


class IHistoryDataFetcher(ABC):
    """历史数据获取接口。"""

    @abstractmethod
    def fetch_history_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        start_date: str,
        end_date: str
    ) -> list[Bar]:
        """获取历史 K 线数据。

        Args:
            symbol: 标的代码 (如 '600000.SH').
            timeframe: K 线周期.
            start_date: 开始日期 (YYYY-MM-DD).
            end_date: 结束日期 (YYYY-MM-DD).

        Returns:
            list[Bar]: K 线列表.
        """
        ...

    def fetch_history_bars_batch(
        self,
        symbols: list[str],
        timeframe: Timeframe,
        start_date: str,
        end_date: str,
    ) -> list[Bar]:
        """批量获取多个标的的历史 K 线（默认逐标的委派，列存网关可重写为单次查询）。"""
        out: list[Bar] = []
        for sym in symbols:
            out.extend(self.fetch_history_bars(sym, timeframe, start_date, end_date))
        return out
