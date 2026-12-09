---
id: PLAN-1209-CALENDAR-RUNTIME-RESILIENCE
type: plan
status: implemented
authority: decision-record
design: ADR-1209-CALENDAR-RUNTIME-RESILIENCE
created: 2026-12-09
reviewed: 2026-12-09
---

# 交易所日历无 Token 多源兜底与运行态断电韧性执行计划

## Goal

解除年度交易日历同步对失效 `TUSHARE_TOKEN` 的单点依赖，将生产库 `trade_calendar` 前瞻覆盖推进至 `2027-12-31` 并纳入数据质量门禁，同时修复 `shadow_runtime.json` 在 Windows 异常掉电下的全零损坏与读取脆弱性。

## Current state

- `data/market.duckdb.trade_calendar` 截止 `2026-12-31`（剩 22 天），`scripts/sync_trade_calendar.py` 因本机 `TUSHARE_TOKEN` 失效直接报错退出。
- `auto_trade.py` 与 `shadow_cmd.py` 在 `trade_calendar` 非空时不合并更新的 `bars` 日期。
- `data/shadow_runtime.json` 实测为 160 字节全 `\x00`，`scripts/shadow_tuesday.py` 原子替换前未 `os.fsync`，`shadow_cmd.py` 未捕获 `UnicodeDecodeError` 且不清理坏文件。

## Architectural impact

- 受影响层/子域：`domain/trade/services/trading_calendar.py`、`infrastructure/persistence/{shadow_runtime_store,trade_calendar_sync,market_data_store,data_quality}.py`、`interfaces/cli/{auto_trade.py,commands/shadow_cmd.py}`、`scripts/{sync_trade_calendar,shadow_tuesday}.py`。
- 依赖方向是否变化：不变；`src/` 仍保持零 `tushare` / `akshare` 导入。
- Protocol / schema / 状态机是否变化：无表结构变更；`MarketDataStore.save_trade_calendar` 向后兼容支持逐行 `source` 并升级为单事务 `executemany`。
- 失败语义、迁移和回滚：见 [设计文档](2026-12-09-calendar-runtime-resilience-design.md)。

## Decision trace

| 验收项 | 设计决策 | 实现位置 | 验证 |
|---|---|---|---|
| AC-1 | D-1, D-2 | `trade_calendar_sync.py`, `scripts/sync_trade_calendar.py` | `test_trade_calendar_sync.py` + 生产库实跑入库 |
| AC-2 | D-1, D-2 | `market_data_store.py`, `trade_calendar_sync.py`, `data_quality.py` | `test_trade_calendar_sync.py`, `test_data_quality.py` |
| AC-3 | D-3 | `trading_calendar.py`, `auto_trade.py`, `shadow_cmd.py` | `test_trade_calendar_sync.py`, `test_shadow_cmd.py` |
| AC-4 | D-4 | `shadow_runtime_store.py`, `scripts/shadow_tuesday.py`, `shadow_cmd.py` | `test_shadow_runtime_store.py`, `test_shadow_tuesday.py`, `test_shadow_cmd.py` |

## Implementation slices

1. **Slice 1：`shadow_runtime` 崩溃安全写入与自愈读取**
   - 新建 `shadow_runtime_store.py` 实现 `flush + os.fsync + os.replace` 与字节级抗损自愈读取，接入 `scripts/shadow_tuesday.py` 与 `shadow_cmd.py`。
2. **Slice 2：交易日历多源兜底、2027 法定休市续接与边界联合**
   - 扩展 `TradingCalendar.extend_with_bar_dates` 并接入 `auto_trade.py` / `shadow_cmd.py`；实现 `trade_calendar_sync.py`、`MarketDataStore.save_trade_calendar` 事务批量写、`data_quality.py` 日历前瞻余量门禁及 `scripts/sync_trade_calendar.py` 三源装配。
3. **Slice 3：生产库 2027 日历同步、坏文件自愈与全量门禁归档**
   - 实跑 `sync_trade_calendar.py` 更新生产库并验证坏状态文件自愈，完成专题文档归档与 `verify_all.py --offline --frontend` 验收。

## Verification

- 单元测试：`test_shadow_runtime_store.py`、`test_trade_calendar_sync.py`、`test_shadow_cmd.py`、`test_shadow_tuesday.py`、`test_data_quality.py`、`test_layer_purity.py`。
- 生产实证：`python -s scripts/sync_trade_calendar.py` 与 `check_trade_calendar_horizon` 检查。
- 全量门禁：`python -s scripts/verify_all.py --offline --frontend`。

## Rollback

Git 回退提交即可恢复代码；如需将 `trade_calendar` 回退为纯在线源区间，运行 `python scripts/sync_trade_calendar.py --no-statutory-supplement --allow-shrink`。

## Closure

2026-12-09 全部切片实施并验收通过：

- **实际交付与生产实证**：
  1. **新浪源与上交所全史交叉验证**：实测 `akshare.tool_trade_date_hist_sina` 在 `2015-01-01 ~ 2026-12-31`（4,383 个日历日、2,916 个开市日）与原库 `tushare_sse` 差异为 **0**。
  2. **生产库无 Token 同步成功**：执行 `scripts/sync_trade_calendar.py` 自动捕获并跳过本机失效 `TUSHARE_TOKEN`（`您的token不对`），入库 `2015-01-01 ~ 2027-12-31` 共 **4,748** 天（开市 **3,159** 天：`akshare_sina` 4,383 天 / 2,916 开市 + 国办发明电〔2026〕10号 `gov_cn_2027` 365 天 / 243 开市）；`trade_calendar 前瞻余量` 门禁实测 `PASS`（已知至 `2027-12-31`，前瞻 `387` 天）。
  3. **断电脏文件自愈与防复发**：生产环境 `data/shadow_runtime.json`（160 字节全 `\x00`）经 `_load_runtime_status` 精确识别 `nul_bytes` 并自动清理，`os.fsync` 先于 `os.replace` 的顺序不变量已由 spy 单测钉死。
- **偏差与回滚**：无计划偏离；`market.duckdb` 仅更新 `trade_calendar` 表，不影响行情与特征表。
