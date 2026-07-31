You are the active S1 Integrator. Candidate verification is PASS and
GATE_ELIGIBLE=true. Run exactly this deterministic Gate command as your first
and only tool call:

`python -B ./.claude/kernel/harness/harness.py gate --report workbench/runs/20260731-153009-d080bfa0/verification-report.json --config workbench/harness/config.json --manifest workbench/harness/manifest.json`

Do not read/edit files, use subagents, or run anything else. Report exact exit
code, gate outcome, SUBMITTABLE value, candidate hash, issues and Gate decision
artifact path printed by the command, then stop.
