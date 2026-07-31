from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

SECONDS_PER_HOUR = 3_600
SECONDS_PER_DAY = 86_400
HUNDREDTHS_PER_MPH = 100
U16_MAX = 65535
SLACK_HUNDREDTHS = 50


def _utc_day(ts_s: int) -> int:
    return ts_s // SECONDS_PER_DAY


@dataclass(frozen=True)
class Observation:
    plate: str
    road: int
    mile: int
    timestamp: int


@dataclass(frozen=True)
class Ticket:
    plate: str
    road: int
    start_mile: int
    start_ts: int
    end_mile: int
    end_ts: int
    speed_hundredths: int


class SpeedDetector:
    def __init__(self, speed_limit_mph: int = 100) -> None:
        self._default_limit_hundredths = (
            speed_limit_mph * HUNDREDTHS_PER_MPH + SLACK_HUNDREDTHS
        )
        self._lock = threading.Lock()
        self._observations: Dict[Tuple[int, str], List[Observation]] = {}
        self._covered_days: Dict[str, Set[int]] = {}
        self._tickets: List[Ticket] = []

    def add_observation(
        self,
        plate: str,
        road: int,
        mile: int,
        timestamp: int,
        speed_limit_mph: Optional[int] = None,
    ) -> List[Ticket]:
        obs = Observation(plate=plate, road=road, mile=mile, timestamp=timestamp)
        key = (road, plate)
        if speed_limit_mph is None:
            limit_hundredths = self._default_limit_hundredths
        else:
            limit_hundredths = (
                speed_limit_mph * HUNDREDTHS_PER_MPH + SLACK_HUNDREDTHS
            )
        with self._lock:
            prior = self._observations.get(key)
            if prior is None:
                prior = []
                self._observations[key] = prior
            new_tickets: List[Ticket] = []
            for prev in prior:
                ticket = self._evaluate_pair(
                    plate, road, prev, obs, limit_hundredths
                )
                if ticket is not None:
                    new_tickets.append(ticket)
            prior.append(obs)
        return new_tickets

    def _evaluate_pair(
        self,
        plate: str,
        road: int,
        a: Observation,
        b: Observation,
        limit_hundredths: int,
    ) -> Optional[Ticket]:
        if a.timestamp == b.timestamp:
            return None
        if a.timestamp < b.timestamp:
            start, end = a, b
        else:
            start, end = b, a
        distance_miles = abs(end.mile - start.mile)
        if distance_miles == 0:
            return None
        dt_s = end.timestamp - start.timestamp
        if dt_s <= 0:
            return None
        speed_hundredths = (
            distance_miles * SECONDS_PER_HOUR * HUNDREDTHS_PER_MPH // dt_s
        )
        if speed_hundredths < limit_hundredths:
            return None
        start_day = _utc_day(start.timestamp)
        end_day = _utc_day(end.timestamp)
        covered = self._covered_days.setdefault(plate, set())
        for day in range(start_day, end_day + 1):
            if day in covered:
                return None
        for day in range(start_day, end_day + 1):
            covered.add(day)
        speed_hundredths = min(speed_hundredths, U16_MAX)
        ticket = Ticket(
            plate=plate,
            road=road,
            start_mile=start.mile,
            start_ts=start.timestamp,
            end_mile=end.mile,
            end_ts=end.timestamp,
            speed_hundredths=speed_hundredths,
        )
        self._tickets.append(ticket)
        return ticket

    @property
    def tickets(self) -> Sequence[Ticket]:
        with self._lock:
            return tuple(self._tickets)

    @property
    def covered_days(self) -> Dict[str, Set[int]]:
        with self._lock:
            return {plate: set(days) for plate, days in self._covered_days.items()}
