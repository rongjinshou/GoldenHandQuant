# Round 008 — Speed Daemon / Toolkit 3.1.4

## Outcome

- Final candidate: `7b739a98671612d274722f8c72c8a77bbd6412769fb6577e5a93cc3b1de49008`
- Official public tests: 5/5 PASS.
- Candidate verification: PASS in two distinct fresh processes.
- Slice evaluation: PASS, 7 files, 682 additions, 0 deletions.
- Deterministic gate: `SUBMITTABLE=true`.
- Web use: 0.
- Codex production-code writes: 0. All seven production files and both production
  repairs were written by Claude Code Integrator.

## Subagent proof

Two independent, machine-gated Claude Code parent/child traces passed:

1. Navigator → Navigator, nonce `R8-NAV-20260731-A2`.
2. Integrator → Integrator, nonce `R8-INT-20260731-A2`.

Each trace contains one top-level Agent call, matching-role `task_started`, child
events tied by `parent_tool_use_id`, a child Read, no nested Agent, no permission
denials, the child's nonce result, and explicit parent adoption. See the corresponding
`*.jsonl` and `*.gate.json` files under `evidence/`.

## Claude Code usage

- JSONL traces: 22 (20 completed results; two interrupted/failed attempts preserved).
- Completed-result turns: 219.
- Input tokens: 290,205.
- Cache-read input tokens: 4,760,704.
- Output tokens: 115,455.
- Reported cost: USD 6.805892.
- Agent calls: 2; child events: 6.

## Defects found

| ID | Defect | Disposition |
|---|---|---|
| R8-SUBAGENT-DISABLED | Role tool lists, adapter prompt and round metadata disabled/contradicted subagent use. | Fixed in toolkit 3.1.4; two real gates pass. |
| R8-BOOTSTRAP-DEADLOCK | Missing runtime policy blocked the bootstrap command itself; allow rule did not accept `python -B` and exact workspace prefix. | Fixed with admission regression. |
| R8-TRACE-ENCODING | PowerShell redirected Claude JSONL as UTF-16 while verifier assumed UTF-8. | Fixed with BOM-aware decoding and tests. |
| R8-INIT-TOOL-ALIAS | Claude advertised `Task` at init but emitted `Agent` tool calls. | Verifier accepts capability alias while requiring actual Agent evidence. |
| R8-NAVIGATOR-COMMAND-LOOP | Navigator guessed nonexistent harness commands and continued reading after useful output. | Exact process was stopped; bounded validator-driven prompts completed governance. General watchdog remains recommended. |
| R8-GOVERNANCE-SHAPE | Initial Problem Model, Backlog and Context artifacts did not match schemas. | Repaired through validators; activation passed. |
| R8-HASH-SEMANTICS | Canonical JSON hash was confused with raw file SHA used for bindings. | Rebound using harness diagnostics; document API distinction in next release. |
| R8-BUSINESS-CHAIN-COVERAGE | `M-PACKAGE` was active but absent from `BC-LAUNCH`. | Activator blocked; Navigator repaired chain and cascading hashes. |
| R8-CONTEXT-READ-BOUNDARY | Slice reads exceeded Context Pack files. | Activator blocked; Slice narrowed and activation passed. |
| R8-MODULE-INTEGRATION | Independently generated modules disagreed on message types, field widths, heartbeat framing and method signatures. | First official run failed 4/5; Claude Integrator repaired eight concrete defects; final 5/5 PASS. |
| R8-BEHAVIOR-AUTO-EVIDENCE | Default Slice evaluation found no `checks.jsonl`, so it inherited baseline and reported no behavior change. | Final evaluation supplied explicit baseline/current evidence and correctly records `public-rehearsal` SUT_FAIL→PASS. Automatic event production should be fixed next. |
| R8-PLUGIN-DUPLICATION | Two `superpowers` plugin versions are injected, increasing context and ambiguity. | Nonblocking; not changed during the candidate run. |

## Final evidence

- `workspace/workbench/artifacts/slice-evaluation.json`
- `workspace/workbench/runs/20260731-165937-2e083509/verification-report.json`
- `workspace/workbench/candidates/round8-candidate-final.json`
- `workspace/workbench/submit/round8-gate-final.json`
- `evidence/00-navigator-subagent-canary.gate.json`
- `evidence/03-integrator-subagent-canary.gate.json`
