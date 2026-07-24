---
id: PLAN-0724-FACTOR-ASOF
type: plan
status: implemented
authority: decision-record
spec: SPEC-0724-FACTOR-ASOF
design: ADR-0724-FACTOR-ASOF
created: 2026-07-24
reviewed: 2026-07-24
---

# 因子面板基本面 as-of T-1 实施计划

## Goal

消除 factor-test 面板的一天基本面前视，并用生产窗口重判记录影响。

## Current state

同日 INNER JOIN 位于 `market_data_store.py::load_feature_join_df`。生产只读审计显示，
若改为严格历史 ASOF，2021～2025 年可连接 5,435,288 行，日历 lag 中位数 1 天。

## Architectural impact

- 受影响层：infrastructure 查询语义；application/domain 接口不变。
- 依赖方向：不变。
- Protocol / schema / 状态机：均不变；查询结果增加审计列。
- 失败语义：无历史快照继续丢弃，禁止降级同日。
- 数据迁移：无；factor verdict 仅追加新 run。

## Decision trace

| 验收项 | 设计决策 | 实现位置 | 验证 |
|---|---|---|---|
| AC-1～3 | 严格历史 INNER ASOF | `load_feature_join_df` | fixture 测试 |
| AC-4 | DuckDB 原生 ASOF | 同上 | 生产只读审计 |
| AC-5 | 标准 P0 重跑 | factor-test CLI | 新旧 run 对比 |
| AC-6 | 治理闭环 | catalog/ledger/log | 全量验收 |

## Implementation slices

1. 先写同日泄漏、缺口回退和无历史行的失败测试。
2. 把等值 JOIN 改为严格历史 ASOF JOIN，输出 `fundamental_date`。
3. 跑持久化与 factor-test 针对性测试。
4. 在无 data refresh 写锁时重跑标准 P0 判决并生成差异报告。
5. 关闭专题、核销 C1-b、记录决策并跑全量验收。

## Verification

- `pytest tests/infrastructure/persistence/test_market_data_store.py`
- factor-test CLI 标准 P0 窗口
- 生产 SQL lag 审计
- `scripts/verify_all.py`

## Rollback

无 schema 和存量数据迁移。回滚查询代码即可；新增 verdict run 不删除，作为错误口径修复证据保留。

## Closure

2026-07-24 已完成：

- `load_feature_join_df` 改为 DuckDB 严格历史 `ASOF JOIN`，连接条件为
  `f.date > fs.date`，输出 `fundamental_date`；
- 30 个 `MarketDataStore` 测试通过，其中新增测试覆盖 T-1 优先、跨日历缺口回退和
  只有同日快照时丢弃三种边界；factor-test 相关 170 个测试通过；
- 生产窗口审计得到 5,435,288 行，`fundamental_date >= date` 违规 0 行，
  日历 lag 最小/中位/最大为 1/1/69 天，查询耗时约 0.42 秒；
- 标准 P0 从旧 run `20260712-231229` 重判为新 run `20260724-123430`，
  5 个因子仍为 0/5 PASS，无判决翻转；
- F01 受直接影响最大：IC `0.02122 → 0.02081`、IR
  `0.10971 → 0.10784`、多空收益 `21.83% → 23.53%`、OOS 多空收益
  `39.24% → 42.49%`，仍因 IR 未过闸而 FAIL；F02～F05 结论不变，
  仅市值中性化相关的 OOS 尾数有微小漂移；
- `scripts/verify_all.py` 的 ruff、文档治理、全量 pytest、前端新鲜度和数据质量门禁全绿。

本次无 schema 或生产基础数据迁移；只向 `factor_verdicts` 追加新 run，未删除旧判决。
