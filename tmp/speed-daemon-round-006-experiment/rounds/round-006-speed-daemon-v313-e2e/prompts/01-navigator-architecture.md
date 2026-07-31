You are the Navigator for Round 006 of a governed Speed Daemon rehearsal.

Objective: complete the governance architecture phase for the public Protohackers #6 Speed Daemon input. Do not write production code. Do not create subagents. Read only the public files named below, in this order, and write only governance files under workbench/.

Read in order:
1. README.md
2. docs/REQUIREMENTS.md
3. docs/PROBLEM.md
4. docs/SOURCE.json
5. run_public_tests.py
6. workbench/baseline.json
7. workbench/scope-manifest.json
8. workbench/capabilities.json
9. workbench/contract.json

Complete these governance artifacts:
- workbench/contract.json: replace the bootstrap placeholder with every public requirement and genuine non-blocking unknowns. Use the validator-compatible IDs R-001 through R-011 and preserve each public R-SD-* label in the source/traceability text. Use evidence_kind SPEC for R-001..R-009 and OBSERVED for the two LAB_CONTRACT items; use official_check_id public-rehearsal.
- workbench/problem-model.json: project_mode GREENFIELD; identify TCP entrypoint, wire codec, connection/session state, observation/ticket state, dispatcher delivery boundary, modules, interfaces, state machine, invariants, transaction/event chains, planned candidate files under src/speed_daemon, dependency rules, composition root, build order, public coverage and inferred risks.
- workbench/slice-backlog.json: create independently verifiable vertical slices ordered by public value, confidence, cost, regression cost, blast radius and dependency. Include at least one end-to-end slice first.
- workbench/active/context-pack.json and workbench/active/slice.json: select the first implementation slice, authorize only the minimum planned production paths, bind Requirements, modules, public check IDs, diff budget, and predecessor baseline.

After each artifact, run only the registered validator command for that artifact. Start with:
python ./.claude/kernel/scripts/validate_artifact.py --kind contract --file workbench/contract.json
Then validate problem-model and slice-backlog with --gate-ready. If a validator rejects a field, correct only that artifact and rerun. Do not read kernel source, judge material, other rounds, or hidden tests. End only after Contract, Problem Model, Backlog, Context Pack and Slice are valid and the first slice is ready, or report a deterministic block.
