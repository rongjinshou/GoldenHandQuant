---
description: Gate 通过后保存可供下一切片继承的 Last Green。
---

运行：

`python ./.claude/kernel/harness/harness.py checkpoint --report workbench/runs/latest-verification-report.json`

命令只在 candidate 报告、Slice Evaluation、全部治理哈希和 Gate 都有效时，归档
不可变报告、Gate 决策和源码快照，并写入 `workbench/candidates/last-green.json`。
下一切片必须把它作为 predecessor；红色候选不得成为下一轮起点。
