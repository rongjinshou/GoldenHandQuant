Replace only `workbench/active/context-pack.json` with a valid schema v3
Integrator Context Pack for S1. Do not call Agent or write production code.

Required scalar/binding values:

- problem_id `protohackers-6-speed-daemon`
- slice_id/task_id/backlog_item_id `S1`
- role `integrator`, phase `integrate`
- baseline_sha256 `46fccc0a0ac9a14f8dcfb672a1dbd1b94e9fb89298835422613a1306c7ceb438`
- contract_sha256 `4a01f99960cafeddbd4f30435dfe493851ca47a3a51599cdefddc30e1f186c58`
- problem_model_sha256 `07c46202168c6fb884d1fb3ccc1555a6a1cafa99231829e3e8e9031d4dc31510`
- slice_backlog_sha256 `67f7361f0ae11d2a40b35d6fe0a4e0683c560005f406ca58ee912537e3936067`
- predecessor_green_point JSON null

Include non-empty `summary`, `goal`; `acceptance` with official_check_ids
[`public-rehearsal`] and empty derived/focused lists; allowed_check_ids
[`public-rehearsal`]; budget max_diff 800, max_bytes 110000, max_files 7,
max_read_events 160.

`must_not_change` must protect README.md, docs, run_public_tests.py, .claude,
workbench/candidates, and workbench/runs.

`owns` and object-form `context_files` (`path`, `priority`, `reason`) must cover
the authorized public docs/workbench artifacts and all seven planned production
files. The seven production files are:
`__init__.py`, `__main__.py`, `codec.py`, `detector.py`, `dispatcher.py`,
`server.py`, `session.py` under `src/speed_daemon/`.

Use these ID lists exactly:

- requirement_ids: R-001 through R-011
- business_chain_ids: BC-LAUNCH, BC-CAMERA-TICKET, BC-ERROR, BC-STORED-TICKET
- module_ids: M-PACKAGE, M-ENTRYPOINT, M-CODEC, M-DETECTOR, M-DISPATCHER,
  M-SESSION, M-SERVER
- interface_ids: IFC-CODEC, IFC-DETECTOR, IFC-DISPATCHER, IFC-SESSION,
  IFC-SERVER
- state_machine_ids: SM-CONNECTION-ROLE
- transaction_boundary_ids: TX-DETECTOR-DISPATCHER,
  TX-SESSION-ERROR-CLOSE
- event_chain_ids: EC-HEARTBEAT, EC-TICKET-DELIVERED
- risk_ids: RISK-ROUNDING, RISK-PERDAY, RISK-CONCURRENCY
- unknowns: []

Run only:
`python -B ./.claude/kernel/scripts/validate_artifact.py --kind context-pack --file workbench/active/context-pack.json`

Iterate only on validator diagnostics and stop at `VALID kind=context-pack`.
