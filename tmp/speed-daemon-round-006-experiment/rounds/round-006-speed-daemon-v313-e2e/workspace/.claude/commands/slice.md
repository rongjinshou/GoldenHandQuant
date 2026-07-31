---
description: 从 Slice Backlog 生成并激活一个跨模块纵向切片。
---

从一个 READY/ACTIVE Backlog Item 生成 `workbench/active/context-pack.json` 和
`workbench/active/slice.json`。允许写集可以包含实现该端到端链所必需的多个候选
文件；Greenfield 下这些文件可以尚不存在。每个路径必须同时位于 Scope，并由 Problem
Model 的目录计划、所选模块和 Requirement 授权，且总 Diff 受预算约束。分别验证后执行：

`python ./.claude/kernel/scripts/activate_phase.py --role integrator`

激活会验证 Baseline、Problem Model、Backlog、业务链、模块和 predecessor Last
Green。激活通过后 Integrator 才能创建对应目录/文件；激活失败不得写生产代码，也不得
在红色候选上继续下一切片。
