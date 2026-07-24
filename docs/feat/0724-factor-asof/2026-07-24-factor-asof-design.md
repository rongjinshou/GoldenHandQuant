---
id: ADR-0724-FACTOR-ASOF
type: design
status: implemented
authority: decision-record
spec: SPEC-0724-FACTOR-ASOF
created: 2026-07-24
reviewed: 2026-07-24
supersedes: []
code_anchors:
  - src/infrastructure/persistence/market_data_store.py
---

# 因子面板基本面 as-of T-1 设计

## Boundary and ownership

口径由 infrastructure 的 `MarketDataStore.load_feature_join_df` 统一拥有。application
继续只编排 chunk 和构造 `FactorPanel`，domain 因子引擎只消费已经时点诚实的列，
依赖方向不变。

## Data flow

```text
stock_features f(date=T)
  → ASOF JOIN fundamental_snapshots fs
       partition: symbol + source
       inequality: f.date > fs.date
       winner: 最大 fs.date
  → FactorPanel(date=T, fundamental_date<T, ...)
  → forward return T→T+1
```

采用 DuckDB 原生 `ASOF JOIN`，而不是相关子查询。生产只读实测
2021～2025 年 5,435,288 行连接约 0.47 秒；ASOF JOIN 明确表达“按 symbol 找最近历史值”，
也避免逐行相关子查询的潜在退化。

## Failure semantics

- 没有历史基本面的特征行按 INNER ASOF JOIN 丢弃，与旧 INNER JOIN 语义一致；
- 不允许同日回退；严格 `>` 是业务红线；
- source 仍作为相等分区条件，禁止跨来源混用；
- 查询异常直接抛出，不降级回同日连接。

## Schema, migration, and rollback

不改表结构、不改存量行。`fundamental_date` 只是查询结果新增的审计列。
判决重跑向 `factor_verdicts` 追加新 run_id；回滚代码即可恢复旧查询，历史新旧 run
均保留用于审计。

## Observability

- 单元测试直接断言 `fundamental_date` 与字段值；
- 生产只读审计统计 lag 的 min/max/median；
- verdict 报告记录新旧 run_id、指标差异与 PASS/FAIL 是否变化。

## Rejected alternatives

- `fs.date = f.date - INTERVAL 1 DAY`：周末、节假日和缺口会误丢数据。
- `fs.date <= f.date`：仍允许 T 日前视，不能解决问题。
- 应用层逐日查 registry：会放弃列式性能并复制时点逻辑。
- 同时拆分上帝仓储：扩大语义修复 diff，降低 golden 对比可信度，另行治理。

## Verification mapping

| 验收项 | 验证 |
|---|---|
| AC-1～AC-3 | `test_market_data_store.py` 的最小 DuckDB fixture |
| AC-4 | 生产只读 lag/行数/耗时审计 |
| AC-5 | 标准 P0 factor-test 重跑与 SQL 差异报告 |
| AC-6 | `scripts/verify_all.py` |
