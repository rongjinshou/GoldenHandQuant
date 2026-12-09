"""交易所日历多源同步、2027 法定休市续接、完整性闸与防回退契约测试。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.domain.trade.services.trading_calendar import TradingCalendar
from src.infrastructure.persistence.market_data_store import MarketDataStore
from src.infrastructure.persistence.trade_calendar_sync import (
    build_statutory_year_rows,
    expand_open_dates_to_calendar,
    resolve_trade_calendar_rows,
    sync_trade_calendar_to_store,
    validate_calendar_rows,
)


def _synthetic_year(year: int) -> list[tuple[date, bool]]:
    """生成满足年度开市天数区间 [230, 255] 的标准工作日日历（模拟每年 15 个工作日休市）。"""
    rows: list[tuple[date, bool]] = []
    cur = date(year, 1, 1)
    end = date(year, 12, 31)
    holiday_weekdays = 0
    while cur <= end:
        is_weekday = cur.weekday() < 5
        if is_weekday and holiday_weekdays < 15 and cur.month in {1, 2, 10}:
            is_open = False
            holiday_weekdays += 1
        else:
            is_open = is_weekday
        rows.append((cur, is_open))
        cur += timedelta(days=1)
    return rows


class TestStatutory2027Schedule:
    def test_2027_holiday_and_makeup_weekend_invariants(self) -> None:
        rows = build_statutory_year_rows(2027)
        assert len(rows) == 365
        validate_calendar_rows(rows, start=date(2027, 1, 1))

        by_day = {d: is_open for d, is_open, _ in rows}
        open_count = sum(1 for v in by_day.values() if v)
        assert open_count == 243

        # 七大法定节假日核心休市日
        for closed_day in (
            date(2027, 1, 1),
            date(2027, 2, 5),
            date(2027, 2, 12),
            date(2027, 4, 5),
            date(2027, 5, 3),
            date(2027, 5, 5),
            date(2027, 6, 9),
            date(2027, 9, 15),
            date(2027, 10, 1),
            date(2027, 10, 7),
        ):
            assert by_day[closed_day] is False, f"{closed_day} 应休市"

        # 节后复市首日
        for reopen_day in (
            date(2027, 1, 4),
            date(2027, 2, 15),
            date(2027, 4, 6),
            date(2027, 5, 6),
            date(2027, 6, 10),
            date(2027, 9, 16),
            date(2027, 10, 8),
        ):
            assert by_day[reopen_day] is True, f"{reopen_day} 应开市"

        # 国务院周末调休上班日（周六/周日），A 股必须保持休市
        for makeup_weekend in (
            date(2027, 1, 31),
            date(2027, 2, 14),
            date(2027, 5, 8),
            date(2027, 9, 26),
            date(2027, 10, 9),
        ):
            assert makeup_weekend.weekday() >= 5
            assert by_day[makeup_weekend] is False

    def test_unregistered_future_year_refuses_guessing(self) -> None:
        with pytest.raises(KeyError, match="禁止猜测"):
            build_statutory_year_rows(2099)


class TestExpandAndValidate:
    def test_expand_open_dates_extends_to_year_end_weekend(self) -> None:
        # 2023-12-29 是周五最后开市日，12-30/12-31 为周末，必须展开至 12-31
        rows = expand_open_dates_to_calendar(
            [date(2023, 12, 28), date(2023, 12, 29)],
            start=date(2023, 12, 28),
        )
        assert rows == [
            (date(2023, 12, 28), True),
            (date(2023, 12, 29), True),
            (date(2023, 12, 30), False),
            (date(2023, 12, 31), False),
        ]

    def test_validate_rejects_weekend_open_and_date_gaps(self) -> None:
        with pytest.raises(ValueError, match="周末不得标记为开市日"):
            validate_calendar_rows(
                [(date(2026, 12, 5), True, "bad")],  # Saturday
                start=date(2026, 12, 5),
            )
        with pytest.raises(ValueError, match="断档或重复"):
            validate_calendar_rows(
                [
                    (date(2026, 12, 1), True, "bad"),
                    (date(2026, 12, 3), True, "bad"),
                ],
                start=date(2026, 12, 1),
            )


class TestMultiSourceFallbackAndStoreSync:
    def test_falls_back_from_primary_to_secondary_and_appends_2027(self) -> None:
        online_2026 = _synthetic_year(2026)

        rows, source = resolve_trade_calendar_rows(
            start=date(2026, 1, 1),
            fetch_primary=lambda _s: (_ for _ in ()).throw(RuntimeError("无效的token")),
            fetch_secondary=lambda _s: online_2026,
            fetch_tertiary=lambda _s: pytest.fail("secondary 已成功，不应触发 tertiary"),
            supplement_statutory=True,
        )

        assert source == "akshare_sina+gov_cn_2027"
        assert rows[0][0] == date(2026, 1, 1)
        assert rows[-1][0] == date(2027, 12, 31)
        assert len(rows) == 365 + 365
        assert rows[0][2] == "akshare_sina"
        assert rows[-1][2] == "gov_cn_2027"

    def test_online_2027_supersedes_statutory_supplement(self) -> None:
        online_2026_2027 = _synthetic_year(2026) + _synthetic_year(2027)

        rows, source = resolve_trade_calendar_rows(
            start=date(2026, 1, 1),
            fetch_primary=lambda _s: online_2026_2027,
            fetch_secondary=lambda _s: None,
            supplement_statutory=True,
        )

        assert source == "tushare_sse"
        assert all(src == "tushare_sse" for _, _, src in rows)
        assert rows[-1][0] == date(2027, 12, 31)

    def test_tertiary_rescues_when_primary_and_secondary_fail(self) -> None:
        online_2026 = _synthetic_year(2026)

        rows, source = resolve_trade_calendar_rows(
            start=date(2026, 1, 1),
            fetch_primary=lambda _s: None,
            fetch_secondary=lambda _s: None,
            fetch_tertiary=lambda _s: online_2026,
            supplement_statutory=False,
        )

        assert source == "szse_official"
        assert rows[-1][0] == date(2026, 12, 31)

    def test_all_sources_failing_raises_explicit_error(self) -> None:
        with pytest.raises(RuntimeError, match="全部来源不可用"):
            resolve_trade_calendar_rows(
                start=date(2026, 1, 1),
                fetch_primary=lambda _s: None,
                fetch_secondary=lambda _s: [],
                fetch_tertiary=lambda _s: (_ for _ in ()).throw(ConnectionError("offline")),
            )

    def test_store_sync_persists_per_row_source_and_guards_shrink(self) -> None:
        with MarketDataStore(":memory:") as store:
            summary = sync_trade_calendar_to_store(
                store,
                start=date(2026, 1, 1),
                fetch_primary=lambda _s: None,
                fetch_secondary=lambda _s: _synthetic_year(2026),
                supplement_statutory=True,
            )
            assert summary["known_until"] == date(2027, 12, 31)
            assert summary["written"] == 730

            distinct_sources = {
                r[0]
                for r in store._conn.execute(
                    "SELECT DISTINCT source FROM trade_calendar"
                ).fetchall()
            }
            assert distinct_sources == {"akshare_sina", "gov_cn_2027"}

            # 尝试用仅到 2026-12-31 的数据覆盖，默认应被防回退守卫拦截
            with pytest.raises(RuntimeError, match="拒绝回退交易日历边界"):
                sync_trade_calendar_to_store(
                    store,
                    start=date(2026, 1, 1),
                    fetch_primary=lambda _s: _synthetic_year(2026),
                    fetch_secondary=lambda _s: None,
                    supplement_statutory=False,
                )


def test_trading_calendar_extends_with_newer_bar_dates() -> None:
    cal = TradingCalendar(
        trading_days=frozenset({date(2026, 12, 30), date(2026, 12, 31)}),
        known_until=date(2026, 12, 31),
    )
    extended = cal.extend_with_bar_dates([date(2026, 12, 31), date(2027, 1, 4)])
    assert extended.known_until == date(2027, 1, 4)
    assert extended.is_trading_day(date(2027, 1, 1)) is False
    assert extended.is_trading_day(date(2027, 1, 4)) is True
    assert extended.is_trading_day(date(2027, 1, 5)) is None
