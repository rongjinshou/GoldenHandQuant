You are the active S1 Integrator. Build exactly one production file:

`src/speed_daemon/session.py`

First read only these existing dependency files, in this order:

- src/speed_daemon/codec.py
- src/speed_daemon/detector.py
- src/speed_daemon/dispatcher.py

Then make exactly one Write call for `src/speed_daemon/session.py`. Do not read
anything else, plan other files, test, use subagents, or call Bash.

Implement the per-connection lifecycle using the actual APIs you just read:
incremental socket receive and concatenated message processing; UNIDENTIFIED,
CAMERA, DISPATCHER, CLOSED roles; identification at most once; only cameras may
send Plate; WantHeartbeat at most once in any role; Error message followed by
immediate close on illegal type/state; synchronized socket writes; heartbeat
daemon lifecycle with interval in deciseconds and clean shutdown; camera
observations passed to detector and resulting tickets routed; dispatcher
registration/unregistration using a stable token; cleanup on EOF/errors.

Standard library only. Do not write other paths. After Write succeeds, give a
one-sentence summary and stop.
