"""影子盘过程审计: 采样台账 + 过闸判据。

设计: docs/feat/0711-shadow-control/2026-07-11-shadow-control-design.md SC-1/SC-2;
2026-07-14 用户指令改日频("跑半个月, 防御信号日频才抓得全"): 07-14 起每个交易日
都是采样日, 此前(07-07/07-13)按周二史料口径保留。
分层: 数据访问全部经构造注入的 callables, 顶层不 import infrastructure。
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

GATE_START = date(2026, 7, 7)          # 阶段 1 计划首采日(0626 phase1 report)
DAILY_ERA_START = date(2026, 7, 14)    # 日频采样时代起点(用户指令)
OBSERVATION_EPOCH_START = date(2026, 7, 27)  # 07-24 可靠性修复后的正式观察期
REQUIRED_VALID_SAMPLES = 10            # G1: "跑半个月"≈10 个交易日
REQUIRED_DECISION_TUESDAYS = 2         # G1: 其中至少 2 个调仓周二(独立决策样本)
MAX_MISSED = 2                         # G5: 日频容错, >2 = 采样过程失控


class TuesdayStatus(StrEnum):
    VALID = "VALID"          # 已采样且比对一致
    UNCHECKED = "UNCHECKED"  # 已采样, 比对未跑(离线可补)
    DIVERGED = "DIVERGED"    # 已采样, 比对不一致(立案)
    MISSED = "MISSED"        # 交易日未采样(live 快照不可重建, 如实保留)
    EXEMPT = "EXEMPT"        # 节假日采样日(白名单)
    UNKNOWN = "UNKNOWN"      # bars 未刷至该日, 无法判交易日(三值诚实)
    PENDING = "PENDING"      # 今日采样窗口进行中


@dataclass(slots=True, kw_only=True)
class TuesdayRecord:
    day: date
    status: TuesdayStatus
    detail: str = ""


@dataclass(slots=True, kw_only=True)
class GateCriterion:
    key: str
    description: str
    passed: bool
    actual: str


@dataclass(slots=True, kw_only=True)
class ManualGateItem:
    key: str
    description: str
    passed: bool
    evidence: str


MANUAL_GATE_ITEMS: tuple[ManualGateItem, ...] = (
    ManualGateItem(
        key="G6",
        description="M4 成交回报回填+断线重连 QMT 实环境联测完成",
        passed=False,
        evidence="债务台账 M3 遗留项仍开放",
    ),
    ManualGateItem(
        key="G7",
        description="DD-6 ST 诚实债全口径重验后 F01 gate 仍 PASS",
        passed=True,
        evidence="债务台账 DD-6 于 2026-07-12 全口径核销",
    ),
)


@dataclass(slots=True, kw_only=True)
class ShadowReport:
    ledger: list[TuesdayRecord]
    observation_start: date
    valid_count: int
    missed_count: int
    diverged_count: int
    unknown_count: int
    evidence_valid_count: int
    evidence_missed_count: int
    evidence_diverged_count: int
    evidence_unknown_count: int
    next_due: date
    process_ok: bool
    gate: list[GateCriterion]
    gate_passed: bool
    manual_items: tuple[ManualGateItem, ...] = MANUAL_GATE_ITEMS


def _sampling_days(start: date, end: date) -> list[date]:
    """采样日全集: 日频时代前=周二(史料口径), 日频时代起=每个工作日。"""
    out: list[date] = []
    d = start + timedelta(days=(1 - start.weekday()) % 7)  # 首个周二
    while d <= end and d < DAILY_ERA_START:
        out.append(d)
        d += timedelta(days=7)
    d = max(DAILY_ERA_START, start)
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _is_sampling_day(d: date) -> bool:
    if d >= DAILY_ERA_START:
        return d.weekday() < 5
    return d.weekday() == 1


def _next_sampling_day_after(d: date) -> date:
    nxt = d + timedelta(days=1)
    while not _is_sampling_day(nxt):
        nxt += timedelta(days=1)
    return nxt


class ShadowAuditService:
    """把注入的原始事实折成台账与过闸报告(纯逻辑, 可完全离线测试)。"""

    def __init__(
        self,
        *,
        snapshot_health_by_day: Callable[[], dict[date, str]],
        is_trading_day: Callable[[date], bool | None],
        load_check: Callable[[date], bool | None],
        paper_run_count: Callable[[date], int],
    ) -> None:
        self._snapshot_health_by_day = snapshot_health_by_day
        self._is_trading_day = is_trading_day
        self._load_check = load_check
        self._paper_run_count = paper_run_count

    def report(self, *, today: date) -> ShadowReport:
        health = self._snapshot_health_by_day()
        ledger = [self._classify(d, today, health) for d in _sampling_days(GATE_START, today)]

        def count(status: TuesdayStatus) -> int:
            return sum(1 for r in ledger if r.status is status)

        valid = count(TuesdayStatus.VALID)
        missed = count(TuesdayStatus.MISSED)
        diverged = count(TuesdayStatus.DIVERGED)
        unknown = count(TuesdayStatus.UNKNOWN)

        evidence = [r for r in ledger if r.day >= OBSERVATION_EPOCH_START]

        def evidence_count(status: TuesdayStatus) -> int:
            return sum(1 for r in evidence if r.status is status)

        evidence_valid = evidence_count(TuesdayStatus.VALID)
        evidence_missed = evidence_count(TuesdayStatus.MISSED)
        evidence_diverged = evidence_count(TuesdayStatus.DIVERGED)
        evidence_unknown = evidence_count(TuesdayStatus.UNKNOWN)

        past_due = [r for r in evidence if r.status is not TuesdayStatus.PENDING]
        latest_missed = bool(past_due) and past_due[-1].status is TuesdayStatus.MISSED
        # 07-14～07-24 的事故保留在完整台账，但不永久锁死修复后的正式观察期。
        process_ok = not (
            latest_missed
            or evidence_missed > MAX_MISSED
            or evidence_diverged > 0
            or evidence_unknown > 0
        )

        if today < OBSERVATION_EPOCH_START:
            next_due = OBSERVATION_EPOCH_START
        elif _is_sampling_day(today) and today not in health:
            next_due = today
        else:
            next_due = _next_sampling_day_after(today)

        sampled_health = [
            health[r.day]
            for r in evidence
            if r.day in health
        ]
        paper = self._paper_run_count(OBSERVATION_EPOCH_START)
        # 日频样本量大但相关性高(相邻日截面近似), 独立决策样本仍以调仓周二计数
        tuesdays_valid = sum(
            1
            for r in evidence
            if r.status is TuesdayStatus.VALID and r.day.weekday() == 1
        )
        gate = [
            GateCriterion(
                key="G1",
                description=(
                    f"有效样本 ≥ {REQUIRED_VALID_SAMPLES} 交易日"
                    f"(含 ≥{REQUIRED_DECISION_TUESDAYS} 调仓周二)"
                ),
                passed=(
                    evidence_valid >= REQUIRED_VALID_SAMPLES
                    and tuesdays_valid >= REQUIRED_DECISION_TUESDAYS
                ),
                actual=(
                    f"{evidence_valid}/{REQUIRED_VALID_SAMPLES} "
                    f"(周二 {tuesdays_valid}/{REQUIRED_DECISION_TUESDAYS})"
                ),
            ),
            GateCriterion(
                key="G2",
                description="无未解释分歧(DIVERGED=0)",
                passed=evidence_diverged == 0,
                actual=str(evidence_diverged),
            ),
            GateCriterion(
                key="G3",
                description="采样期 data_health 全 ok",
                passed=all(h == "ok" for h in sampled_health),
                actual=",".join(sorted(set(sampled_health))) or "无采样",
            ),
            GateCriterion(
                key="G4",
                description="纸面净值随采样入库无断档(入库数 ≥ 有效样本数)",
                passed=paper >= evidence_valid,
                actual=f"{paper}/{evidence_valid}",
            ),
            GateCriterion(
                key="G5",
                description=f"MISSED 累计 ≤ {MAX_MISSED}",
                passed=evidence_missed <= MAX_MISSED,
                actual=str(evidence_missed),
            ),
        ]
        return ShadowReport(
            ledger=ledger,
            observation_start=OBSERVATION_EPOCH_START,
            valid_count=valid,
            missed_count=missed,
            diverged_count=diverged,
            unknown_count=unknown,
            evidence_valid_count=evidence_valid,
            evidence_missed_count=evidence_missed,
            evidence_diverged_count=evidence_diverged,
            evidence_unknown_count=evidence_unknown,
            next_due=next_due,
            process_ok=process_ok,
            gate=gate,
            gate_passed=all(c.passed for c in gate),
        )

    def _classify(self, day: date, today: date, health: dict[date, str]) -> TuesdayRecord:
        if day in health:
            match self._load_check(day):
                case None:
                    return TuesdayRecord(
                        day=day,
                        status=TuesdayStatus.UNCHECKED,
                        detail=(
                            "快照已落库, 比对未跑"
                            f"(可补: scripts/shadow_consistency_check.py --date {day})"
                        ),
                    )
                case True:
                    detail = "" if health[day] == "ok" else f"data_health={health[day]}"
                    return TuesdayRecord(day=day, status=TuesdayStatus.VALID, detail=detail)
                case _:
                    return TuesdayRecord(
                        day=day, status=TuesdayStatus.DIVERGED, detail="比对不一致, 立案"
                    )
        if day == today:
            return TuesdayRecord(
                day=day, status=TuesdayStatus.PENDING, detail="今日采样窗口进行中"
            )
        match self._is_trading_day(day):
            case None:
                return TuesdayRecord(
                    day=day, status=TuesdayStatus.UNKNOWN, detail="bars 未刷至该日, 先 data refresh"
                )
            case True:
                return TuesdayRecord(
                    day=day, status=TuesdayStatus.MISSED, detail="live 快照不可重建, 如实保留"
                )
            case _:
                return TuesdayRecord(day=day, status=TuesdayStatus.EXEMPT, detail="非交易日")
