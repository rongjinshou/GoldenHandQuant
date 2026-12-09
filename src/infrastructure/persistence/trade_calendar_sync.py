"""交易所日历多源兜底同步与法定节假日续接编排（无外部收割 SDK 依赖）。

源优先级：
1. Tushare `trade_cal(exchange="SSE")`（有可用 `TUSHARE_TOKEN` 时优先）；
2. 新浪财经沪市全史交易日历（经 2015–2026 共 4,383 天 / 2,916 个开市日交叉验证与上交所 100% 吻合）；
3. 深交所官方月度日历 JSON 接口（零 Token、零 JS 运行时直连兜底）。

年末空窗续接：每年 11–12 月国务院发布次年法定节假日安排（如国办发明电〔2026〕10号）至两所/财经源
在 12 月下旬滚动上线次年接口之间存在数周窗口。当在线源仅覆盖至当年 12-31 时，对已由中国政府网正式发布的
次年法定休市区间按 A 股确定性休市律（周末恒休市 + 法定放假区间休市）续接并显式标记 `gov_cn_<YEAR>`；
一旦在线交易所源返回次年数据，在线源行自动覆写该续接段；超出已核实年份一概不猜测，维持三值 `UNKNOWN`。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.infrastructure.persistence.market_data_store import MarketDataStore

CalendarRow = tuple[date, bool, str]
CalendarFetcher = Callable[[date], list[tuple[date, bool]] | None]

# 仅收录已由中国政府网正式公开发布的年度法定放假区间（闭区间 [start, end]）。
# 2027 依据：《国务院办公厅关于2027年部分节假日安排的通知》（国办发明电〔2026〕10号）。
STATUTORY_HOLIDAYS_BY_YEAR: dict[int, tuple[str, tuple[tuple[date, date], ...]]] = {
    2027: (
        "gov_cn_2027",
        (
            (date(2027, 1, 1), date(2027, 1, 3)),    # 元旦
            (date(2027, 2, 5), date(2027, 2, 13)),   # 春节
            (date(2027, 4, 3), date(2027, 4, 5)),    # 清明节
            (date(2027, 5, 1), date(2027, 5, 5)),    # 劳动节
            (date(2027, 6, 9), date(2027, 6, 9)),    # 端午节
            (date(2027, 9, 15), date(2027, 9, 15)),  # 中秋节
            (date(2027, 10, 1), date(2027, 10, 7)),  # 国庆节
        ),
    ),
}

_MIN_OPEN_DAYS_PER_FULL_YEAR = 230
_MAX_OPEN_DAYS_PER_FULL_YEAR = 255


def expand_open_dates_to_calendar(
    open_dates: Iterable[date],
    *,
    start: date,
    end: date | None = None,
) -> list[tuple[date, bool]]:
    """将离散开市日集合展开为 `[start, end]` 的逐日连续 `(cal_date, is_open)` 列表。

    若未指定 `end`，默认延伸至 `max(open_dates)` 所在年份的 `12-31`（覆盖年末周末/休市日）。
    """
    open_set = set(open_dates)
    if not open_set:
        return []
    max_open = max(open_set)
    effective_end = end if end is not None else date(max_open.year, 12, 31)
    if effective_end < start:
        return []
    rows: list[tuple[date, bool]] = []
    cur = start
    one_day = timedelta(days=1)
    while cur <= effective_end:
        rows.append((cur, cur in open_set))
        cur += one_day
    return rows


def build_statutory_year_rows(year: int) -> list[CalendarRow]:
    """根据已核实的国务院法定节假日通知生成指定自然年的 A 股日历行。"""
    if year not in STATUTORY_HOLIDAYS_BY_YEAR:
        raise KeyError(f"未登记 {year} 年官方休市区间，禁止猜测未来节假日")
    source_tag, holiday_ranges = STATUTORY_HOLIDAYS_BY_YEAR[year]
    closed_holidays: set[date] = set()
    one_day = timedelta(days=1)
    for lo, hi in holiday_ranges:
        cur = lo
        while cur <= hi:
            closed_holidays.add(cur)
            cur += one_day

    rows: list[CalendarRow] = []
    cur = date(year, 1, 1)
    end = date(year, 12, 31)
    while cur <= end:
        is_open = cur.weekday() < 5 and cur not in closed_holidays
        rows.append((cur, is_open, source_tag))
        cur += one_day
    return rows


def validate_calendar_rows(rows: Sequence[CalendarRow], *, start: date) -> None:
    """日历完整性闸：非空、逐日连续无断档、周末零开市、完整自然年开市日数处于合理区间。"""
    if not rows:
        raise ValueError("交易日历为空")
    if rows[0][0] != start:
        raise ValueError(f"日历起点 {rows[0][0]} 与预期 {start} 不一致")

    one_day = timedelta(days=1)
    by_year_total: dict[int, int] = {}
    by_year_open: dict[int, int] = {}

    prev: date | None = None
    for cal_date, is_open, _src in rows:
        if prev is not None and cal_date != prev + one_day:
            raise ValueError(f"交易日历存在断档或重复: {prev} -> {cal_date}")
        if is_open and cal_date.weekday() >= 5:
            raise ValueError(f"A 股周末不得标记为开市日: {cal_date}")
        by_year_total[cal_date.year] = by_year_total.get(cal_date.year, 0) + 1
        if is_open:
            by_year_open[cal_date.year] = by_year_open.get(cal_date.year, 0) + 1
        prev = cal_date

    for year, total in sorted(by_year_total.items()):
        expected_days = (date(year + 1, 1, 1) - date(year, 1, 1)).days
        if total < expected_days:
            # 首尾非完整自然年豁免年度总开市天数检查
            continue
        open_n = by_year_open.get(year, 0)
        if not (_MIN_OPEN_DAYS_PER_FULL_YEAR <= open_n <= _MAX_OPEN_DAYS_PER_FULL_YEAR):
            raise ValueError(
                f"{year} 年开市日数异常: {open_n} (要求 "
                f"{_MIN_OPEN_DAYS_PER_FULL_YEAR}~{_MAX_OPEN_DAYS_PER_FULL_YEAR})"
            )


def resolve_trade_calendar_rows(
    *,
    start: date,
    fetch_primary: CalendarFetcher,
    fetch_secondary: CalendarFetcher,
    fetch_tertiary: CalendarFetcher | None = None,
    supplement_statutory: bool = True,
) -> tuple[list[CalendarRow], str]:
    """按优先级拉取在线交易所日历，按需续接已核实法定年份并执行完整性校验。"""
    candidates: list[tuple[str, CalendarFetcher]] = [
        ("tushare_sse", fetch_primary),
        ("akshare_sina", fetch_secondary),
    ]
    if fetch_tertiary is not None:
        candidates.append(("szse_official", fetch_tertiary))

    chosen_source = ""
    raw_online: list[tuple[date, bool]] | None = None
    errors: list[str] = []

    for source_name, fetcher in candidates:
        try:
            got = fetcher(start)
        except Exception as exc:
            errors.append(f"{source_name}: {exc}")
            continue
        if got:
            filtered = sorted(
                ((d, bool(flag)) for d, flag in got if d >= start),
                key=lambda x: x[0],
            )
            if filtered:
                try:
                    online_tagged = [(d, flag, source_name) for d, flag in filtered]
                    validate_calendar_rows(online_tagged, start=start)
                except ValueError as exc:
                    errors.append(f"{source_name} 校验失败: {exc}")
                    continue
                raw_online = filtered
                chosen_source = source_name
                break
        errors.append(f"{source_name}: empty")

    if not raw_online:
        detail = "; ".join(errors) if errors else "无可用源"
        raise RuntimeError(f"交易所日历同步全部来源不可用 ({detail})")

    rows: list[CalendarRow] = [(d, flag, chosen_source) for d, flag in raw_online]
    online_max = rows[-1][0]
    sources_used = [chosen_source]

    if supplement_statutory:
        for year in sorted(STATUTORY_HOLIDAYS_BY_YEAR):
            supp_rows = [r for r in build_statutory_year_rows(year) if r[0] > online_max]
            if supp_rows:
                rows.extend(supp_rows)
                online_max = rows[-1][0]
                supp_tag = STATUTORY_HOLIDAYS_BY_YEAR[year][0]
                if supp_tag not in sources_used:
                    sources_used.append(supp_tag)

    validate_calendar_rows(rows, start=start)
    return rows, "+".join(sources_used)


def sync_trade_calendar_to_store(
    store: MarketDataStore,
    *,
    start: date,
    fetch_primary: CalendarFetcher,
    fetch_secondary: CalendarFetcher,
    fetch_tertiary: CalendarFetcher | None = None,
    supplement_statutory: bool = True,
    allow_shrink: bool = False,
) -> dict[str, Any]:
    """拉取、校验并写入 MarketDataStore（默认拒绝缩短库内已知最大日期）。"""
    rows, source_summary = resolve_trade_calendar_rows(
        start=start,
        fetch_primary=fetch_primary,
        fetch_secondary=fetch_secondary,
        fetch_tertiary=fetch_tertiary,
        supplement_statutory=supplement_statutory,
    )
    new_max = rows[-1][0]
    existing = store.load_trade_calendar()
    if existing is not None and not allow_shrink:
        _existing_open, existing_max = existing
        if new_max < existing_max:
            raise RuntimeError(
                f"拒绝回退交易日历边界: 新数据截止 {new_max} < 库内现有 {existing_max} "
                "(如需强制覆盖请传 --allow-shrink)"
            )

    written = store.save_trade_calendar(rows, source=source_summary)
    open_days = sum(1 for _, is_open, _ in rows if is_open)
    return {
        "written": written,
        "open_days": open_days,
        "start_date": rows[0][0],
        "known_until": new_max,
        "source": source_summary,
    }
