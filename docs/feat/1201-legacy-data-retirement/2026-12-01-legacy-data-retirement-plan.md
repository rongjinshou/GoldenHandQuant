---
id: PLAN-1201-LEGACY-DATA-RETIREMENT
type: plan
status: implemented
authority: decision-record
design: ADR-1201-LEGACY-DATA-RETIREMENT
created: 2026-12-01
reviewed: 2026-12-01
---

# 旧数据通道退役与文档门禁零告警执行计划

## Goal

彻底清理早期 CSV 缓存与运行时 Tushare 网关双轨债务，将系统默认历史数据源统一切换至离线 `DuckDBHistoryDataFetcher`，把“运行时 `src/` 零依赖 `tushare`/`efinance`”固化入架构纯度门禁，并核查结项/复核 3 个超期活跃文档，实现 `check_docs.py` 零错误零告警。

## Current state

- `src/interfaces/cli/data_loader.py` 及 `src/infrastructure/gateway/tushare_{history_data,fundamental_fetcher,index_fetcher}.py` 仍存留于运行时包内，`pyproject.toml` 核心依赖仍含 `tushare`。
- `QmtHistoryDataFetcher` 仍含 `csv_cache` 与 `_fetch_meta.json` 逻辑。
- `DataSettings.history_fetcher` 默认值及无配置文件回退值仍为 `TushareHistoryDataFetcher`，`resources/backtest*.yaml` 仍保留冗余 `data.tushare` 块。
- `docs/catalog.yaml` 中 `0705-research-narrative`、`0705-research-retire`、`0711-shadow-control` 均超 130 天未复核，触发 3 项治理告警。

## Architectural impact

- 受影响层/子域：`pyproject.toml`、`infrastructure/gateway`、`infrastructure/config`、`interfaces/cli`、`tests/architecture`、`resources/`、`docs/`。`domain/` 与 `application/` 层零改动。
- 依赖方向是否变化：更严格收敛（运行时 `src/` 完全剥离 `tushare` SDK 依赖，仅保留于 `market-data` 离线收割扩展）。
- Protocol / schema / 状态机是否变化：无数据库变更；`DataSettings.history_fetcher` 收敛为 `Literal["DuckDBHistoryDataFetcher", "QmtHistoryDataFetcher"]`。
- 失败语义、迁移和回滚：见 [设计文档](2026-12-01-legacy-data-retirement-design.md)。

## Decision trace

| 验收项 | 设计决策 | 实现位置 | 验证 |
|---|---|---|---|
| AC-1 | D-1, D-2 | 删除 4 个旧模块及 3 个旧单测；精简 `qmt_history_data.py`；登记 `REVIVAL.md` | `tests/infrastructure/gateway/test_qmt_history_data.py` |
| AC-2 | D-1 | `pyproject.toml`, `tests/architecture/test_layer_purity.py` | `pytest tests/architecture/test_layer_purity.py`, `pip check` |
| AC-3 | D-1 | `settings.py`, `_backtest_wiring.py`, `_data_wiring.py`, `run_backtest.py`, `commands/backtest.py`, `compare_strategies.py`, `resources/backtest*.yaml` | `quant config check`, `test_settings.py`, `test_data_wiring.py`, `test_backtest_wiring.py` |
| AC-4 | D-3 | `docs/catalog.yaml`, `0705-*`, `0711-*`, `data-layer.md`, `codebase-map.md`, `debt-ledger.md`, `decision-log.md` | `python -s scripts/check_docs.py`（0 错误 0 告警） |

## Implementation slices

1. **Slice 1：退役 CSV/Tushare 运行时模块 + 架构纯度守卫 + 默认 DuckDB 源切换**
   - 先补 `test_layer_purity.py`（运行时 `src/` 禁引 `tushare`/`efinance`）、`test_settings.py`（默认 `DuckDBHistoryDataFetcher` + 拒绝退役 fetcher 名）与 `test_qmt_history_data.py` 纯净无落盘测试；
   - 删除 `data_loader.py`、`tushare_{history_data,fundamental_fetcher,index_fetcher}.py` 及其旧单测；精简 `QmtHistoryDataFetcher`；更新 `pyproject.toml`、`settings.py`、`_backtest_wiring.py`、`_data_wiring.py`、三处回测 CLI 与 `resources/backtest*.yaml`。
2. **Slice 2：超期活跃专题核查收口与规则地图同步**
   - 核查 `quant shadow status` 运行态；更新 `0705-research-narrative` 与 `0705-research-retire` 为 `implemented`，更新 `0711-shadow-control` 复核记录；修订 `REVIVAL.md`、`data-layer.md`、`codebase-map.md`、`debt-ledger.md` 与 `decision-log.md`。
3. **Slice 3：全量门禁验收与结项提交**
   - 运行 `quant config check`、`check_docs.py`（确认 `0 项告警`）与 `verify_all.py --offline --frontend`，清扫临时缓存后提交推送。

## Verification

- 针对性测试：`test_layer_purity.py`、`test_qmt_history_data.py`、`test_settings.py`、`test_data_wiring.py`、`test_backtest_wiring.py`。
- 治理与配置门禁：`python -m src.interfaces.cli.quant config check`、`python -s scripts/check_docs.py`。
- 全量验收：`python -s scripts/verify_all.py --offline --frontend`。

## Rollback

直接回退本次 Git 提交（或按 `REVIVAL.md` 坐标恢复对应文件）即可还原旧网关与配置项。

## Closure

2026-12-01 全部切片实施并验收通过：

- **实际交付**：
  1. 删除 `src/interfaces/cli/data_loader.py`、`src/infrastructure/gateway/tushare_{history_data,fundamental_fetcher,index_fetcher}.py` 及 3 个旧单测，移除 `QmtHistoryDataFetcher` 的 `csv_cache` / `_fetch_meta.json` 第二账本逻辑，复活坐标已登记于 `docs/feat/0604-spec3-breadth-trim/REVIVAL.md` §八。
  2. `pyproject.toml` 将 `tushare>=1.2.0` 迁至 `market-data` 离线扩展；`tests/architecture/test_layer_purity.py` 新增 AST 扫描门禁，锁定 `src/` 运行时代码零 `tushare`/`efinance` 导入。
  3. `DataSettings.history_fetcher` 收敛为 `Literal["DuckDBHistoryDataFetcher", "QmtHistoryDataFetcher"]` 且默认值为 `DuckDBHistoryDataFetcher`，同步清理 `resources/backtest*.yaml` 冗余 `data.tushare` 配置块与 CLI 回退分支。
  4. 代码核实结项 `0705-research-narrative` 与 `0705-research-retire`（`implemented`），运维复核 `0711-shadow-control`（`reviewed: 2026-12-01`），修订 `data-layer.md`、`codebase-map.md` 与 `debt-ledger.md`；`scripts/check_docs.py` 达成 **0 错误、0 告警**。
- **偏差与回滚**：无计划偏离；无数据库变更，按提交回退即可恢复。
