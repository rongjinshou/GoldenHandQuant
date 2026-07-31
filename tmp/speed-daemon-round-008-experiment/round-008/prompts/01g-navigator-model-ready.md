Edit only `workbench/problem-model.json`. Set:

- `status`: `READY`
- `scope_sha256`:
  `d50978101c52be921674cca795a5026faa3972b093aca3938c479d812c07b63a`
- `baseline_sha256`:
  `46fccc0a0ac9a14f8dcfb672a1dbd1b94e9fb89298835422613a1306c7ceb438`
- `contract_sha256`:
  `4a01f99960cafeddbd4f30435dfe493851ca47a3a51599cdefddc30e1f186c58`

Do not read, call Agent, or write production code. Run only:

`python -B ./.claude/kernel/scripts/validate_artifact.py --kind problem-model --file workbench/problem-model.json --gate-ready`

Stop after `VALID kind=problem-model`.
