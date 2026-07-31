---
description: 在内核七步完成后，以真实 OpenCode/Claude Code 做第八步外部演练。
---

只在套件版本升级或正式赛前使用，不在普通 Slice 中重复。

准备不含 Judge、隐藏测试、参考实现或生产源码的干净公开工作区。优先运行 OpenCode；
若产生有证据的 INFRA_ERROR 或无法承载当前流程，再运行 Claude Code。保存两个 attempt，
不得用备用结果覆盖主工具失败。

外层重跑公开和派生检查、检查 Diff/保护路径/意外文件，并填写
`workbench/artifacts/codeagent-rehearsal.json`。最后执行：

`python ./.claude/kernel/scripts/validate_artifact.py --kind codeagent-rehearsal --file workbench/artifacts/codeagent-rehearsal.json`

详细输入、停止条件和分类见 `workflows/真实CodeAgent验证.md`。CodeAgent 自报不是 Gate
证据，本命令不冻结或提交候选。
