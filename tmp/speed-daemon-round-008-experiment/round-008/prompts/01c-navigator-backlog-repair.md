You are the Round 008 Navigator repairing only
`workbench/slice-backlog.json`. Do not call Agent, inspect other files, or run
any command except the validator below. Do not write production code.

Keep the single complete S1 vertical slice and R-001 through R-011. Replace its
ad-hoc item fields with these required fields:

- `id`: `S1`
- `title`: non-empty string
- `status`: `READY`
- `requirement_ids`: R-001 through R-011
- `business_chain_ids`: the four existing BC IDs
- `module_ids`: all seven M-* IDs from the validated Problem Model
- `depends_on`: []
- `value`: object with `evidence_kind`, `score_units`, `basis`
- `confidence_percent`: integer 0..100
- `effort`: `L`
- `regression_cost`: `L`
- `blast_radius`: `high`
- `priority`: 1
- `priority_basis`: non-empty public-spec rationale
- `acceptance_check_ids`: [`public-rehearsal`]
- `risk_ids`: the three existing risk IDs
- `unknowns`: []

Preserve the top-level fields and zero hashes for now. Run only:

`python -B ./.claude/kernel/scripts/validate_artifact.py --kind slice-backlog --file workbench/slice-backlog.json`

Stop immediately when it prints `VALID kind=slice-backlog`.
