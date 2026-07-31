Edit only `workbench/problem-model.json`. Do not call Agent or read anything.
Replace:

- `scope_sha256` with
  `c866d92f9ea79aafef337354fb00c15347e92d16d15204e807c9022c228a6498`
- `contract_sha256` with
  `d9d4e93acc68ae34c2819777c9da670abb9b5311aec95a8171d677792268a747`

Then run only:

`python -B ./.claude/kernel/scripts/validate_artifact.py --kind problem-model --file workbench/problem-model.json`

Stop after the successful `VALID kind=problem-model` output. Do not write
production code.
