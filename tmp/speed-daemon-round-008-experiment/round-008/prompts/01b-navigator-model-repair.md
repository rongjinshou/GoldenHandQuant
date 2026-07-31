You are the Round 008 Navigator recovering a governance draft after the prior
session guessed non-existent harness commands. Do not call Agent. Do not inspect
kernel source, other rounds, judge/hidden/reference material, or the Internet.
Do not write production code. Do not run harness, baseline, activation, or any
unlisted command.

Repair only `workbench/problem-model.json` so the deterministic validator
accepts it as a DRAFT. The previous draft used the wrong module object shape.
Every module must contain exactly the required semantic fields:

- `id`: stable ID such as `M-CODEC`
- `name`: short module name
- `responsibility`: one non-empty string
- `paths`: non-empty list of governed production paths
- `depends_on`: list of module IDs
- `status`: `PLANNED` for greenfield
- `requirement_ids`: non-empty list

Keep all seven planned files and all R-001 through R-011 coverage. Preserve the
existing public-only architecture intent. Other arrays must use the shapes
reported by validator errors; do not invent alternative field names.

After each Edit, run only:

`python -B ./.claude/kernel/scripts/validate_artifact.py --kind problem-model --file workbench/problem-model.json`

Iterate on exact validator diagnostics until it prints
`ARTIFACT_VALID kind=problem-model`. Stop immediately and report that line.
