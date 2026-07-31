Edit only `workbench/slice-backlog.json`. Do not call Agent or read anything.
Replace:

- `contract_sha256` with
  `d9d4e93acc68ae34c2819777c9da670abb9b5311aec95a8171d677792268a747`
- `problem_model_sha256` with
  `83ae217a90d2b19e99345d026f88ad48d0c91492e1d7d5f67ac4841fec550d92`

Keep the baseline candidate SHA unchanged. Run only:

`python -B ./.claude/kernel/scripts/validate_artifact.py --kind slice-backlog --file workbench/slice-backlog.json`

Stop after `VALID kind=slice-backlog`. Do not write production code.
