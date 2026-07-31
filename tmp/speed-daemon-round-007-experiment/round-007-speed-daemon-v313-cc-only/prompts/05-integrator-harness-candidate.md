You are the active S1 Integrator. Slice evaluation is PASS and public rehearsal
is independently green. Run exactly this deterministic candidate harness command
as your first and only tool call:

`python -B ./.claude/kernel/harness/harness.py run --level candidate --config workbench/harness/config.json --manifest workbench/harness/manifest.json`

Do not read/edit files, use subagents, or run anything else. Report exact exit
code, classification, candidate hash, fresh-process repetitions/results,
gate-eligibility, and the verification-report path printed by the command, then
stop.
