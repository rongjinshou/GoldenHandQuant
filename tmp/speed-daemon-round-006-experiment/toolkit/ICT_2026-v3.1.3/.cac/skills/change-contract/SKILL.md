---
name: change-contract
description: Correct an evidence-backed mistake or handle an explicit organizer clarification in a public API, protocol, schema, error model, state invariant, or cross-module interface. This is an exception path, not a normal contest phase. Do not use to redesign a stable requirement or weaken a contract because an implementation or derived test fails.
---

# 纠偏公共合同（异常路径）

比赛题面通常在开赛后保持稳定。本 Skill 只处理公开证据录入错误、遗漏、内部矛盾，
或主办方明确发布的澄清；正常切片循环不得反复“变更需求”。

1. 定位变更来源、Requirement、生产者、消费者、序列化边界和所有测试。
2. 按 [contract-change-protocol.md](references/contract-change-protocol.md) 判断兼容性、
   证据类型和是否需要人类授权。
3. 先新增/修订版本化合同，再同步生产者、消费者和可信合同测试。
4. 对冲突测试标记 TEST_ERROR；禁止通过放宽合同或修改 Oracle 凑绿。
5. 运行合同验证、消费者检查和 candidate 回归。
6. 记录旧/新合同哈希、迁移方式和残余 UNKNOWN。

SPEC 变化、blocking UNKNOWN 关闭和冲突裁决必须有人类证据；Agent 不得自行批准。
