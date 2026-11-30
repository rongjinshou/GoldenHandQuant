---
id: PLAN-1130-STORAGE-SPLIT
type: plan
status: implemented
authority: decision-record
design: ADR-1130-STORAGE-SPLIT
created: 2026-11-30
reviewed: 2026-11-30
---

# 存储架构拆分执行计划

## Goal

将高频读写的投研实验结果（`factor_verdicts`、`backtest_runs`）与驾驶舱后台任务队列（`research_jobs`）从 `data/market.duckdb` 拆分至独立的 SQLite WAL 实验库 `data/research.db`，同时将 `MarketDataStore` 与 `quant factor-test` 默认收敛为只读访问，彻底消除日常研究/回测与驾驶舱之间的 `503` 锁冲突，并完成本机存量 60 条实验数据的无损迁移。

## Current state

- `data/market.duckdb`（2,779.3 MB）内含 7 张市场特征表（约 1,981 万行）及 2 张实验表（`backtest_runs` 20 行、`factor_verdicts` 40 行）。
- `MarketDataStore` 默认 `read_only=False`，`quant factor-test` 走 `_data_wiring.py` 与 `load_panel()` 时全程持排他写锁。
- `JobManager` 任务状态仅存内存，重启驾驶舱即丢失历史任务列表。
- `scripts/sync_market_cap.py` 在外部 HTTP 分页请求期间持有 DuckDB 写连接。

## Architectural impact

- 受影响层/子域：`infrastructure/persistence`、`infrastructure/jobs`、`application/market_data_app`、`application/factor_test_app`、`interfaces/api`、`interfaces/cli`、`scripts/`。`domain/` 层零改动。
- 依赖方向是否变化：不变（仍严格遵循 `interfaces → infrastructure → application → domain`）。
- Protocol / schema / 状态机是否变化：新增 `data/research.db`（含 `schema_migrations`、`factor_verdicts`、`backtest_runs`、`research_jobs`）；`MarketDataStore` 移除两张实验表 DDL 及方法，文件库默认改为 `read_only=True`；`JobManager` 重启恢复时将残留 `queued`/`running` 收敛为 `failed`。
- 失败语义、迁移和回滚：见 [设计文档](2026-11-30-storage-split-design.md)。

## Decision trace

| 验收项 | 设计决策 | 实现位置 | 验证 |
|---|---|---|---|
| AC-1 | D-1, D-2 | `src/infrastructure/persistence/research_store.py` | `tests/infrastructure/persistence/test_research_store.py` |
| AC-2 | D-3 | `src/infrastructure/persistence/market_data_store.py` 及显式写调用点 | `tests/infrastructure/persistence/test_market_data_store.py` |
| AC-3 | D-4 | `src/application/market_data_app.py`, `src/application/factor_test_app.py`, `src/interfaces/cli/commands/factor_test.py`, `_data_wiring.py`, `quant.py` | `tests/interfaces/cli/test_factor_test_cli.py`, `tests/application/test_market_data_app.py` |
| AC-4 | D-5 | `src/infrastructure/jobs/job_manager.py`, `src/interfaces/api/routes/jobs.py` | `tests/infrastructure/jobs/test_job_manager.py`, `tests/interfaces/api/test_jobs_routes.py` |
| AC-5 | D-1, D-6 | `src/interfaces/api/routes/research.py`, `run_backtest.py`, `shadow_cmd.py`, 相关脚本 | `tests/interfaces/api/test_research_routes.py`（含并发读写零 503 与写锁降级用例） |
| AC-6 | 迁移与短锁 | `scripts/migrate_research_store.py`, `scripts/sync_market_cap.py` | `tests/scripts/test_migrate_research_store.py`, `tests/scripts/test_sync_market_cap.py` + 本机迁移对账 |

## Implementation slices

1. **Slice 1：`ResearchStore` 与 `JobManager` 持久化（测试先行）**
   - 实现 `ResearchStore`（含 `schema_migrations` 版本表、`factor_verdicts`、`backtest_runs`、`research_jobs` 读写删）与 `JobManager` 可选持久化恢复逻辑，覆盖重启孤儿任务收敛与磁盘日志回读。
2. **Slice 2：`MarketDataStore` 默认只读安全化与 `factor-test` 读写分离**
   - 剥离 `MarketDataStore` 实验表代码，文件默认改为 `read_only=True`；清查全仓 ETL 脚本与测试写入口显式传 `read_only=False`；为 `MarketDataAppService`/`FactorTestAppService`/`factor_test.py` 落地默认只读装载 + `--refresh` 显式补数；压缩 `sync_market_cap.py` 写锁窗口。
3. **Slice 3：API 路由、CLI 入库钩子与研究脚本切换 + 并发验证**
   - 切换 `routes/research.py`、`routes/jobs.py`、`run_backtest.py`、`shadow_cmd.py`、`prune_research_runs.py`、`shadow_paper_equity.py`、`f01_investability_report.py`、`run_multifactor_combo.py`、`research_ts_factors*.py`；补充并发读写零 `503` 与 `market_refreshing` 降级测试。
4. **Slice 4：迁移脚本开发、生产存量 60 行迁移对账与全量门禁闭环**
   - 实现并单测 `scripts/migrate_research_store.py`，对本机 `data/market.duckdb` 执行只读迁移至 `data/research.db` 并校验一致性（确认原库 SHA256 不变）；更新规则文档与 catalog，运行 `verify_all.py --offline --frontend`。

## Verification

- 针对性测试：`test_research_store.py`、`test_job_manager.py`、`test_research_routes.py`、`test_factor_test_cli.py`、`test_run_backtest_store.py`、`test_migrate_research_store.py`、`test_sync_market_cap.py`。
- 全量验收：`python -s scripts/verify_all.py --offline --frontend`。
- 生产/数据只读复核：校验 `data/market.duckdb` 迁移前后文件修改时间/哈希未变，校验 `data/research.db` 中 `backtest_runs=20` 行、`factor_verdicts=40` 行及 `run_id` 集合 100% 对齐。

## Rollback

撤回本次代码提交即可恢复原 `MarketDataStore` 读写路径（原 `data/market.duckdb` 内两张旧表保留未删除）；删除或归档新建的 `data/research.db` 即可还原文件系统状态。

## Closure

2026-11-30 全部切片实施并验收通过：

- **实际交付**：
  1. 新增 `src/infrastructure/persistence/research_store.py`（SQLite WAL + `busy_timeout=5000` + `schema_migrations` 迁移表），承接 `factor_verdicts`、`backtest_runs`、`research_jobs` 三张表。
  2. `JobManager` 支持接入 `ResearchStore`，服务重启自动恢复任务历史、按磁盘日志回读 `log_tail`，并将残留 `queued`/`running` 孤儿任务收敛为 `failed`。
  3. `MarketDataStore` 移除实验表代码，文件库默认 `read_only=True`；`quant factor-test` 默认纯只读装载面板（新增 `--refresh` 显式开启在线补缺口）；`scripts/sync_market_cap.py` 改为无锁 HTTP 拉取 + 毫秒级写连接落库。
  4. 驾驶舱 `/api/research/*` 切换为双库聚合：后台回测/因子检验运行期间全端点返回 `200` 零 `503`；外部 `data refresh` 独占 `market.duckdb` 写锁期间 `/verdicts` 与 `/backtests` 照常读写，`/overview` 优雅降级返回 `market_refreshing=True`。
- **生产迁移证据**：执行 `scripts/migrate_research_store.py`，存量 `factor_verdicts=40` 行（7 轮）、`backtest_runs=20` 行（20 轮）全部幂等迁入 `data/research.db` 并通过逐键指标对账；迁移前后 `data/market.duckdb` 文件字节数（`2,914,267,136`）与 `LastWriteTimeUtc`（`2026-07-28T01:55:43.3339087Z`）完全一致，原库旧表保留作原地冷备份。
- **偏差与回滚**：无计划偏离；如需回滚只需撤回本次提交（原 `market.duckdb` 旧表完整未动）。
