---
id: ADR-0913-RUNNER-ASOF-GUARD
type: design
status: implemented
authority: decision-record
created: 2026-09-13
reviewed: 2026-09-13
code_anchors:
  - src/application/strategy_runner.py
  - src/application/live_signal_service.py
  - tests/application/test_strategy_runner_lookahead.py
---

# 共享截面决策核心：缺历史基本面时拒绝决策

## 范围与验收需求

修复共享 runner 的 T−1 边界，不变更策略参数、SQL factor-test、数据源、交易配置或生产数据。
已复现：整个 registry 无 ≤T−1 日期时返回 None，Builder 将 None 解释为 T，
当日收盘派生市值进入开盘决策。历史回测受影响程度尚未量化，不据此重判旧成绩。

| 验收项 | 必须满足的行为 |
|---|---|
| AC-1 | 有可执行行情窗口时，仅 T 日/未来日、空或缺失 registry 均显式拒绝决策；不得调用策略或 sizer |
| AC-2 | 数据故障不能产生买卖目标，包括有持仓、已触发止损的场景；实盘留 fault 快照 |
| AC-3 | 正常 T−1、向前回退 T−3、保留原日期的 today alias 均可用；实盘/回测非空目标一致 |
| AC-4 | 全部个股不足两根行情时正常预热；两日回测首日预热、次日可产生真实模拟成交 |
| AC-5 | 原始截面无任何行情/历史基本面交集时拒绝；有效截面经策略过滤为空时仍允许合法清仓 |

## 架构与取舍

- D-1：应用层 runner 负责可决策前提。收集 T−1/T Bar window 后，无任何可执行窗口直接返回空目标；
  否则要求存在 ≤T−1 基本面日期及非空原始截面。失败抛既有 DataHealthError，
  在策略、风控信号和仓位计算之前终止，沿用“数据故障周期不买不卖”的契约。
- D-2：不改变 domain Builder 的 None 默认值，避免破坏其他遗留调用方；runner 绝不将未知日期传入 Builder。
- D-3：LiveSignalService 捕获 runner 的 DataHealthError，覆盖旧快照为 fault 后重新抛出，
  由现有自动循环错误边界留痕。回测不吞此异常，不产出貌似完成的收益报告。
- D-4：alias_date 保留原历史行，所以继续按真实历史日期读取；只有当日行不能冒充已验证的历史别名。
- D-5：全局历史日期存在但原始截面完全缺失也是数据故障；策略过滤后的空池不属于此守卫。

依赖方向不变；无新增 Protocol、schema、网关或进程。拒绝将空列表送给 EqualWeightSizer，
因为它表示清仓；也不引入 risk-only 降级（会改变已有故障契约）。

## 兼容性、可观测性与回滚

正常首日预热保持无交易；有行情却缺历史的截断回测将明确失败，调用方应提供足够历史基本面。
故障消息含决策日/截止日；实盘快照标 fault、目标为空。修复测试夹具，明确提供 T−1，
不允许一致性测试靠双方同时读取 T 日获得通过。

不迁移、不回填、不删除任何数据。代码回滚需撤回本专题变更并重新运行回归；
回滚将恢复已知前视边界，不能作为开启实盘的依据。

非目标：部分股票缺行的覆盖率策略、历史日过旧阈值、实盘单根行情健康语义、日期别名来源追踪、
生产历史成绩审计、撤单终态、CLI 测试隔离与环境修复；后者分别安排后续工作。

## 验证

纯内存红测先行；覆盖两个 uses_bar_history 分支、正常/止损持仓、T−3 回退、合法清仓、
实盘 fault 留痕和首日预热。随后跑受影响应用/领域/模拟网关测试、ruff 和文档治理门禁。
全仓验收如受既有依赖或生产库隔离缺陷阻塞，单独披露，不以提高权限或跳过后宣称全绿。

交付证据与验收限制见 [执行计划 Closure](2026-09-13-runner-asof-guard-plan.md#closure)。
