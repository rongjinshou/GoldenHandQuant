You are the active Integrator for slice S1. Implement exactly one production file:
`src/speed_daemon/detector.py`.

Use your Write tool once to create the complete file. Do not read files, run Bash,
invoke a subagent, or touch any other path. Stop immediately after the write.

Implement Speed Daemon ticket detection for R-006, R-008, R-009:

- Immutable typed dataclasses `Observation(mile: int, timestamp: int)` and
  `Ticket(plate: str, road: int, mile1: int, timestamp1: int, mile2: int,
  timestamp2: int, speed: int)`.
- `class SpeedDetector` maintaining observations by `(road, plate)` and ticketed
  calendar days by plate.
- `record(plate, road, mile, limit, timestamp) -> list[Ticket]`.

Every new observation must be compared with every earlier observation for the same
road and plate (not just adjacent ones), including delayed/out-of-order arrivals.
Order ticket endpoints by timestamp. Ignore equal timestamps. Average speed is
`abs(mile2-mile1) * 3600 / abs(timestamp2-timestamp1)` mph. A ticket is emitted only
when speed exceeds the road limit. Encode hundredths of mph as the nearest integer;
avoid binary-float boundary errors (integer/rational arithmetic is preferred).
Once a ticket is emitted, its inclusive UTC day range (`timestamp // 86400`) becomes
occupied for that plate. Suppress any candidate overlapping any already occupied
day. If several pairs qualify during one call, process deterministically and ensure
the one-ticket-per-covered-day invariant. Validate ranges enough to prevent invalid
Ticket wire values. Standard library only.
