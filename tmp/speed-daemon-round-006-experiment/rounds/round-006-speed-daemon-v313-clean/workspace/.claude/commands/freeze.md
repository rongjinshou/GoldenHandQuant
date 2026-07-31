---
description: 在 Gate 通过后冻结候选哈希和所有证据绑定。
---

人类决定冻结当前候选时运行：

`python ./.claude/kernel/harness/harness.py freeze --report workbench/runs/latest-verification-report.json`

冻结不会提交，只生成不可变 Candidate Manifest。它显式绑定当前 Problem Model、
Backlog、活动切片、Slice Evaluation 和 predecessor 候选。
