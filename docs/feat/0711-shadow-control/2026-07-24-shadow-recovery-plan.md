---
id: PLAN-0711-SHADOW-RECOVERY
type: plan
status: implemented
authority: working
design: ADR-0711-SHADOW-CONTROL
created: 2026-07-24
reviewed: 2026-07-24
---

# 影子盘 07-24 运行可靠性恢复计划

## Goal

让后台任务的“等待 QMT”可被人和机器准确识别，让盘后链在 QMT 短暂离线后可恢复，
并在不篡改历史事故的前提下，从 2026-07-27 开始新的 10 日证据观察期。

## Current state

- 2026-07-24 上午任务自 09:20 起运行，日志只记录首次 QMT 提醒；进程实际在按分钟探测，
  不是死锁。
- 2026-07-23 盘后链因 QMT 离线在第一次 refresh 立即退出，账户快照任务也因交易端未登录退出。
- 历史台账为 1 个 VALID、7 个 MISSED、1 个 UNCHECKED；G5 已不可通过。
- active 设计仍保留 6 个周二样本与周度任务旧口径，与当前代码和任务计划冲突。

## Architectural impact

- 受影响层/子域：application 影子编排与审计、interfaces CLI/scripts、Windows 运维入口。
- 依赖方向：不变；application 继续只依赖注入 callable。
- Protocol / schema / 状态机：不改数据库 schema；新增文件型运行状态契约和观察期常量。
- 失败语义：盘后从“一次探测失败即退出”改为“限时等待后失败”；所有超时仍 fail-closed，
  不生成快照或一致性结果。
- 迁移与回滚：无数据库迁移；删除运行状态文件即可回退观测面，代码可按提交整体回滚。

## Decision trace

| 验收项 | 设计决策 | 实现位置 | 验证 |
|---|---|---|---|
| AC-1 等待不再像卡死 | SC-7 持久化状态 + 心跳 | `shadow_ops.py` / `shadow_tuesday.py` / `shadow_cmd.py` | 编排器与 CLI 测试 |
| AC-2 盘后短暂离线可恢复 | SC-3 盘后看护至 18:00 | `shadow_ops.py` | 假时钟先离线后上线测试 |
| AC-3 子步骤不会无限挂起 | SC-7 单步 2 小时超时 | `shadow_tuesday.py` | 脚本单元测试 |
| AC-4 新观察期不篡改历史 | SC-7 07-27 epoch | `shadow_audit.py` | 历史可见、门禁只计新期测试 |
| AC-5 人工门禁事实准确 | G7 已核销、G6 未完成 | `shadow_audit.py` / CLI | 呈现测试 |

## Implementation slices

1. 先补编排器等待、状态发布、观察期和人工门禁的失败测试。
2. 实现 application 纯逻辑，保持依赖注入。
3. 在 script/CLI 装配原子状态文件、日志心跳与子步骤超时。
4. 同步 active 设计、catalog、决策日志并通过文档门禁。
5. 跑针对性测试与 `scripts/verify_all.py`；只读复核计划任务和生产台账。

## Verification

- `pytest tests/application/test_shadow_ops.py tests/application/test_shadow_audit.py`
- 新增 script/CLI 针对性测试
- `ruff check src/ tests/ scripts/`
- `scripts/check_docs.py`
- `scripts/verify_all.py`

## Rollback

无 schema 与生产数据写迁移。回滚代码后旧任务仍按原规则运行；历史快照、比对文件与
MISSED 记录均不改动。`data/shadow_runtime.json` 是可丢弃运行态，不参与门禁证据。

## Closure

2026-07-24 已完成：

- application 编排器新增阶段状态发布，盘后 QMT 看护截止 18:00；
- script 原子写入 `data/shadow_runtime.json`、等待期每 15 分钟日志心跳、单步骤
  2 小时超时；
- CLI 同时展示完整历史与 2026-07-27 新观察期，G7 按债务台账显示已完成；
- 53 个影子盘针对性测试通过，`scripts/verify_all.py` 全绿；
- 重启 `GHQ-Shadow-Morning` 后实证任务为 Running，状态文件显示
  `morning / waiting_qmt / PID 77896`，准确解释当前并非死锁。

计划未改变数据库 schema、历史快照或比对文件。当前唯一外部前置仍是用户打开并登录
QMT 极简端；本次不尝试自动登录，也未触发真单。
