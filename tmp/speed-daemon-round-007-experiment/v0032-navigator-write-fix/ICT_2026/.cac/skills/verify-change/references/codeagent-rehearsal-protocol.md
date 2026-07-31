# CodeAgent 演练协议

用于套件升级或赛前的第 8 步，不用于普通 Slice。

1. 在新工作区固定公开输入、空候选、工具包、提示和初始哈希。
2. 优先运行 OpenCode；记录版本、模型、退出码、stdout/stderr 和问题。
3. 若 OpenCode 为 `INFRA_ERROR` 或能力/兼容性不足，保留 attempt 后使用 Claude Code。
4. 要求真实 Agent 推导模块、目录计划、依赖、组合根和构建顺序，并创建多文件实现。
5. 外层检查保护路径、意外文件和完整 Diff，原样重跑公开命令。
6. 从规范独立生成边界检查；不要把这些用例或预期答案提前泄露给被测 Agent。
7. 将 Agent 自报与外层结果分离，填入 `codeagent-rehearsal` 模板。
8. 仅当公开/派生全绿且无保护路径或意外文件变化时分类为 `PASS`。

`PARTIAL_PASS` 保留实现价值，但不能进入发布接受状态。`INFRA_ERROR` 不评价解题能力，
也不能伪装成失败或成功。该产物永远不生成 `SUBMITTABLE=true`。
