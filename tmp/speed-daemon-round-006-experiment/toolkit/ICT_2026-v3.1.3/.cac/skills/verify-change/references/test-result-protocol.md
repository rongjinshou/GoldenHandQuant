# 测试结果协议

| 分类 | 含义 | 后续 |
|---|---|---|
| PASS | Oracle、环境和候选行为均满足 | 保留证据 |
| SUT_FAIL | 合法输入和可信 Oracle 下候选不符合合同 | 生成 Finding |
| TEST_ERROR | 测试代码、前置条件、Oracle 或解析器有错/冲突 | 停止生产修改 |
| INFRA_ERROR | 解释器、端口、依赖、权限、超时或进程清理失败 | 修复环境后重跑 |
| SCOPE_FAIL | 读写、Diff 或行为变化越出 Slice | 回退越权变化 |
| UNKNOWN | 证据缺失或无法唯一分类 | NO-GO，补证据 |

派生结果必须包含 Requirement、候选哈希、测试哈希、最小输入、Oracle 来源、实际输出、
重放检查 ID 和 fresh-process 证据。关键派生检查还必须由 Harness 另起进程运行注册的
负对照，并观察到预期失败；测试 JSON 自报“已做敏感性检查”不算证据。不得由退出码
单独推断 TEST_ERROR 与 SUT_FAIL。
