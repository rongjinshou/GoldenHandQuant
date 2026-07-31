# Round 007 execution rules

- Only Claude Code may create or modify files under `workspace/src/speed_daemon/`.
- Codex may prepare prompts/configuration, launch processes, inspect state, run verification, and record evidence.
- Codex must not copy Round 006 production code into this round or manually repair production code.
- Agent/Task tools are allowed so subagent behavior can be observed. WebSearch/WebFetch remain disabled.
- Every Claude invocation gets separate event, debug, stderr, completion, and monitoring records.
- Absence of a completion event is not described as a deadlock without process and event evidence.
