You are the active S1 Integrator. Write exactly one production file now:

`src/speed_daemon/detector.py`

Do not read, plan other files, test, use subagents, or call Bash. Your first and
only tool call must be Write for that exact path.

Implement a cohesive, thread-compatible detection core for later server/session
integration:

- immutable observation and ticket data structures;
- observations grouped by road and plate;
- on every new observation, consider every prior observation for that plate on
  the same road, including delayed, out-of-order, and non-adjacent reports;
- order ticket endpoints chronologically;
- compute distance/time average speed with integer arithmetic;
- never ticket below the limit, always ticket at >= limit + 0.5 mph, and encode
  ticket speed as truncated hundredths mph within u16 scope;
- prevent more than one ticket per plate for every UTC day covered by a ticket,
  inclusive from start timestamp day through end timestamp day;
- mark covered days atomically with ticket creation and return new tickets.

Standard library only. Do not write any other path. After Write succeeds, give
a one-sentence summary and stop.
