---
id: PLAN-DOC-001
type: plan
status: implemented
authority: decision-record
spec: SPEC-DOC-001
design: ADR-DOC-001
created: 2026-07-24
reviewed: 2026-07-24
---

# Codex 文档治理实施计划

## Goal

在不搬迁历史正文的前提下，让人类和 Codex 都能可靠区分当前规范、活跃工作、决策记录和历史档案。

## Architectural impact

- 新增文档治理控制面，不改变交易、研究或数据运行时。
- `verify_all.py` 增加文档门禁。
- 仓库新增 repo-scoped Codex Skill。
- 不改变 Python 分层依赖、数据库 schema 或生产进程。

## Decision trace

| 验收项 | 设计决策 | 交付 | 验证 |
|---|---|---|---|
| AC-1/AC-3 | 单入口与权威链 | AGENTS、docs/README、PLANS | check_docs |
| AC-2 | catalog 为专题状态真相 | catalog、生成 INDEX | 目录覆盖测试 |
| AC-4 | 文档分责 | document-governance、PLANS | 人工审查+链接门禁 |
| AC-5 | 机械约束 | check_docs 接 verify_all | 非零失败测试 |
| AC-6 | Skill 只编排流程 | `.agents/skills/ghq-doc-governance` | quick_validate |
| AC-7 | 渐进迁移 | legacy 标记、历史正文不动 | git diff+全验收 |

## Implementation slices

1. 建立入口、权威顺序和计划模板。
2. 对全部存量专题做目录级分类。
3. 生成可读索引并建立文档门禁测试。
4. 接入一键验收。
5. 创建并验证仓库 Skill。
6. 全量验收后关闭专题并记录实际证据。

## Rollback

所有变化均为仓库文件；不涉及数据库写入。按文件组撤销即可，历史专题路径保持不变。

## Closure

2026-07-24 已完成：

- 37 个专题目录被 catalog 唯一覆盖，当前 active 只保留真实在办项；
- `docs/INDEX.md` 可重复生成，`scripts/check_docs.py` 0 告警；
- 文档治理单元测试 3 项通过；
- repo Skill 经官方 `quick_validate.py` 验证通过；
- `scripts/verify_all.py` 的 ruff、doc-governance、pytest、frontend-fresh、data-quality 全绿；
- 历史专题正文未移动、未删除，生产数据库未因本次治理发生写入。
