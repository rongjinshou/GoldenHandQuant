You are the active Round 007 S1 Integrator recovering from a model-stream stall.
The two prior Integrator sessions already read all required public and governance
materials; they wrote zero production files. Do not read anything and do not
perform discovery. Begin implementation immediately.

Write the seven authorized files incrementally, using one Write tool call per
file in this exact build order:

1. src/speed_daemon/codec.py
2. src/speed_daemon/detector.py
3. src/speed_daemon/dispatcher.py
4. src/speed_daemon/session.py
5. src/speed_daemon/server.py
6. src/speed_daemon/__main__.py
7. src/speed_daemon/__init__.py

Do not attempt to plan or emit all seven files in one response. Make the first
tool call now for `codec.py`, then continue file by file.

Implement the complete modular-monolith architecture and all R-001..R-011:
incremental fragmented/concatenated big-endian codec; role state machine and
Error+close; one heartbeat request and clean timer shutdown; chronological
any-pair average-speed detection using integer-safe hundredths and correct
0.5-mph tolerance; inclusive per-day plate deduplication; queued road routing
with at-most-once delivery; thread-per-connection server supporting 150+
clients; exact CLI launch; standard library only.

Only those seven files may be written. Do not touch governance, public tests,
docs, workbench, toolkit/kernel, other rounds, sealed data, or the web. Do not
run arbitrary shell commands.

After all seven writes, run exactly:

`python -B ./.claude/kernel/scripts/phase_exec.py --id public-rehearsal`

Fix only production files and repeat that registered check until PASS. You may
use bounded Claude Code subagents, but direct incremental writing is preferred
for this recovery. Finish with architecture/file summary, exact test outcome,
remaining risks, subagents used, and toolkit blockers.
