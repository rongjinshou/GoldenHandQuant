---
description: 运行注册检查并生成分型验证报告。
---

使用 `verify-change`，按阶段运行：

`python ./.claude/kernel/harness/harness.py run --level focused`

实现结束后先生成相对 Baseline/Last Green 源码快照的多文件 Slice Evaluation：

`python ./.claude/kernel/scripts/evaluate_slice.py`

再运行：

`python ./.claude/kernel/harness/harness.py run --level candidate`

任何 TEST_ERROR、INFRA_ERROR、SUT_FAIL、SCOPE_FAIL 或 UNKNOWN 都不能解释为
PASS。candidate 报告缺少 Slice Evaluation 时会 fail-closed。
