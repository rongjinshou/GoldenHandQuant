---
description: 对当前候选运行确定性 Gate。
---

运行：

`python ./.claude/kernel/harness/harness.py gate --report workbench/runs/latest-verification-report.json`

Gate 同时绑定 Baseline、Problem Model、Slice Backlog、活动 Context/Slice 和 Slice
Evaluation。只有 `GATE_PASS SUBMITTABLE=true` 才是提交证据。通过后先用
`/checkpoint` 保存 Last Green；不得自行把公开全绿或 Agent 报告解释为可提交。
