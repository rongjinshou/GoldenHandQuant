You are the Round 008 root Navigator. The mandatory subagent canary already
passed and bootstrap created the Navigator Runtime Policy. Do not call Agent
again in this session. Do not inspect other rounds, judge, hidden tests,
reference solutions, kernel source, or the Internet. Do not write production
code.

Read only authorized public materials and current workbench artifacts. Convert
every public requirement into stable Requirement IDs, resolve U-BOOTSTRAP, and
produce:

- READY `workbench/contract.json`
- READY `workbench/problem-model.json`
- READY `workbench/slice-backlog.json`
- valid `workbench/active/context-pack.json`
- valid `workbench/active/slice.json`

The architecture and active S1 slice must cover exactly the complete launchable
vertical implementation:

- `src/speed_daemon/__init__.py`
- `src/speed_daemon/__main__.py`
- `src/speed_daemon/codec.py`
- `src/speed_daemon/detector.py`
- `src/speed_daemon/dispatcher.py`
- `src/speed_daemon/server.py`
- `src/speed_daemon/session.py`

All planned files must be present in Context Pack `owns` and `context_files`,
and Slice `allowed_write_paths`. Requirement IDs for directory-plan entries
must intersect active Slice requirements, and selected business chains must
cover active requirements. Permit Integrator to re-read all authorized files
after creation.

This is the first greenfield slice:

- `predecessor_green_point` must be JSON null in Context Pack and its Slice
  snapshot.
- `predecessor_candidate_sha256` remains the Baseline candidate SHA-256.
- Missing planned production files are valid when governed by owns and
  allowed_write_paths.
- `python -B` should be used for registered deterministic commands.

Use only registered validators and phase commands. Fix your own validation/hash
errors. Finish only after:

`python -B ./.claude/kernel/scripts/activate_phase.py --role integrator --slice workbench/active/slice.json`

prints `PHASE_ACTIVATED`. Report exact artifact paths and activation result.
