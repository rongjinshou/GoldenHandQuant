---
id: SPEC-0724-FACTOR-ASOF
type: spec
status: implemented
authority: decision-record
created: 2026-07-24
reviewed: 2026-07-24
supersedes: []
code_anchors:
  - src/infrastructure/persistence/market_data_store.py
  - src/application/market_data_app.py
  - src/interfaces/cli/commands/factor_test.py
---

# 因子面板基本面 as-of T-1 规格

## Problem

`MarketDataStore.load_feature_join_df` 当前把 T 日技术特征与 T 日
`fundamental_snapshots` 等值连接。市值、PE、PB 等字段是 T 日收盘后才能确定的派生值，
却被用于预测 T→T+1 收益，形成一天前视。策略回测与影子盘已经统一为 T-1，
只有 factor-test 列式面板仍未统一。

## Scope

- factor-test 的 DB 列式路径和对象兼容路径共用的 `load_feature_join_df`；
- 基本面整行（名称、上市日、市值、估值、质量与成长字段）统一取严格早于特征日的最近快照；
- 在输出中保留 `fundamental_date`，便于测试和审计；
- 用标准 P0 窗口重跑判决，旧判决记录保留。

## Non-goals

- 不改基本面表 schema，不回填或重写生产数据；
- 不改技术特征、前向收益、评分阈值与 factor DSL；
- 不顺带拆分 `market_data_store.py`；
- 不改回测或实盘决策链。

## Invariants

1. 每个输出行必须满足 `fundamental_date < date`。
2. 多个历史快照存在时，必须选择严格早于特征日的最近一条。
3. 没有任何更早基本面快照的 `(symbol, date)` 不产出面板行，保持 INNER 语义。
4. 周末、节假日或数据缺口通过“最近可得日”自然回退，不用自然日减一天。
5. 旧 `factor_verdicts` 不删除；新结果以新 run_id 追加并记录口径。

## Acceptance criteria

- AC-1：构造 T-1/T 两条基本面时，T 日特征读取 T-1，不读取 T。
- AC-2：T-1 缺失但 T-2 存在时回退 T-2。
- AC-3：仅有 T 日基本面时不产出 T 日面板行。
- AC-4：生产窗口所有连接行均满足严格早于，且 ASOF 查询性能不显著退化。
- AC-5：标准 `P0 / 2021-01-01～2025-12-31 / split 2024-06-30` 重跑成功，
  新旧判决差异形成报告。
- AC-6：全量验收链通过，C1-b 从债务台账核销。
