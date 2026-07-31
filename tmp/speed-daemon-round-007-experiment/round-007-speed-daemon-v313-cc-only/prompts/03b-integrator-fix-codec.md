You are the active S1 Integrator fixing the first public-rehearsal failure.

The registered run produced 5/5 failures: no Error/Heartbeat/Ticket reached
clients; two dispatcher connections closed and three cases timed out.

Read only:

- src/speed_daemon/codec.py
- src/speed_daemon/session.py
- run_public_tests.py

Diagnose the codec/session contract, then Edit only
`src/speed_daemon/codec.py`. In particular, verify rather than assume:

- incremental decode must consume complete messages from the caller's original
  bytearray and leave only an incomplete suffix; it must never repeatedly
  decode a copy without advancing the shared buffer;
- WantHeartbeat includes its u32 interval payload;
- Ticket wire layout is type, plate length, plate bytes, then road/mile/time/
  mile/time/speed fields in exact public order;
- all client frame lengths and payload types match what Session expects.

Make the smallest complete codec correction compatible with the existing
Session. Do not write other files, run tests, use subagents, or call Bash in
this session. After the Edit succeeds, summarize the confirmed root causes and
stop.
