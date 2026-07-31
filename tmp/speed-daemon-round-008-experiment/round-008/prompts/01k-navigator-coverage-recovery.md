You are the Round 008 Navigator resolving the exact activation blocker. Do not
call Agent, inspect kernel source/other rounds, or write production code.

The active S1 legitimately includes `M-PACKAGE` because
`src/speed_daemon/__init__.py` is required by the launchable package.
`BC-LAUNCH` currently omits that module. Make the minimal governance correction:

1. In `workbench/problem-model.json`, add `M-PACKAGE` to the existing
   `BC-LAUNCH.module_ids`. Change nothing else semantically.
2. Validate Problem Model with `--gate-ready`.
3. Update only SHA binding fields, in dependency order, in:
   - `workbench/slice-backlog.json`
   - `workbench/active/context-pack.json`
   - `workbench/active/slice.json`
4. Use only exact expected/actual SHA diagnostics emitted by
   `activate_phase.py`; do not guess or use arbitrary shell/hash commands.
5. Keep first-slice predecessor_green_point null and all seven production
   paths.

Allowed commands are only:

- `python -B ./.claude/kernel/scripts/validate_artifact.py --kind problem-model --file workbench/problem-model.json --gate-ready`
- the analogous validator commands for slice-backlog, context-pack and slice
- `python -B ./.claude/kernel/scripts/activate_phase.py --role integrator --slice workbench/active/slice.json`

Iterate only on exact diagnostics. Stop only after `PHASE_ACTIVATED`.
