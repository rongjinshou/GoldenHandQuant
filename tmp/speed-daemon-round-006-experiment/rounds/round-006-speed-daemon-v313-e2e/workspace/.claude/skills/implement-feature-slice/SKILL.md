---
name: implement-feature-slice
description: Implement one bounded vertical business, protocol, or integration slice in a greenfield, existing, or hybrid project from a validated Contract, architectural Problem Model, Backlog item, and Context Pack. Use when an active Slice must create planned directories/files or coordinate changes across authorized candidate files with known Requirement, module, and business-chain IDs, registered verification commands, a predecessor Baseline/Last Green, and an explicit diff budget. Do not use for architecture exploration, contract conflicts, test-only work, unplanned paths, unbounded refactors, or missing Runtime Policy.
---

# 实现功能切片

1. 读取活动 Context Pack、Slice、合同条目、Problem Model 中的项目模式、模块、目录
   计划、依赖规则、组合根、构建顺序、业务链和 Integrator Role。
2. 运行注册的基线检查，确认失败属于 SUT_FAIL；遇到 TEST_ERROR、INFRA_ERROR 或合同
   冲突立即停止。
3. 核对 Requirement、模块、允许写集、禁止 Requirement、最大文件数和增删行预算。
   每个新路径必须被目录计划授权并与本 Slice 的模块及 Requirement 相交。
4. 只实现使当前验收通过的最小纵向行为；Greenfield 可创建授权目录和文件，可协调修改
   多个候选文件，但必须覆盖业务链上的接口、状态和事务影响。禁止提前铺满工程、整文件
   重写、顺手重构和修复未授权用例。
5. 运行 focused 检查，再运行 Slice 行为差分和 Diff Gate。
6. 生成 Slice Evaluation，输出 predecessor/当前候选哈希、实际检查 ID、修改范围和
   未解决风险；不得宣布提交。

空项目目录推导与按片建文件规则见
[greenfield-build-protocol.md](references/greenfield-build-protocol.md)；字段和停止
条件见 [slice-protocol.md](references/slice-protocol.md)。只通过
`phase_exec.py --id <check-id>` 执行注册命令。
