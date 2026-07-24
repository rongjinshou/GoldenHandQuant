---
id: PLANS-TEMPLATE
type: plan-template
status: active
authority: normative
reviewed: 2026-07-24
---

# GoldenHandQuant Execution Plans

复杂、跨层、涉及数据迁移或实盘安全的工作先计划再编码。简单且低风险的局部修复可以只在任务线程中计划。

## 何时必须落盘

满足任一条件时，在对应 `docs/feat/MMDD-feature-name/` 下创建 plan：

- 改变 domain 边界、依赖方向、Protocol 或持久化 schema；
- 改变交易、资金、风控、数据口径或失败语义；
- 需要迁移/回填生产数据；
- 预计跨多个任务或无法在一次工作会话中完成；
- 需要多位开发者、多个 Codex 任务或外部审批协作。

只涉及实现顺序、且可以在一次任务中完成的计划，保留在 Codex Plan Mode/任务计划中，不必制造永久文档。

## Plan 模板

```markdown
---
id: PLAN-NNN
type: plan
status: active
authority: working
spec: SPEC-NNN
design: ADR-NNN
created: YYYY-MM-DD
reviewed: YYYY-MM-DD
---

# 标题

## Goal

最终行为和用户价值。

## Current state

当前代码、数据、缺陷复现和约束。只写已核实事实。

## Architectural impact

- 受影响层/子域：
- 依赖方向是否变化：
- Protocol / schema /状态机是否变化：
- 失败语义、迁移和回滚：

若全部为“无”，明确写“无架构影响”，不要省略。

## Decision trace

| 验收项 | 设计决策 | 实现位置 | 验证 |
|---|---|---|---|
| AC-1 | D-1 | 待实施 | 待实施 |

## Implementation slices

每个 slice 必须可独立验证，优先测试先行。写目标和验收，不写大段待复制代码。

## Verification

- 针对性测试：
- 全量验收：
- 生产/数据只读复核：

## Rollback

说明代码、schema、数据和外部状态如何恢复。

## Closure

完成后记录实际结果、偏离计划的决策、测试证据，并更新 catalog。
```

## 计划纪律

- SPEC 定义“为什么和验收什么”，Design/ADR 定义“架构如何成立”，Plan 只定义“如何交付”。
- Plan 中每个重要实现 slice 必须能追溯到验收项或设计决策。
- 不把聊天过程、逐行代码草稿、临时排障日志写成永久设计。
- 完成后将 plan 状态改为 `implemented`；被新方案替代则标 `superseded` 并指向替代者。
- checkbox 只代表执行进度，不能替代测试、提交、运行结果或数据审计证据。
