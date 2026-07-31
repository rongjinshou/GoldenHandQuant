Edit only `workbench/slice-backlog.json`. Keep status READY and set:

- `contract_sha256`:
  `4a01f99960cafeddbd4f30435dfe493851ca47a3a51599cdefddc30e1f186c58`
- `baseline_sha256`:
  `46fccc0a0ac9a14f8dcfb672a1dbd1b94e9fb89298835422613a1306c7ceb438`
- `problem_model_sha256`:
  `07c46202168c6fb884d1fb3ccc1555a6a1cafa99231829e3e8e9031d4dc31510`

Do not read, call Agent, or write production code. Run only:

`python -B ./.claude/kernel/scripts/validate_artifact.py --kind slice-backlog --file workbench/slice-backlog.json --gate-ready`

Stop after `VALID kind=slice-backlog`.
