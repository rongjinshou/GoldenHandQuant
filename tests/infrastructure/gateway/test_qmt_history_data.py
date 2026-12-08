"""QMT 历史数据获取器单元测试（纯 xtdata 直连，无本地 CSV 缓存副作用）。"""

from unittest.mock import patch

import pandas as pd
import pytest

from src.domain.market.value_objects.timeframe import Timeframe
from src.infrastructure.gateway.qmt_history_data import QmtHistoryDataFetcher


def _ms(d: str) -> int:
    """日期字符串 -> QMT 毫秒时间戳。"""
    return int(pd.Timestamp(d).value // 10**6)


class TestQmtHistoryDataFetcher:
    @pytest.fixture
    def mock_xtdata(self):
        with patch("src.infrastructure.gateway.qmt_history_data.xtdata") as mock:
            yield mock

    @pytest.fixture
    def fetcher(self):
        return QmtHistoryDataFetcher()

    def test_fetch_history_bars_should_download_and_return_bars(self, fetcher, mock_xtdata):
        symbol = "000001.SZ"
        timestamps = [_ms("2023-01-01"), _ms("2023-01-02")]
        df = pd.DataFrame(
            {
                "open": [10.0, 10.5],
                "high": [11.0, 11.5],
                "low": [9.0, 9.5],
                "close": [10.5, 11.0],
                "volume": [1000, 2000],
            },
            index=timestamps,
        )
        df_unadjusted = pd.DataFrame({"close": [10.8, 11.2]}, index=timestamps)
        mock_xtdata.get_market_data_ex.side_effect = [
            {symbol: df},
            {symbol: df_unadjusted},
        ]

        bars = fetcher.fetch_history_bars(symbol, Timeframe.DAY_1, "2023-01-01", "2023-01-02")

        mock_xtdata.download_history_data.assert_called_once()
        assert mock_xtdata.get_market_data_ex.call_count == 2
        first_call_kwargs = mock_xtdata.get_market_data_ex.call_args_list[0][1]
        assert first_call_kwargs["stock_list"] == [symbol]
        assert first_call_kwargs["dividend_type"] == "front"
        assert len(bars) == 2
        assert bars[0].symbol == symbol
        assert bars[0].close == 10.5
        assert bars[0].volume == 1000.0

    def test_fetch_history_bars_empty_data_should_return_empty_list(self, fetcher, mock_xtdata):
        mock_xtdata.get_market_data_ex.return_value = {}
        bars = fetcher.fetch_history_bars("000001.SZ", Timeframe.DAY_1, "2023-01-01", "2023-01-02")
        assert bars == []

    def test_fetch_history_bars_should_convert_time_format(self, fetcher, mock_xtdata):
        mock_xtdata.get_market_data_ex.return_value = {}
        fetcher.fetch_history_bars("000001.SZ", Timeframe.DAY_1, "2023-01-01", "2023-01-15")
        call_kwargs = mock_xtdata.download_history_data.call_args[1]
        assert call_kwargs["start_time"] == "20230101"
        assert call_kwargs["end_time"] == "20230115"

    def test_download_exception_logged_not_swallowed(self, fetcher, mock_xtdata, caplog):
        symbol = "000001.SZ"
        ts = [_ms("2023-01-01"), _ms("2023-01-02")]
        df_front = pd.DataFrame(
            {
                "open": [10.0, 10.5],
                "high": [11.0, 11.5],
                "low": [9.0, 9.5],
                "close": [10.5, 11.0],
                "volume": [1000, 2000],
            },
            index=ts,
        )
        df_unadj = pd.DataFrame({"close": [10.8, 11.2]}, index=ts)
        mock_xtdata.download_history_data.side_effect = RuntimeError("boom")
        mock_xtdata.get_market_data_ex.side_effect = [{symbol: df_front}, {symbol: df_unadj}]

        with caplog.at_level("WARNING"):
            bars = fetcher.fetch_history_bars(symbol, Timeframe.DAY_1, "2023-01-01", "2023-01-02")

        assert "download_history_data failed" in caplog.text
        assert "boom" in caplog.text
        assert len(bars) == 2

    def test_unadjusted_close_failure_logged(self, fetcher, mock_xtdata, caplog):
        symbol = "000001.SZ"
        ts = [_ms("2023-01-01"), _ms("2023-01-02")]
        df_front = pd.DataFrame(
            {
                "open": [10.0, 10.5],
                "high": [11.0, 11.5],
                "low": [9.0, 9.5],
                "close": [10.5, 11.0],
                "volume": [1000, 2000],
            },
            index=ts,
        )
        mock_xtdata.get_market_data_ex.side_effect = [{symbol: df_front}, RuntimeError("unadj boom")]

        with caplog.at_level("WARNING"):
            bars = fetcher.fetch_history_bars(symbol, Timeframe.DAY_1, "2023-01-01", "2023-01-02")

        assert "unadjusted close fetch failed" in caplog.text
        assert len(bars) == 2
        assert bars[0].unadjusted_close == 0.0

    def test_csv_cache_kwarg_is_retired_and_zero_files_written(self, mock_xtdata, tmp_path, monkeypatch):
        """1201-legacy-data-retirement: csv_cache 参数已移除，工作目录零 CSV/_fetch_meta 落盘。"""
        with pytest.raises(TypeError):
            QmtHistoryDataFetcher(csv_cache=True)  # type: ignore[call-arg]

        monkeypatch.chdir(tmp_path)
        symbol = "000001.SZ"
        df = pd.DataFrame(
            {"open": [10.0], "high": [11.0], "low": [9.0], "close": [10.5], "volume": [1000]},
            index=[_ms("2023-01-01")],
        )
        mock_xtdata.get_market_data_ex.return_value = {symbol: df}

        bars = QmtHistoryDataFetcher().fetch_history_bars(
            symbol, Timeframe.DAY_1, "2023-01-01", "2023-01-02"
        )
        assert len(bars) == 1
        assert list(tmp_path.iterdir()) == []
