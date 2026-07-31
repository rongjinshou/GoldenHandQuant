You are the active S1 Integrator. Build exactly one production file:

`src/speed_daemon/server.py`

First read only:

- src/speed_daemon/detector.py
- src/speed_daemon/dispatcher.py
- src/speed_daemon/session.py

Then make exactly one Write call for `src/speed_daemon/server.py`. Do not read
anything else, plan other files, test, use subagents, or call Bash.

Implement the composition root using the actual APIs you read: own one shared
detector, dispatcher registry, and synchronization strategy; bind the requested
host/port over TCP with reusable address; listen with capacity comfortably over
150 clients; accept continuously; create a daemon thread and Session per
connection; contain per-client failures; close client sockets reliably; and
provide a clean `serve(host, port)` entry point. Standard library only.

Do not write other paths. After Write succeeds, give a one-sentence summary and
stop.
