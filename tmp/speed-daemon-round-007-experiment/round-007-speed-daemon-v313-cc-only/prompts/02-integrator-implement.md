You are the active Integrator for Round 007, Slice S1.

Implement the complete Protohackers Problem 6 Speed Daemon solution. You are the
only production-code author. Create and edit only the seven production paths
authorized by the active Runtime Policy:

- src/speed_daemon/__init__.py
- src/speed_daemon/__main__.py
- src/speed_daemon/codec.py
- src/speed_daemon/session.py
- src/speed_daemon/detector.py
- src/speed_daemon/dispatcher.py
- src/speed_daemon/server.py

First read the authorized public specification, requirements, public test
runner, contract, problem model, active Context Pack, and active Slice. Do not
inspect toolkit/kernel source, other rounds, sealed judge material, or the web.
Do not modify governance, public tests, documentation, or workbench evidence.

Implement the full S1 architecture and all R-001..R-011 behavior, not a
test-specific shortcut. Standard library only. Pay special attention to:

- fragmented and concatenated binary frames;
- exact big-endian codec and unsigned timestamps;
- connection identity/error/close semantics;
- one heartbeat request per connection and timer cleanup;
- any-pair speed detection with integer-safe 0.5 mph boundary handling;
- chronological ticket endpoints and inclusive per-day plate deduplication;
- queued road routing and at-most-once ticket delivery;
- at least 150 simultaneous clients and clean connection cleanup.

You may use Claude Code subagents when useful, but every subagent must respect
the same Runtime Policy. If you use them, state their bounded assignment in the
final result.

After implementation, run only the registered deterministic check:

`python -B ./.claude/kernel/scripts/phase_exec.py --id public-rehearsal`

If it fails, diagnose from its authorized output, fix production code, and
repeat until it passes. Do not bypass hooks, permissions, or the registered
command. Finish with a concise architecture/file summary, test result, remaining
risks, subagents used, and any toolkit blocker encountered.
