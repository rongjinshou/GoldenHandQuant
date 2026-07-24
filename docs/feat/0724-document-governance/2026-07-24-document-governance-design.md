---
id: ADR-DOC-001
type: design
status: implemented
authority: decision-record
spec: SPEC-DOC-001
created: 2026-07-24
reviewed: 2026-07-24
---

# Codex 文档与架构知识治理设计

## 1. 设计结论

采用“权威入口 + 状态 catalog + 派生索引 + 自动门禁 + 流程 Skill”的分层结构。
不搬迁历史目录，先通过 catalog 将旧文档从当前工作集隔离。

## 2. 组件与边界

```text
AGENTS.md ──路由──> docs/README.md ──解释──> docs/rules/*
                         │
                         ├──读取──> docs/catalog.yaml（专题状态真相）
                         │                 │
                         │                 └──生成──> docs/INDEX.md
                         │
                         └──计划模板──> PLANS.md

scripts/check_docs.py ──校验上述关系──> scripts/verify_all.py

.agents/skills/ghq-doc-governance
  └──只编排流程，执行时重新读取仓库真相
```

### 所有权

- `AGENTS.md`：自动加载的强制行为和文档路由。
- `docs/README.md`：人类/Agent 单入口和权威顺序。
- `docs/rules/`：当前规范。
- `docs/catalog.yaml`：专题状态、authority、entrypoint、替代关系。
- `docs/INDEX.md`：可读派生视图，禁止手工编辑。
- `PLANS.md`：复杂任务计划契约。
- Skill：创建、审查、关闭文档的过程，不拥有项目架构事实。

## 3. Catalog 数据模型

每个专题包含：

```yaml
id: 0724-document-governance
status: active
authority: working
entrypoint: docs/feat/0724-document-governance/...
reviewed: 2026-07-24
legacy: false
superseded_by: null
note: ...
```

状态与 authority 固定映射：

- draft/accepted/active → working
- implemented → decision-record
- superseded/archived → historical

存量专题使用 `legacy: true`，免于一次性补 frontmatter；重新激活时必须升级。

## 4. 失败语义

以下情况门禁 FAIL：

- 新增专题未登记；
- catalog 指向不存在目录/入口；
- 状态、authority 或 superseded 关系非法；
- 新格式入口缺 frontmatter 或状态冲突；
- active 入口继续调用退役 Superpowers 流程；
- `AGENTS.md` 未进入 Git 或未指向治理入口；
- `INDEX.md` 与 catalog 不一致；
- 治理入口中的本地链接断裂。

活跃文档长时间未复核只 WARN，避免日历阈值制造无意义阻断。

## 5. 迁移策略

1. 清点全部现有专题目录。
2. 只在 catalog 中分类，不修改历史正文。
3. 新治理专题使用完整 frontmatter，形成新旧分界线。
4. 后续每次真正重启 legacy 专题时顺带升级，而非批量重写。

回滚时可移除 catalog/index/checker/Skill，并从 `verify_all.py` 删除文档门禁；
历史 `docs/feat` 正文未移动，因此不存在内容恢复问题。

## 6. 可观测性

- `build_docs_index.py --check` 给出索引漂移。
- `check_docs.py` 输出 ERROR/WARN 和非零退出码。
- `verify_all.py` 汇总 `doc-governance` 独立步骤。
- catalog 与 INDEX 让人类直接看到 active/implemented/historical 分布。

## 7. 被拒绝方案

### 全量移动到 `docs/archive`

拒绝：125 份文件存在大量交叉链接，移动会产生大 diff 和断链风险，业务价值低。

### 把项目规范全部写进 Skill

拒绝：Skill 采用按需加载，且需要跨仓库复用；复制事实会产生第二套真相。

### 每次代码变化强制更新文档

拒绝：会制造形式主义。只有契约、边界、schema、数据口径、实盘安全和运维语义变化才强制设计更新。

### 只靠人工定期审查

拒绝：本次老化正是人工记忆失效的结果。机器可判断的问题必须进入门禁。

## 8. 验证策略

- 单元测试验证索引分组、漏登记检测、退役指令检测和 frontmatter 契约。
- 实仓 `check_docs.py` 验证 37 个专题完整覆盖。
- 官方 `quick_validate.py` 验证 Skill 结构。
- `verify_all.py` 验证不破坏代码、前端产物和生产数据质量。
