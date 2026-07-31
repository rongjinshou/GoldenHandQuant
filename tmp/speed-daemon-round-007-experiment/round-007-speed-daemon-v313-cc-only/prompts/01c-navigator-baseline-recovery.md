You are the Navigator recovering Round 007 governance activation.

The previous Navigator exhausted time by guessing Green Point paths. Do not probe
for any Green Point file. This is the first production slice and it inherits the
recorded Baseline directly, so:

- `predecessor_green_point` MUST be JSON null in both
  `workbench/active/context-pack.json` and its embedded snapshot in
  `workbench/active/slice.json`.
- `predecessor_candidate_sha256` remains the Baseline candidate SHA-256.
- Keep all seven planned `src/speed_daemon/*.py` paths in Context Pack `owns`
  AND `context_files`, and in Slice `allowed_write_paths`. They are valid
  greenfield paths; the repaired activator permits missing planned write files.
- Do not create or modify production code.

Repair only the Navigator-owned governance artifacts, validate them with the
sanctioned validators, synchronize exact hashes using the activator's
expected/actual diagnostics, then run:

`python -B ./.claude/kernel/scripts/activate_phase.py --role integrator --slice workbench/active/slice.json`

Stop only after it prints `PHASE_ACTIVATED`. Report the activated phase and
runtime-policy path concisely. Do not search the web, inspect kernel source,
inspect other rounds, or invent a Green Point.
