The harness binds governance artifacts by raw file SHA-256, not canonical JSON
SHA-256. Edit only `workbench/slice-backlog.json`:

- `contract_sha256` =
  `4a01f99960cafeddbd4f30435dfe493851ca47a3a51599cdefddc30e1f186c58`
- `baseline_sha256` =
  `54e3b7450c8f31f1007f26d363dc31e39d9a06cdf97bc8c3593b2a2409f7e14d`
- `problem_model_sha256` =
  `d512dab8de963b0f242324256435873f6d50b6651688123c665e69a0797cd813`

Do not read, call Agent, or write production code. Run only:

`python -B ./.claude/kernel/scripts/validate_artifact.py --kind slice-backlog --file workbench/slice-backlog.json`

Stop after `VALID kind=slice-backlog`.
