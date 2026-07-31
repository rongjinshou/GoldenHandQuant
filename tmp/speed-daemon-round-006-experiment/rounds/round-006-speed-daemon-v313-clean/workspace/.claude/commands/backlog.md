---
description: 根据公开得分价值、可信度、成本和风险建立可迭代 Slice Backlog。
---

以 navigator 身份生成 `workbench/slice-backlog.json`。每项必须绑定 Requirement、
端到端业务链、涉及模块、验收检查、依赖、风险和优先级依据。没有公开分值时将价值
证据标为 UNKNOWN，不能伪造权重。

运行：

`python ./.claude/kernel/scripts/validate_artifact.py --kind slice-backlog --file workbench/slice-backlog.json --gate-ready`

每轮只激活一个 READY/ACTIVE Item；是否进入下一项由 Last Green 与净增益决定。
