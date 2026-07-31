---
description: 首次将稳定题面编译为可验证合同；后续修改仅限公开证据纠偏。
---

以 navigator 身份首次生成 `workbench/contract.json`，然后运行：

`python ./.claude/kernel/scripts/validate_artifact.py --kind contract --file workbench/contract.json`

不得把 INFERRED 或 UNKNOWN 改写成 SPEC。合同冲突和 blocking UNKNOWN 未解决时停止。
开赛后的正常循环不含“需求变更”；只有录入错误、遗漏、内部冲突或主办方公开澄清，
才使用 `change-contract` 进入纠偏路径。
