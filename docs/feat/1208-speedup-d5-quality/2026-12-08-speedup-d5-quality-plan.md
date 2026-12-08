---
id: PLAN-1208-SPEEDUP-D5-QUALITY
type: plan
status: implemented
authority: decision-record
design: ADR-1208-SPEEDUP-D5-QUALITY
created: 2026-12-08
reviewed: 2026-12-08
---

# 截面回测提速、驾驶舱瘦身（债 D5）与类型门禁执行计划

## Goal

一次性打通截面回测引擎提速、驾驶舱回测明细按需加载与实盘单连接聚合快照（核销历史债务 `D5`），并将 Ruff 深度规则集（`B`/`RUF`/`T20`）、结构化 `logging` 与 `ty` 静态类型检查纳入全自动验收门禁。

## Current state

- 回测数据装载按标的循环查询 DuckDB，`MockMarketGateway.get_recent_bars` 为 `O(N)` 线性扫描，截面 runner 无差别取 120 根 K 线，且 `_backtest_wiring.py` 未自动接线 `StoredFeatureSource`。
- 驾驶舱 `/api/research/backtests` 每次全量序列化所有回测的净值与成交大 JSON，`Overview.vue` 与 `PipelineMap.vue` 双重拉取；`Live.vue` 每 15 秒并发轮询 8 个慢接口。
- Ruff 未启用 `B`、`RUF`、`T20`，`verify_all.py` 无 Python 静态类型门禁，`src/application/` 与 `src/infrastructure/gateway/` 仍残留裸 `print()`。

## Architectural impact

- 受影响层/子域：`domain`（`history_fetcher`、`snapshot_feature_source`、`stock_snapshot`、`equal_weight_sizer`、`risk/value_objects`、`factor_repository`）、`application`（`backtest_app`、`strategy_runner`、`live_signal_service`、`factor_test_app`、`market_data_app`）、`infrastructure`（`mock_market`、`mock_trade`、`duckdb_history_data`、`qmt_*`、`research_store`）、`interfaces`（`_backtest_wiring`、`api/routes/{research,live,meta}`、`cli/`）、`frontend/`、`pyproject.toml`、`scripts/verify_all.py`。
- 依赖方向是否变化：不变，且更严格遵循接口隔离原则（`SingleStrategyRunner` / `CrossSectionalStrategyRunner` 的账户读依赖收敛为 `IAccountGateway`）。
- Protocol / schema / 状态机是否变化：无数据库 Schema 变更；`IHistoryDataFetcher` 增加向后兼容默认方法 `fetch_history_bars_batch`；REST API 新增 `GET /api/research/backtests/{run_id}` 与 `GET /api/live/snapshot`（原端点全保留）。
- 失败语义、迁移和回滚：见 [设计文档](2026-12-08-speedup-d5-quality-design.md)。

## Decision trace

| 验收项 | 设计决策 | 实现位置 | 验证 |
|---|---|---|---|
| AC-1 | D-1 | `history_fetcher.py`, `duckdb_history_data.py`, `mock_market.py`, `snapshot_feature_source.py`, `backtest_app.py`, `strategy_runner.py`, `_backtest_wiring.py`, `run_f01_investability.py` | `test_mock_market.py`, `test_duckdb_history_data.py`, `test_snapshot_feature_source.py`, `test_backtest_wiring.py` + 生产库 1,000 股基准实测 |
| AC-2 | D-2 | `research_store.py`, `routes/research.py`, `Overview.vue`, `PipelineMap.vue`, `Backtests.vue` | `test_research_routes.py`, 前端 `vitest` / `vue-tsc` / `npm run build` |
| AC-3 | D-2 | `routes/live.py`, `frontend/src/api/types/live.ts`, `Live.vue` | `test_live_routes_ext.py`, 前端 `vitest` / `vue-tsc` / `npm run build` |
| AC-4 | D-3 | `pyproject.toml`, `scripts/verify_all.py`, `stock_snapshot.py`, 运行时 `logging` 收敛与全仓 Ruff/`ty` 修复 | `ruff check`, `ty check`, `test_verify_all.py`, `verify_all.py --offline --frontend` |

## Implementation slices

1. **Slice 1：截面回测全链路提速**
   - 实现 `MockMarketGateway` `bisect_right` 二分时间切片、`DuckDBHistoryDataFetcher.fetch_history_bars_batch` 单 SQL 批量装载、`CrossSectionalStrategyRunner` `limit=2` 快路径，以及 `StoredFeatureSource(fallback_to_engine=True)` 在 `_backtest_wiring.py` 的自动装配。
2. **Slice 2：驾驶舱回测按需明细与实盘单连接快照（核销债 D5）**
   - 后端实现 `include_detail` 参数、`/api/research/backtests/{run_id}` 与 `/api/live/snapshot`；前端改造 `Overview.vue`、`PipelineMap.vue`、`Backtests.vue`、`Live.vue` 并重编入库静态产物。
3. **Slice 3：Ruff 扩充、`ty` 静态类型门禁与结构化日志收敛**
   - 将 `backtest_app.py`、`market_data_app.py`、`factor_test_app.py`、`qmt_history_data.py`、`qmt_fundamental_fetcher.py` 裸 `print()` 迁至 `logging`；开启 Ruff `B`/`RUF`/`T20` 并清零全仓告警；修复 `ty` 检出的真实类型与协议缺陷，接入 `scripts/verify_all.py`。
4. **Slice 4：文档治理归档与全量验收**
   - 核销 `debt-ledger.md` 债 `D5`，更新 `catalog.yaml`、`decision-log.md`、`codebase-map.md`、`AGENTS.md`，执行 `build_docs_index.py`、`quant config check` 与 `verify_all.py --offline --frontend`。

## Verification

- 后端测试：`pytest` 全量套件（含新增批量取数、二分切片、特征回退、瘦身列表/单条详情、实盘聚合快照与 `verify_all` 步骤契约测试）。
- 前端测试与构建：`npm run typecheck`、`npm run lint`、`npm run test`、`npm run build`、`scripts/check_frontend_fresh.py`。
- 静态与治理门禁：`ruff check --no-cache src/ tests/ scripts/`、`ty check src/`、`quant config check`、`scripts/check_docs.py`、`scripts/verify_all.py --offline --frontend`。

## Rollback

无数据库 Schema 或历史数据变更；回退本次 Git 提交即可完整恢复前序行为。

## Closure

2026-12-08 全部切片实施并验收通过：

- **实际交付与性能实证**：
  1. **截面回测全链路提速**：在生产 `data/market.duckdb` 上实测装载 1,000 只股票（234,936 根日线）：单 SQL `fetch_history_bars_batch` 仅耗时 **0.36s**，`MockMarketGateway.load_bars` 耗时 **0.04s**，1,000 次 `get_recent_bars` 二分切片总耗时仅 **0.50ms**；截面纯基本面策略（如 `micro_value`）每步窗口从 120 根降至 2 根，技术指标策略自动复用 `stock_features` 预计算特征。
  2. **驾驶舱瘦身与债 `D5` 核销**：`Overview.vue` 消除与 `PipelineMap.vue` 的双重请求且改拉 `include_detail=false` 摘要；`Backtests.vue` 改为列表摘要 + 按需 `/api/research/backtests/{run_id}` 缓存明细；`Live.vue` 将 8 个 15s 慢轮询收口为单次 `/api/live/snapshot`（单 SQLite 只读连接 + 单次强类型配置解析）。前端 59 个测试文件 / 715 用例及构建哈希校验全绿。
  3. **静态门禁与顺带排雷**：Ruff 扩充 `B`/`RUF`/`T20` 并接入 `ty` 类型门禁（`<0.4s`），顺带揪出并修复多项真实缺陷：
     - `src/domain/risk/value_objects/` 4 个风控值对象在 dataclass 默认值中直接调用 `datetime.now()` 导致时间戳冻结在模块导入时刻（`RUF009` → 改为 `field(default_factory=datetime.now)`）；
     - `EqualWeightSizer.calculate_target` 参数名 `price` 与 `IPositionSizer` 基类 `current_price` 失配；
     - `MockTradeGateway` 向 `IMarketGateway.get_recent_bars` 传裸字符串 `"1d"` 而非 `Timeframe.DAY_1`；
     - `cli_utils.py` 无守卫访问 POSIX 专属 `signal.SIGALRM` / `signal.alarm`；
     - `fetch_quote.py` / `fetch_northbound.py` / `fetch_dragon_tiger.py` 向 `xtdata.download_history_data` 传入非法关键字参数 `count=5`；
     - `commands/factor_test.py` 残留对 `MarketDataStore.insert_verdicts` 的联合类型回退引用。
- **偏差与回滚**：无计划偏离；生产三库未做任何写入改动，可按 Git 提交无损回滚。
