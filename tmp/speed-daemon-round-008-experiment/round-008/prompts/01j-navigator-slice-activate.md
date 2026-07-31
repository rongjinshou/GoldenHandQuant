Repair only `workbench/active/slice.json`, then activate Integrator. Do not call
Agent, read other files, or write production code.

Set these raw file SHA-256 bindings:

- baseline_sha256 `46fccc0a0ac9a14f8dcfb672a1dbd1b94e9fb89298835422613a1306c7ceb438`
- contract_sha256 `4a01f99960cafeddbd4f30435dfe493851ca47a3a51599cdefddc30e1f186c58`
- problem_model_sha256 `07c46202168c6fb884d1fb3ccc1555a6a1cafa99231829e3e8e9031d4dc31510`
- slice_backlog_sha256 `67f7361f0ae11d2a40b35d6fe0a4e0683c560005f406ca58ee912537e3936067`
- context_pack_sha256 `56c5dfb7d0780c452e27c1ce85942034c2d1c1c5f182bd514beecaf7e0d3e829`

Keep predecessor_candidate_sha256
`4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945`
and predecessor_green_point JSON null, including the snapshot.

Replace module_ids with:
M-PACKAGE, M-ENTRYPOINT, M-CODEC, M-DETECTOR, M-DISPATCHER, M-SESSION,
M-SERVER.

Keep all R-001..R-011, four business chain IDs, public-rehearsal checks, the
seven production paths in allowed_read_paths and allowed_write_paths, ACTIVE
status, integrator role, and the 7-file/800-addition budget.

Run only, in order:

1. `python -B ./.claude/kernel/scripts/validate_artifact.py --kind slice --file workbench/active/slice.json`
2. `python -B ./.claude/kernel/scripts/activate_phase.py --role integrator --slice workbench/active/slice.json`

Fix only exact hash diagnostics if necessary. Stop only after
`PHASE_ACTIVATED`.
