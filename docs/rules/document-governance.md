---
id: RULE-DOC-GOVERNANCE
type: rule
status: active
authority: normative
reviewed: 2026-07-24
---

# 文档治理与生命周期

## 1. 文档职责

| 类型 | 回答的问题 | 权威期限 |
|---|---|---|
| `AGENTS.md` | 在这个仓库工作必须遵守什么 | 持续有效 |
| Rule | 当前工程/业务约束是什么 | 持续有效 |
| SPEC | 要解决什么、什么算完成 | 被替代前有效 |
| Design/ADR | 为什么采用这个架构、边界和失败语义是什么 | 长期决策记录 |
| Plan | 如何分片实施和验证 | 任务进行期间 |
| Report | 实际结果、证据和偏差是什么 | 历史证据 |
| Runbook | 当前如何操作系统 | 被新 runbook 替代前有效 |

同一个事实只能有一个权威所有者。其他文档使用链接，不复制数字、命令和状态。

## 2. 状态模型

```text
draft → accepted → active → implemented
                     ↘ superseded → archived
```

- `draft`：未批准，不得据此实施高风险变化。
- `accepted`：需求/设计已接受，尚未实施。
- `active`：正在执行或持续运营。
- `implemented`：已落地且有验证证据；作为决策记录保留。
- `superseded`：已被另一专题替代，必须填写 `superseded_by`。
- `archived`：只保留历史价值，不再指导当前实现。

`docs/catalog.yaml` 是所有 `docs/feat/*` 专题状态的单一真相源。历史正文中的“待评审”“进行中”
等字样可能是当时时点，不能覆盖 catalog。

## 3. 新专题最低要求

新建专题时：

1. 使用 `docs/feat/MMDD-feature-name/`，同时登记到 `docs/catalog.yaml`。
2. 入口文档必须包含 YAML frontmatter：

```yaml
---
id: SPEC-NNN
type: spec
status: draft
authority: working
created: YYYY-MM-DD
reviewed: YYYY-MM-DD
supersedes: []
code_anchors: []
---
```

3. SPEC 必须包含范围、非目标、业务不变量和可验证验收项。
4. Design/ADR 必须包含边界、依赖、接口/数据流、失败语义、迁移回滚、替代方案与验证策略。
5. Plan 使用根目录 `PLANS.md`，不得用逐行代码草稿代替架构设计。

存量专题标记为 `legacy: true`，不强迫重写 frontmatter；一旦重新激活，应升级到新格式。

## 4. 何时必须更新架构文档

出现以下变化之一，代码合入前必须更新 Design/ADR 或当前 Rule：

- 跨层依赖或子域职责变化；
- Protocol、公共 API、状态机或交易业务不变量变化；
- DuckDB/SQLite schema、数据口径、迁移或回填变化；
- 实盘安全闸、失败开放/关闭语义变化；
- 新增外部系统、后台任务、进程边界或运维前置条件。

局部重命名、等价重构、测试补强和不改变契约的 bug fix 不强制新建设计文档。

## 5. 关闭专题

完成专题时必须：

1. 将 catalog 状态更新为 `implemented` 或 `superseded`。
2. 记录实际交付、测试、运行/数据证据和计划偏差。
3. 更新 `decision-log.md`；若清偿债务，同时更新 `debt-ledger.md`。
4. 运行 `scripts/build_docs_index.py`。
5. 运行 `scripts/check_docs.py` 与相关代码验收。

禁止通过删除旧文档掩盖历史。Git 提供版本历史，但关键决策、失败路线和回滚依据仍应保留为可搜索档案。

## 6. Skill、Plugin 与仓库文档边界

- 仓库文档保存 GoldenHandQuant 当前事实。
- `.agents/skills/ghq-doc-governance` 保存创建、审查和关闭文档的可复用流程。
- Skill 不复制架构红线、数据 schema 或实时状态，必须回读本仓库入口。
- 工作流稳定并需要跨仓库/跨团队分发时，再打包为 Plugin；项目事实仍留在各仓库。

## 7. 自动门禁

`scripts/check_docs.py` 负责：

- catalog 是否完整覆盖全部专题目录；
- 状态、authority、entrypoint 和 superseded 关系是否合法；
- 新格式专题是否有 frontmatter；
- active 文档是否引用退役的 Superpowers 执行指令；
- 生成的 `docs/INDEX.md` 是否与 catalog 一致；
- `AGENTS.md` 是否已进入版本控制并正确路由到本入口。

老化时间只告警，不直接失败；事实冲突、断链和未登记专题才阻断验收。
