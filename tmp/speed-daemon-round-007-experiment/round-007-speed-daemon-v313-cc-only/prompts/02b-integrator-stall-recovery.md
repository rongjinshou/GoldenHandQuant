You are the active Integrator for Round 007 S1. A prior Integrator instance
stalled in the model stream after it had already read the public specification,
requirements, source provenance, README, and public test runner. It created no
production files. Continue the same task now; do not repeat broad discovery and
do not try to read the seven missing greenfield files.

Read these exact remaining authorized governance paths directly:

- workbench/contract.json
- workbench/problem-model.json
- workbench/active/context-pack.json
- workbench/active/slice.json

Then immediately implement the full production solution, writing only:

- src/speed_daemon/__init__.py
- src/speed_daemon/__main__.py
- src/speed_daemon/codec.py
- src/speed_daemon/session.py
- src/speed_daemon/detector.py
- src/speed_daemon/dispatcher.py
- src/speed_daemon/server.py

You are the only production-code author. Standard library only. Implement all
R-001..R-011 and the architecture in the Problem Model, including fragmented
and concatenated frames, role/error/close semantics, heartbeat lifecycle,
integer-safe speed/rounding, chronological any-pair detection, inclusive
per-day deduplication, at-most-once queued dispatcher routing, 150+ clients, and
CLI launch.

Do not inspect toolkit/kernel source, other rounds, sealed judge material, or
the web. Do not modify governance, docs, tests, or workbench evidence. Do not
compute hashes or run arbitrary shell commands.

Verify only through the registered command exactly as written:

`python -B ./.claude/kernel/scripts/phase_exec.py --id public-rehearsal`

Fix failures and repeat until it passes. You may use bounded Claude Code
subagents under the same policy. Finish with file/architecture summary, exact
test outcome, remaining risks, subagents used, and toolkit blockers.
