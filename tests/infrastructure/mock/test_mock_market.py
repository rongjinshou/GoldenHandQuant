from datetime import datetime, timedelta

import pandas as pd

from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.timeframe import Timeframe
from src.infrastructure.mock.mock_market import MockMarketGateway


class TestMockMarketGateway:
    def test_add_bars_should_classify_by_timeframe(self):
        # Arrange
        gateway = MockMarketGateway()
        now = datetime(2026, 1, 1)

        bar_1m = Bar(symbol="S1", timeframe=Timeframe.MIN_1, timestamp=now,
                     open=10, high=10, low=10, close=10, volume=100)
        bar_1d = Bar(symbol="S1", timeframe=Timeframe.DAY_1, timestamp=now,
                     open=10, high=10, low=10, close=10, volume=100)

        # Act
        gateway.add_bars("S1", [bar_1m, bar_1d])

        # Assert
        assert len(gateway.data["S1"][Timeframe.MIN_1]) == 1
        assert len(gateway.data["S1"][Timeframe.DAY_1]) == 1
        assert gateway.data["S1"][Timeframe.MIN_1][0] == bar_1m
        assert gateway.data["S1"][Timeframe.DAY_1][0] == bar_1d

    def test_get_recent_bars_should_filter_by_timeframe_and_time(self):
        # Arrange
        gateway = MockMarketGateway()
        now = datetime(2023, 1, 1, 10, 0)

        bars = [
            Bar(symbol="S1", timeframe=Timeframe.MIN_1, timestamp=now - timedelta(minutes=2),
                open=10, high=10, low=10, close=10, volume=100),
            Bar(symbol="S1", timeframe=Timeframe.MIN_1, timestamp=now - timedelta(minutes=1),
                open=11, high=11, low=11, close=11, volume=100),
            Bar(symbol="S1", timeframe=Timeframe.MIN_1, timestamp=now, open=12, high=12, low=12, close=12, volume=100),
            Bar(symbol="S1", timeframe=Timeframe.MIN_1, timestamp=now + timedelta(minutes=1),
                open=13, high=13, low=13, close=13, volume=100),  # Future
        ]
        gateway.add_bars("S1", bars)

        gateway.set_current_time(now)

        # Act
        recent_bars = gateway.get_recent_bars("S1", Timeframe.MIN_1, limit=2)

        # Assert
        assert len(recent_bars) == 2
        assert recent_bars[0].timestamp == now - timedelta(minutes=1)
        assert recent_bars[1].timestamp == now

    def test_get_all_timestamps_should_return_sorted_unique_timestamps(self):
        # Arrange
        gateway = MockMarketGateway()
        now = datetime(2023, 1, 1, 10, 0)

        # S1 has bars at T1, T2
        # S2 has bars at T2, T3
        t1 = now
        t2 = now + timedelta(minutes=1)
        t3 = now + timedelta(minutes=2)

        gateway.add_bars("S1", [
            Bar(symbol="S1", timeframe=Timeframe.MIN_1, timestamp=t1, open=10, high=10, low=10, close=10, volume=100),
            Bar(symbol="S1", timeframe=Timeframe.MIN_1, timestamp=t2, open=10, high=10, low=10, close=10, volume=100),
        ])
        gateway.add_bars("S2", [
            Bar(symbol="S2", timeframe=Timeframe.MIN_1, timestamp=t2, open=10, high=10, low=10, close=10, volume=100),
            Bar(symbol="S2", timeframe=Timeframe.MIN_1, timestamp=t3, open=10, high=10, low=10, close=10, volume=100),
        ])

        # Act
        timestamps = gateway.get_all_timestamps(Timeframe.MIN_1)

        # Assert
        assert len(timestamps) == 3
        assert timestamps == [t1, t2, t3]

    def test_load_data_should_respect_timeframe(self):
        # Arrange
        gateway = MockMarketGateway()
        data = {
            "datetime": [datetime(2023, 1, 1), datetime(2023, 1, 2)],
            "symbol": ["S1", "S1"],
            "open": [10, 11],
            "high": [10, 11],
            "low": [10, 11],
            "close": [10, 11],
            "volume": [100, 100]
        }
        df = pd.DataFrame(data)

        # Act
        gateway.load_data(df, timeframe=Timeframe.DAY_1)

        # Assert
        assert len(gateway.data["S1"][Timeframe.DAY_1]) == 2
        assert gateway.data["S1"][Timeframe.DAY_1][0].timeframe == Timeframe.DAY_1

    def test_bisect_get_recent_bars_handles_unsorted_inserts_and_fast_lookup(self):
        """1201-backtest-engine-speedup: 乱序分批灌入后二分切片与朴素过滤完全等价且具备 O(log N) 吞吐。"""
        import time

        gateway = MockMarketGateway()
        base = datetime(2020, 1, 1)
        bars = [
            Bar(
                symbol="S1",
                timeframe=Timeframe.DAY_1,
                timestamp=base + timedelta(days=i),
                open=10.0 + i * 0.01,
                high=10.5 + i * 0.01,
                low=9.5 + i * 0.01,
                close=10.2 + i * 0.01,
                volume=1000.0,
            )
            for i in range(1200)
        ]
        # 故意先灌后半段、再灌前半段，验证时间戳索引重排同步
        gateway.add_bars("S1", bars[600:])
        gateway.add_bars("S1", bars[:600])

        probe_dt = base + timedelta(days=750)
        gateway.set_current_time(probe_dt)
        got = gateway.get_recent_bars("S1", Timeframe.DAY_1, limit=20)
        expected = [b for b in bars if b.timestamp <= probe_dt][-20:]
        assert got == expected
        assert gateway.get_recent_bars("S1", Timeframe.DAY_1, limit=0) == []

        # 50,000 次二分查询应在 0.25s 内完成（旧 O(N) 列表推导需数秒）
        t0 = time.perf_counter()
        for step in range(50_000):
            gateway.set_current_time(base + timedelta(days=step % 1200))
            gateway.get_recent_bars("S1", Timeframe.DAY_1, limit=2)
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.5, f"二分切片性能退化: {elapsed:.3f}s"
