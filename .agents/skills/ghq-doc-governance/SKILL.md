---
name: ghq-doc-governance
description: Govern GoldenHandQuant repository documentation across SPECs, architecture designs/ADRs, execution plans, reports, runbooks, decision logs, debt records, and historical feature dossiers. Use when Codex creates or reviews a requirement/design/plan, changes architecture or data/trading semantics, audits stale or conflicting docs, classifies docs/feat topics, closes or supersedes a feature, or fixes documentation governance checks. Do not use for ordinary code-only edits with no documentation or architectural impact.
---

# GoldenHandQuant Documentation Governance

Treat this skill as a workflow, never as the source of project truth.

## Load the authority chain

Read, in order:

1. `AGENTS.md`
2. `docs/README.md`
3. `docs/rules/document-governance.md`
4. `docs/catalog.yaml`
5. The task-specific rules and active topic entrypoint selected by those files

Do not infer current behavior from a random `docs/feat` document. Verify code, tests, schema, and runtime evidence.

## Choose the smallest artifact

- Use a prompt/thread plan for a local, low-risk change that fits one task.
- Create a SPEC when scope, non-goals, invariants, or acceptance criteria need agreement.
- Create a Design/ADR when changing boundaries, dependencies, Protocols, state machines, schemas, data definitions, live safety, failure semantics, migrations, or process topology.
- Create a persisted Plan only when `PLANS.md` says the work must survive one task or coordinate multiple slices.
- Create/update a Runbook only for current operational steps.
- Use a Report or closure section for actual results and evidence, not future intent.

Never use an implementation checklist as a substitute for architecture design.

## Create a topic

1. Use `docs/feat/MMDD-feature-name/`.
2. Add the topic to `docs/catalog.yaml`.
3. Set `legacy: false`.
4. Add the required YAML frontmatter to the entrypoint.
5. Follow the content requirements in `document-governance.md`.
6. Run:

```powershell
$WIN_PYTHON scripts/build_docs_index.py
$WIN_PYTHON scripts/check_docs.py
```

## Review a design

Require concrete answers for:

- affected layers and subdomains;
- dependency direction and ownership;
- contracts, state transitions, and data flow;
- failure-open/failure-closed behavior;
- schema/data migration and rollback;
- observability and operational impact;
- rejected alternatives;
- acceptance items mapped to tests.

Reject prose that only lists files or prewrites implementation code without explaining these decisions.

## Work with legacy documents

- Use catalog status over stale status text inside legacy files.
- Leave archived history intact unless correcting a factual hazard.
- Mark replacement relationships in catalog instead of rewriting every old file.
- Never carry `superpowers:*`, ClaudeCode, or old agent orchestration instructions from historical plans into a current task.
- If a legacy topic becomes active again, upgrade its entrypoint to governed frontmatter and set `legacy: false`.

## Close or supersede work

1. Record actual delivery, deviations, tests, runtime/data evidence, and rollback state.
2. Change catalog status to `implemented` or `superseded`.
3. Set `superseded_by` when applicable.
4. Update `docs/rules/decision-log.md`.
5. Update `docs/rules/debt-ledger.md` when debt is created or closed.
6. Regenerate `docs/INDEX.md`.
7. Run `scripts/check_docs.py` and the relevant project verification.

Do not mark work implemented based only on checked boxes.

## Guardrails

- Keep one authoritative owner for each fact; link instead of copying.
- Do not force a documentation change for an equivalent refactor or local bug fix with no contract impact.
- Do not delete production data or historical records while performing documentation cleanup.
- Do not hand-edit `docs/INDEX.md`.
- When checks expose a conflict, fix the source document or catalog rather than weakening the check.
