---
id: ADR-1130-STORAGE-SPLIT
type: design
status: implemented
authority: decision-record
created: 2026-11-30
reviewed: 2026-11-30
supersedes: []
code_anchors:
  - src/infrastructure/persistence/research_store.py
  - src/infrastructure/persistence/market_data_store.py
  - src/infrastructure/jobs/job_manager.py
  - src/interfaces/api/routes/research.py
  - src/interfaces/api/routes/jobs.py
  - src/interfaces/cli/commands/factor_test.py
---

# 存储架构拆分：DuckDB 只读行情底座与 SQLite WAL 高频读写实验库

## 范围与验收需求

生产库 `data/market.duckdb`（2.78 GB，约 1,981 万行行情/基本面/特征数据）此前同时混装了高频增删查的实验留痕表 `factor_verdicts`（40 行）与 `backtest_runs`（20 行），且 `quant factor-test` 默认以读写模式打开 `market.duckdb` 并隐式触发 `ensure_*`，导致研究任务执行或记录删除期间驾驶舱频繁出现 `HTTP 503` 文件锁冲突，同时驾驶舱后台任务队列 `JobManager` 纯存内存、重启即空。

本次拆分物理存储与连接契约，不改变领域层业务规则、交易安全闸、`data/trading.db` 实盘留痕库或市场数据口径。

| 验收项 | 必须满足的行为 |
|---|---|
| AC-1 | 新增 `ResearchStore`（`data/research.db`，SQLite WAL + `schema_migrations`），完整承载 `factor_verdicts`、`backtest_runs` 与 `research_jobs` 的幂等写入、查询与按轮次删除，返回结构与既有 API/CLI 100% 兼容 |
| AC-2 | `MarketDataStore` 剥离 `factor_verdicts`/`backtest_runs` 职责，文件库默认 `read_only=True`（`:memory:` 保持可写），仅显式 ETL 维护入口传 `read_only=False` |
| AC-3 | `quant factor-test` 默认以只读方式装载 `market.duckdb` 面板（缺口仅告警不隐式写库），显式传 `--refresh` 时才在线补数并释放写锁后再装载；判决统一写入 `ResearchStore` |
| AC-4 | `JobManager` 支持接入 `ResearchStore` 持久化任务生命周期，服务重启后自动恢复历史任务列表、支持按磁盘日志文件回读 `log_tail`，并将残留非终态任务收敛为 `failed` |
| AC-5 | 后台并发运行回测/因子检验并写入 `research.db` 时，驾驶舱 `/api/research/overview`、`/verdicts`、`/backtests`、`/bars/{symbol}` 并发读取及删除操作全部返回 `200`、零 `503`；`market.duckdb` 被外部 ETL 写锁占用时，`/verdicts` 与 `/backtests` 仍正常读写，`/overview` 优雅降级返回 `market_refreshing: true` 与实验统计 |
| AC-6 | `scripts/sync_market_cap.py` 改为“只读查最新日并关连接 → 无锁网络拉取 → 毫秒级写连接更新并确保关闭”；`scripts/migrate_research_store.py` 幂等迁移本机存量 20 条回测 + 40 条判决并对账一致，原 `market.duckdb` 旧表保留作冷备份不删 |

## 架构决策与边界

- **D-1（三库物理拓扑）**：
  - `data/market.duckdb`（DuckDB）：专职 7 张市场与特征列存表（`instruments`、`bars`、`fundamental_snapshots`、`stock_features`、`fetch_meta`、`trade_calendar`、`st_status_periods`），仅由显式 ETL 写入，全部研究/回测/看板/影子审计只读访问。
  - `data/research.db`（SQLite WAL，环境变量 `GHQ_RESEARCH_DB`）：由 `ResearchStore` 封装，专职 `factor_verdicts`、`backtest_runs`、`research_jobs` 与 `schema_migrations`。
  - `data/trading.db`（SQLite WAL）：实盘/影子交易账本保持完全独立，避免实验高频清理或大 JSON 写入污染交易安全边界。
- **D-2（拒绝第二个 DuckDB 文件与拒绝合入 `trading.db`）**：DuckDB 的跨进程单写者排他锁在后台任务写判决/任务状态与前端轮询重叠时仍会触发锁失败；SQLite WAL + `busy_timeout=5000` 原生支持多进程并发读与单写者并存，契合千行级实验元数据 CRUD。拒绝并入 `trading.db` 以隔离实盘爆炸半径。
- **D-3（`MarketDataStore` 默认只读安全化）**：`MarketDataStore(db_path, read_only=None)` 对文件路径默认采用 `read_only=True`，对 `:memory:` 采用 `read_only=False`；ETL 脚本与写盘单测显式声明 `read_only=False`，从构造入口阻断误拿写锁。
- **D-4（`factor-test` 读写分离）**：`MarketDataAppService` 新增只读装载方法 `load_panel_readonly` / `load_cross_sections`（仅检查 `missing_ranges` 输出缺口提示，不调外部 fetcher、不写 `fetch_meta`）；`quant factor-test` 新增 `--refresh` 显式开启补数路径。
- **D-5（`JobManager` 重启自愈语义）**：`JobManager` 保持既有公共方法签名不变（兼容 `FakeJobManager` 契约对账），可选注入 `ResearchStore`。构造时加载历史记录，凡上次进程退出遗留的 `queued`/`running` 状态一律收敛落盘为 `failed`（`return_code=-1`），历史终态任务在请求 `tail>0` 时按需从 `log_path` 读取末尾行。
- **D-6（失败语义与降级）**：`ResearchStore` 删除接口在库文件不存在时返回 0（API 转 `404`）；`/api/research/overview` 在 `market.duckdb` 被外部 ETL 写锁占用时不再抛 `503`，而是返回空表占位 + `market_refreshing: true` + 真实的 `verdict_runs`/`backtest_runs` 计数；`/bars`、`/features`、`/symbols` 在 `market.duckdb` 被外部写锁占用时仍如实返回 `503`。

## 迁移、可观测性与回滚

- **平滑迁移**：`scripts/migrate_research_store.py` 以 `read_only=True` 从 `data/market.duckdb` 读取存量 `backtest_runs` 与 `factor_verdicts` 幂等写入 `data/research.db`，逐表校验行数、`run_id` 集合与关键指标一致。原 `market.duckdb` 内两张旧表保留不 `DROP`，确保原库零写改动。
- **回滚**：因 `market.duckdb` 未删旧表，回退代码提交即可恢复原读写路径；迁移后新写入 `data/research.db` 的记录亦可通过脚本反向写回。

实施分片与交付证据见 [执行计划](2026-11-30-storage-split-plan.md)。
