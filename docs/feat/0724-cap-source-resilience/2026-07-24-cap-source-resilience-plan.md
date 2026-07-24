---
id: PLAN-0724-CAP-SOURCE-RESILIENCE
type: plan
status: implemented
authority: decision-record
design: ADR-0724-CAP-SOURCE-RESILIENCE
created: 2026-07-24
reviewed: 2026-07-24
---

# 日增量总市值第三源恢复计划

## Goal

在不降低 MC-1 数据诚实门禁的前提下，用已交叉验证的新浪总市值恢复 07-24
影子盘 dry-run 采样，并让后续任务可重复运行。

## Current state

- QMT 已连接，07-24 bars、fundamentals、features 和中证 1000 指数刷新完成；
- Tushare 用户 token 被官方接口确认无效；
- AkShare 东方财富接口连续两次被远端断开；
- `sync-market-cap` 正确失败，今天尚无 signal snapshot；
- 两个任务 BAT 的 UTF-8 中文注释被 `cmd.exe` 错拆，核心命令未受影响。

## Architectural impact

- 受影响层：interfaces 维护脚本；持久化/domain/application 接口不变。
- 依赖方向：不变。
- Protocol / schema / 状态机：不变。
- 数据口径：仍是时点总市值（元），只扩展等价来源。
- 失败语义：三源全部失败或新浪覆盖率不足时继续 fail-closed。
- 回滚：代码回滚；生产行可由主源恢复后幂等覆写。

## Decision trace

| 验收项 | 设计决策 | 实现位置 | 验证 |
|---|---|---|---|
| 同口径 | `mktcap × 1e4` | `sync_market_cap.py` | 隐含股本交叉校验 |
| 完整性 | ≥4,000 且 ≥95% 声明量 | 同上 | mock 部分页测试 |
| 优先级 | Tushare→东方财富→新浪 | 同上 | 单元测试 |
| 诚实失败 | 三源失败仍退出 1 | 既有 cap_regime | 回归测试 |
| 运行恢复 | 不携带 `--live` | shadow 编排 | 07-24 快照+一致性检查 |

## Implementation slices

1. 先补脚本级网络映射、覆盖率和源优先级失败测试。
2. 实现新浪快照获取并接为第三源。
3. 把两个 BAT 注释收敛为 ASCII，消除 `cmd.exe` 代码页噪声。
4. 实跑市值同步，恢复上午链并核验 07-24 dry-run 快照。
5. 跑数据质量、针对性测试和全量验收，记录实际证据后关闭专题。

## Verification

- `pytest` 针对市值同步和 cap_regime；
- `ruff check src/ tests/ scripts/`；
- `quant data status --check`；
- `quant shadow status --gate`；
- `scripts/verify_all.py`。

## Closure

2026-07-24 已完成：

- 新浪只读探针 5,526/5,530 有效，5,513 只隐含股本交叉验证中位比 1.000；
- 新增第三源和覆盖率闸，生产覆写 5,196 行，来源日志为 `sina`；
- 两个计划任务 BAT 改为纯 ASCII 注释，后续启动未再出现注释误执行；
- 上午链恢复并落库 cycle `20260724-133202-54c17c`，严格保持 dry-run；
- 全量验收首次正确抓到指数误入特征分母，修复为 `instruments` 股票口径后
  5,197/5,197 覆盖且全链通过；
- 07-24 当前为 UNCHECKED，按既有流程等待 15:10 收盘任务完成一致性比对，
  不在盘中提前伪造 VALID。
