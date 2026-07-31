---
description: 建立受控能力、仓库、环境和范围基线。
---

以 navigator 身份执行。运行：

`python ./.claude/kernel/scripts/discover.py`

由人类填写 `workbench/bootstrap-request.json` 后运行：

`python ./.claude/kernel/scripts/bootstrap_workbench.py`

空项目使用 `project_mode=GREENFIELD`。`candidate_roots` 是未来生产代码的授权命名空间，
可以指向尚不存在的目录；Bootstrap 不会要求先手工创建目录或占位文件。

这一步只建立受控工作台。随后必须先运行 `/baseline`，再完成 `/contract`、
`/model` 和 `/backlog`；发现题目身份、入口、活动 layout 或 Participant 清单不匹配
时停止。不要写生产代码。
