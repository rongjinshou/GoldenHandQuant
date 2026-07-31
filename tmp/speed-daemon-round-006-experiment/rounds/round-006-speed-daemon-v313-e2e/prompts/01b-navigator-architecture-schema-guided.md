You are a fresh Navigator attempt continuing Round 006 after a preserved partial attempt. The Contract and Problem Model are already valid; do not rewrite them unless a validator explicitly requires a hash/status update. Do not read kernel source, do not use directory-wide Grep/Glob, and do not create subagents.

Read only these governance files and public inputs as needed:
- workbench/contract.json
- workbench/problem-model.json
- workbench/slice-backlog.json
- workbench/baseline.json
- workbench/scope-manifest.json
- docs/REQUIREMENTS.md and README.md if traceability needs confirmation

Complete the remaining governance phase:
1. Update contract_sha256 and problem_model_sha256 bindings after the valid artifacts exist.
2. Finish workbench/slice-backlog.json and validate it with:
   python ./.claude/kernel/scripts/validate_artifact.py --kind slice-backlog --file workbench/slice-backlog.json --gate-ready
3. Schema facts for backlog items: value.score_units is integer 1; effort and regression_cost are one of S/M/L; blast_radius is one of low/medium/high; value.evidence_kind is SPEC/OBSERVED/INFERRED/UNKNOWN; include id/title/status/requirement_ids/business_chain_ids/module_ids/depends_on/value/confidence_percent/effort/regression_cost/blast_radius/priority/priority_basis/acceptance_check_ids/risk_ids/unknowns.
4. Create and validate workbench/active/context-pack.json and workbench/active/slice.json for SL-001. The first slice must be ACTIVE, bind the baseline and valid governance hashes, include only the planned src/speed_daemon files, required modules/requirements/business chain/check IDs, predecessor baseline, and a finite diff budget.
5. Use the registered artifact validators only. Do not run arbitrary shell, do not read validator source, and do not touch src/.

End with a concise summary after Contract, Problem Model, Backlog, Context Pack and Slice are all valid and the first slice is active, or report the deterministic validation error.
