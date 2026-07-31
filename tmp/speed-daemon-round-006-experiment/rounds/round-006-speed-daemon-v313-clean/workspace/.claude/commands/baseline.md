---
description: 在任何生产修改前运行官方公开基线并固定原始候选证据。
---

先按原样运行 task 级命令，并将报告单独保存：

`python ./.claude/kernel/harness/harness.py run --level task --output workbench/runs/latest-baseline-verification-report.json`

再固定 Baseline：

`python ./.claude/kernel/scripts/record_baseline.py`

Starter 的公开失败属于可接受的 `SUT_FAIL` 基线，不得误报成 Harness 故障；出现
TEST_ERROR、INFRA_ERROR、UNKNOWN 或候选漂移时不得建立 Baseline。

Greenfield 候选根和文件可以尚不存在。此时 Baseline 固定确定性的空源码树与真实公开
命令结果，后续新增文件相对该空快照计算，不需要先创建占位代码。
