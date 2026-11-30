---
id: ADR-1201-LEGACY-DATA-RETIREMENT
type: design
status: implemented
authority: decision-record
created: 2026-12-01
reviewed: 2026-12-01
supersedes: []
code_anchors:
  - src/infrastructure/gateway/qmt_history_data.py
  - src/infrastructure/config/settings.py
  - src/interfaces/cli/_backtest_wiring.py
  - src/interfaces/cli/commands/_data_wiring.py
  - tests/architecture/test_layer_purity.py
  - docs/catalog.yaml
---

# 旧数据通道退役、默认 DuckDB 离线源切换与文档门禁零告警收口

## 范围与验收需求

项目在建立 `data/market.duckdb` 与离线 `data/tushare.duckdb` 收割器架构后，虽已在 `AGENTS.md` 确立“运行时系统零依赖 tushare、DuckDB `fetch_meta` 为唯一履约真相源”的规范，但代码库仍遗留早期 CSV 与运行时 Tushare 双轨通道（[债务台账](../../rules/debt-ledger.md) P1 债）：`src/interfaces/cli/data_loader.py` 仍向 `data/` 写入每股 CSV 并伪造合成基本面（`roe_ttm=10.0`），`tushare_history_data.py` / `tushare_fundamental_fetcher.py` / `tushare_index_fetcher.py` 仍在运行时直接调用 `tushare` 并落 CSV，`QmtHistoryDataFetcher` 仍保留 100 余行 `csv_cache` 与 `_fetch_meta.json` 读写逻辑，且 `DataSettings.history_fetcher` 与回测无配置回退默认仍指向 `TushareHistoryDataFetcher`。同时，`docs/catalog.yaml` 存在 3 个超 130 天未复核的 `active` 专题触发治理告警。

本次彻底退役运行时 CSV/Tushare 旧数据通道、固化架构门禁，并将文档治理门禁推进至 **0 错误、0 告警**。

| 验收项 | 必须满足的行为 |
|---|---|
| AC-1 | 删除 `src/interfaces/cli/data_loader.py`、`src/infrastructure/gateway/tushare_{history_data,fundamental_fetcher,index_fetcher}.py` 及其对应单测，并在 `REVIVAL.md` 登记复活坐标；彻底移除 `QmtHistoryDataFetcher` 的 `csv_cache` / `_fetch_meta.json` 逻辑，保证运行时零 CSV 缓存读写 |
| AC-2 | `pyproject.toml` 将 `tushare>=1.2.0` 从核心依赖移入 `[project.optional-dependencies].market-data`（专供 `scripts/` 离线收割器）；`tests/architecture/test_layer_purity.py` 新增 AST 守卫，强制断言 `src/` 全量运行时代码零 `tushare` / `efinance` 导入 |
| AC-3 | `DataSettings.history_fetcher` 强类型收敛为 `Literal["DuckDBHistoryDataFetcher", "QmtHistoryDataFetcher"]` 且默认值为 `"DuckDBHistoryDataFetcher"`；移除 `TushareDataSettings` 及 `resources/backtest*.yaml` 中的冗余 `tushare` 配置块；回测与数据 CLI 缺省回退统一指向 `DuckDBHistoryDataFetcher`（`data refresh` 仍经 `force_online=True` 自动切换 `QmtHistoryDataFetcher`） |
| AC-4 | 核查并结项代码早已全量落地的 `0705-research-narrative` 与 `0705-research-retire`（`status: implemented`），对持续运营的 `0711-shadow-control` 执行实证复核并刷新 `reviewed` 日期，同步修订 `data-layer.md`、`codebase-map.md` 与 `debt-ledger.md`，使 `scripts/check_docs.py` 达成 `0 错误、0 告警` |

## 架构决策与边界

- **D-1（运行时零 Tushare 铁律入自动门禁）**：Tushare 仅作为 `scripts/` 下的离线资产收割与日增量市值主源（`tushare_harvest.py`、`sync_trade_calendar.py`、`sync_market_cap.py`），运行时 `src/` 仅保留两类历史行情源：`DuckDBHistoryDataFetcher`（离线研究/回测默认）与 `QmtHistoryDataFetcher`（客户端本地库直连，供 `data refresh` 补数与在线回退）。通过 `test_layer_purity.py` AST 扫描将此边界永久自动化。
- **D-2（彻底消除 `_fetch_meta.json` 第二账本）**：`QmtHistoryDataFetcher` 此前保留的 `csv_cache=True` 分支维护独立的 `data/_fetch_meta.json`，与 `market.duckdb.fetch_meta` 语义重叠。直接删除该分支后，QMT 客户端原生幂等缓存 + DuckDB `fetch_meta` 成为唯一两级存储。
- **D-3（专题生命周期实事求是分类）**：经核查前端源码与单测，`0705-research-narrative`（`PipelineMap.vue`、`buildRunLabel`、跑赢/跑输基准文案）与 `0705-research-retire`（整轮删除 API、前端二次确认与 `prune_research_runs.py`）均已完整上线，故结项归为 `implemented`；`0711-shadow-control` 承载当前影子盘过闸观察期（`G1~G7`），工程底座已完备而观察采样仍在运营期，故保留 `active` 并完成本轮实证复核。

## 迁移、可观测性与回滚

- **配置同步**：同步清理 `resources/backtest.yaml`、`resources/backtest.yaml.example`、`resources/backtest_multi_factor.yaml` 中已废弃的 `data.tushare` 子块，并将示例配置默认 `history_fetcher` 对齐为 `DuckDBHistoryDataFetcher`；`quant config check` 全绿校验。
- **回滚**：无数据库 Schema 变更；被删历史模块均在 `docs/feat/0604-spec3-breadth-trim/REVIVAL.md` 留有精确文件路径与父提交坐标，可随时按需检出。

实施分片与交付证据见 [执行计划](2026-12-01-legacy-data-retirement-plan.md)。
