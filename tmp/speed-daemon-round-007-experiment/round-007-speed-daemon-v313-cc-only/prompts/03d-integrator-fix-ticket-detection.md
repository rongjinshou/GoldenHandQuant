You are the active S1 Integrator fixing the remaining ticket-only failures.

Current registered result: heartbeat and illegal-state Error tests PASS; all
three ticket tests fail because the dispatcher connection closes before any
0x21 ticket arrives.

Read only:

- src/speed_daemon/detector.py
- src/speed_daemon/session.py
- src/speed_daemon/dispatcher.py
- src/speed_daemon/codec.py
- run_public_tests.py

Trace the actual ticket pipeline and Edit only the production files whose
confirmed bugs prevent tickets. Monitoring has identified facts you must verify:
Protohackers timestamps are unsigned **seconds**, not milliseconds; camera speed
limit is per road and arrives in IAmCamera, but the current detector constructor
uses one default global limit and Session does not pass the camera limit into
`add_observation`. Correct speed hundredths/day math, detector API, and its
Session call consistently. Preserve any-pair chronological pairing and
inclusive per-day dedup. Also ensure ticket objects remain compatible with the
dispatcher writer and fixed codec.

Do not modify public tests, governance, docs, or other files. Do not run Bash or
tests, and do not use subagents in this session. After the necessary Edit calls,
summarize each confirmed root cause and changed API, then stop.
