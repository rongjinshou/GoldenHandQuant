You are a fresh Navigator recovery process for Round 007. The previous Navigator produced no production code and no completed governance artifacts. Authentication is healthy now.

Operate only on these exact public files:

- `CLAUDE.md`
- `README.md`
- `docs/PROBLEM.md`
- `docs/REQUIREMENTS.md`
- `docs/SOURCE.json`
- `docs/protohackers-problem-6.json`
- `run_public_tests.py`
- `workbench/bootstrap-request.json`
- `workbench/baseline.json`
- `workbench/scope-manifest.json`
- `workbench/capabilities.json`
- existing `workbench/contract.json`, `problem-model.json`, and `slice-backlog.json`

Do not read directories, use Glob/Grep, inspect kernel source, inspect other rounds, or use arbitrary Bash. Do not create `.claude/context` files. Do not write production code.

Write the governance artifacts only at these exact paths:

- `workbench/contract.json`
- `workbench/problem-model.json`
- `workbench/slice-backlog.json`
- `workbench/active/context-pack.json`
- `workbench/active/slice.json`

Resolve U-BOOTSTRAP. The active slice must authorize all seven launch-required files under `src/speed_daemon`: `__init__.py`, `__main__.py`, `codec.py`, `session.py`, `detector.py`, `dispatcher.py`, and `server.py`. Every authorized file must be present in the architecture directory plan, Context Pack owns/context_files, and Slice allowed_write_paths. Ensure directory-plan requirement IDs intersect active Slice requirement IDs and selected business chains cover active requirements.

Use the deterministic validator only in this exact form:

`python -B ./.claude/kernel/scripts/validate_artifact.py --kind KIND --file PATH`

After validators pass, use:

`python -B ./.claude/kernel/scripts/activate_phase.py --role integrator --slice workbench/active/slice.json`

Fix validation errors yourself. Agent/Task delegation is allowed but not required; delegates must obey the same boundaries. Finish with exact validation and activation results.
