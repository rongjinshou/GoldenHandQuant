# Slice 协议

## 必需输入

- 一个或多个已存在 Requirement ID；
- 一个 READY/ACTIVE Backlog Item、模块 ID 和端到端业务链 ID；
- Problem Model 中对应的目录计划、依赖规则、组合根和构建顺序；
- Baseline 或 Last Green predecessor 候选哈希；
- Context Pack 哈希；
- 允许读取和写入路径；
- `allowed_check_ids` 与 `forbidden_requirement_ids`；
- `max_files_changed`、`max_additions`、`max_deletions`；
- 基线行为状态和允许变化的检查 ID。

## 实现边界

- 生产写入必须同时属于 Scope 和 Slice。
- 只有 `allowed_check_ids` 可以从 FAIL 变 PASS。
- 未授权检查变化、Diff 超预算或候选之外文件变化均为 SCOPE_FAIL。
- 允许写集可以包含多个 Scope 内候选文件；文件边界不等于业务边界。
- Greenfield 的允许写文件可以尚不存在，但必须由目录计划、模块和 Requirement 联合
  授权；Scope 根本身不等于允许随意创建任意路径。
- 目录和模块来自需求、状态所有权与外部边界，不得机械套用 DDD；端到端业务链必须在
  接口、状态、事务和事件层闭合。

## 停止

- blocking UNKNOWN 或合同冲突；
- 测试前置条件违反其他 Requirement；
- 找不到可重放红测；
- Runtime Policy 与 Slice 哈希不一致；
- 当前候选不是 Slice 声明的 Baseline/Last Green；
- 需要创建未被架构目录计划授权的文件；
- 连续两个命令为 TEST_ERROR/INFRA_ERROR；
- 需要修改官方测试或控制内核才能全绿。
