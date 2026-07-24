---
id: SPEC-DOC-001
type: spec
status: implemented
authority: decision-record
created: 2026-07-24
reviewed: 2026-07-24
supersedes: []
code_anchors:
  - scripts/check_docs.py
  - scripts/build_docs_index.py
---

# Codex 文档与架构知识治理 SPEC

## 问题

项目已有 135 份 Markdown/HTML 文档、36 个 `docs/feat` 专题。文档保留了大量有价值的决策，
但缺少统一权威级别和生命周期：

- 旧 plan 仍要求 Claude Superpowers，容易污染当前 Codex 工作流；
- design/plan/report 的状态文本停留在历史时点；
- 人类不可能逐份阅读，Agent 也可能随机命中过时文档；
- 实施计划偏向逐文件编码步骤，需求与架构决策不可追溯；
- `AGENTS.md` 未进入版本控制，当前规范无法随仓库共享；
- 手工 system map、代码地图和数字快照会随代码演进老化。

## 目标

1. 建立人类与 Codex 的单一文档入口和权威顺序。
2. 为全部专题建立机器可读状态目录。
3. 分离 SPEC、Design/ADR、Plan、Report 的职责。
4. 让漏登记、状态冲突、入口断链和索引漂移进入自动验收。
5. 将重复治理流程封装为仓库级 Codex Skill，但不复制项目事实。
6. 不破坏历史证据，不要求一次性重写全部旧文档。

## 非目标

- 本批不逐份改写 125 份历史专题文件。
- 本批不删除任何历史文档或生产数据。
- 本批不把本仓库 Skill 发布成跨团队 Plugin。
- 本批不自动生成完整代码架构图；人工 `codebase-map.md` 仍是导航而非真相。

## 不变量

- 代码、测试、schema 和可执行证据高于叙述性文档。
- `AGENTS.md` 只保留仓库级必须遵守的短指令和路由。
- 项目事实留在仓库；Skill 只保存流程。
- archived/superseded 文档可搜索但不能直接指导当前实现。
- 文档清理不得触发生产数据删除。

## 验收标准

| ID | 验收项 |
|---|---|
| AC-1 | `AGENTS.md` 进入 Git，并路由到文档入口、catalog 和计划模板 |
| AC-2 | 全部专题目录被 catalog 唯一覆盖并具有合法状态/authority/入口 |
| AC-3 | 人类可从一个入口看到当前规范、活跃专题和历史专题 |
| AC-4 | SPEC、Design、Plan 的职责和最低内容被规范化 |
| AC-5 | 文档治理检查进入 `verify_all.py`，错误退出非零 |
| AC-6 | 仓库级治理 Skill 可被 Codex 发现并通过官方 validator |
| AC-7 | 不移动或删除历史正文，现有代码/数据验收保持全绿 |
