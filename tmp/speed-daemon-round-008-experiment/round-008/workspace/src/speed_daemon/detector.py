"""Speed Daemon ticket detection (R-006, R-008, R-009).

Detects speed-limit violations for a fleet of vehicles measured at discrete
road sensors.  Observations may arrive in any order (including delayed or
out-of-order), and every new observation is compared against every earlier
observation for the same ``(road, plate)`` pair -- not merely the adjacent one.

The detector guarantees at most one ticket per covered UTC calendar day for a
given plate: once a ticket's inclusive day range (``timestamp // 86400``) is
occupied, any candidate overlapping an already-occupied day is suppressed.
Only the standard library is used; speed encoding relies on integer/rational
arithmetic to avoid binary-float boundary errors.
"""

from dataclasses import dataclass
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class Observation:
    """A single sensor reading: a car was seen at ``mile`` at ``timestamp``."""

    mile: int
    timestamp: int


@dataclass(frozen=True)
class Ticket:
    """A speed violation spanning two observations on the same road."""

    plate: str
    road: int
    mile1: int
    timestamp1: int
    mile2: int
    timestamp2: int
    speed: int


# Hundredths-of-a-mph factor: 1 mph == 100 hundredths.
_HUNDREDTHS = 100
_SECONDS_PER_HOUR = 3600
_SECONDS_PER_DAY = 86400


def _rounded_hundredths(numerator: int, denominator: int) -> int:
    """Return round(numerator / denominator) to the nearest integer, half up.

    Uses pure integer arithmetic: ``(2*n + d) // (2*d)`` rounds half upward
    and is exact for every rational value, avoiding floating point drift.
    Both arguments are assumed positive.
    """
    return (2 * numerator + denominator) // (2 * denominator)


class SpeedDetector:
    """Maintains per-(road, plate) observations and per-plate occupied days."""

    def __init__(self) -> None:
        # keyed by (road, plate) -> list of Observation (insertion order).
        self.observations: Dict[Tuple[int, str], List[Observation]] = {}
        # keyed by plate -> set of occupied UTC calendar days.
        self.ticketed_days: Dict[str, set] = {}

    def record(
        self, plate: str, road: int, mile: int, limit: int, timestamp: int
    ) -> List[Ticket]:
        """Record an observation and return any newly emitted tickets.

        The new observation is compared against every earlier observation for
        the same ``(road, plate)``.  Candidates that exceed the limit and do
        not overlap an already-occupied day produce a ticket; emitted tickets
        immediately occupy their day range so that overlapping candidates later
        in the same call are suppressed (one ticket per covered day).
        """
        new_obs = Observation(mile=mile, timestamp=timestamp)
        key = (road, plate)

        prior = self.observations.get(key, [])
        # Pair the new observation with every earlier one.
        candidates: List[Tuple[Observation, Observation]] = [
            (earlier, new_obs) for earlier in prior
        ]
        self.observations[key] = prior + [new_obs]

        if not candidates:
            return []

        # Order each pair's endpoints by timestamp and sort the call's
        # candidates deterministically (earliest later-endpoint first).
        ordered: List[Tuple[int, int, int, int]] = []
        for o1, o2 in candidates:
            if o1.timestamp == o2.timestamp:
                continue  # ignore equal timestamps.
            if o1.timestamp < o2.timestamp:
                mile1, t1, mile2, t2 = o1.mile, o1.timestamp, o2.mile, o2.timestamp
            else:
                mile1, t1, mile2, t2 = o2.mile, o2.timestamp, o1.mile, o1.timestamp
            ordered.append((t1, t2, mile1, mile2))
        ordered.sort(key=lambda item: (item[0], item[1]))

        occupied = self.ticketed_days.get(plate, set())
        tickets: List[Ticket] = []
        limit_hundredths = limit * _HUNDREDTHS

        for t1, t2, mile1, mile2 in ordered:
            distance = abs(mile2 - mile1)
            elapsed = t2 - t1
            if distance < 0 or elapsed <= 0:
                # Invalid wire geometry: cannot compute a valid average speed.
                continue

            # Average speed in hundredths of mph, rounded to nearest integer.
            numerator = distance * _SECONDS_PER_HOUR * _HUNDREDTHS
            speed_hundredths = _rounded_hundredths(numerator, elapsed)

            # Only emit when speed actually exceeds the road limit.
            if speed_hundredths <= limit_hundredths:
                continue

            day1 = t1 // _SECONDS_PER_DAY
            day2 = t2 // _SECONDS_PER_DAY
            if any(d in occupied for d in range(day1, day2 + 1)):
                # Overlaps an already-covered day -> suppress.
                continue

            ticket = Ticket(
                plate=plate,
                road=road,
                mile1=mile1,
                timestamp1=t1,
                mile2=mile2,
                timestamp2=t2,
                speed=speed_hundredths,
            )
            tickets.append(ticket)
            for d in range(day1, day2 + 1):
                occupied.add(d)

        if occupied:
            self.ticketed_days[plate] = occupied
        return tickets
