---
id: ADR-1208-SPEEDUP-D5-QUALITY
type: design
status: implemented
authority: decision-record
created: 2026-12-08
reviewed: 2026-12-08
supersedes: []
code_anchors:
  - src/infrastructure/mock/mock_market.py
  - src/infrastructure/gateway/duckdb_history_data.py
  - src/domain/market/services/snapshot_feature_source.py
  - src/interfaces/cli/_backtest_wiring.py
  - src/interfaces/api/routes/research.py
  - src/interfaces/api/routes/live.py
  - pyproject.toml
  - scripts/verify_all.py
---

# 截面回测全链路提速、驾驶舱接口瘦身（核销债 D5）与静态类型门禁建设

## 范围与验收需求

在完成三库分离（`1130-storage-split`）、强类型配置与统一回测装配（`1130-config-and-wiring`）以及旧 CSV/Tushare 通道退役（`1201-legacy-data-retirement`）后，系统还存在三项突出的工程瓶颈与质量短板：

1. **截面回测全链路 I/O 与时间切片冗余**：`DuckDBHistoryDataFetcher` 仍逐标的执行 5,200 次独立 SQL；`MockMarketGateway.get_recent_bars` 每次线性全表过滤 `O(N)`（全市场 5 年回测产生约 $6.5 \times 10^6$ 次列表推导）；`CrossSectionalStrategyRunner` 即使在 `uses_bar_history=False`（如 `micro_value`）时仍每次切片 120 根 Bar；多因子/ML 策略在 CLI 统一装配中未自动接线 `stock_features` 预计算表，重复在 Python 侧滚动计算技术指标。
2. **驾驶舱接口大载荷与高频散列轮询（[债务台账](../../rules/debt-ledger.md) 债 D5）**：`/api/research/backtests` 默认携带全量 `equity_curve` 与 `trades` JSON 明细，且 `Overview.vue` 与子组件 `PipelineMap.vue` 重复发起请求；`Live.vue` 慢轮询定时器每 15 秒并发散列请求 8 个独立端点（触发 8 次 SQLite 连接创建与 YAML 解析）。
3. **缺少静态类型门禁与运行时结构化日志约束**：Ruff 仅开启基础语法规则（未覆盖 `B` bugbear、`RUF`、`T20` print 禁令），无 Python 静态类型检查器纳入 `verify_all.py`，运行时层（`src/application/`、`src/infrastructure/gateway/`）仍混用裸 `print()`。

| 验收项 | 必须满足的行为 |
|---|---|
| AC-1 | `IHistoryDataFetcher` 提供 `fetch_history_bars_batch` 默认批量协议，`DuckDBHistoryDataFetcher` 单条 SQL `WHERE symbol = ANY(?)` 批量装载并按缺失标的定向回退；`MockMarketGateway` 维护有序时间戳索引并以 `bisect_right` 实现 `O(log N)` 防前视切片；`CrossSectionalStrategyRunner` 在 `uses_bar_history=False` 时仅取 `limit=2`（`T-1`/`T`），且 `_backtest_wiring.py` 对 `uses_bar_history=True` 策略自动注入带 `FeatureEngine` 兜底的 `StoredFeatureSource` |
| AC-2 | `ResearchStore` 与 `/api/research/backtests` 支持 `include_detail: bool = True`（向后兼容）及单条详情端点 `GET /api/research/backtests/{run_id}`；`Overview.vue` / `Backtests.vue` 列表改走 `include_detail=false` 摘要并复用数据传给 `PipelineMap.vue`，`Backtests.vue` 按需拉取并缓存单条曲线/交易明细 |
| AC-3 | 新增 `GET /api/live/snapshot` 聚合端点，单次只读 SQLite 连接 + 单次强类型 `load_trading_config` 解析返回实盘慢轮询全部视图；`Live.vue` 将 8 路慢轮询合并为单路 `/api/live/snapshot`，保留原独立端点向后兼容，正式核销债 `D5` |
| AC-4 | Ruff 扩充启用 `B`、`RUF`、`T20`（`src/application/`、`src/infrastructure/`、`src/domain/`、`src/interfaces/api/` 零裸 `print`）；为 `StockSnapshot` 补齐 `TYPE_CHECKING` 静态字段声明，修复静态类型隐患并将 `ty check` 纳入 `scripts/verify_all.py` 一键验收链 |

## 架构决策与边界

- **D-1（`O(log N)` 行情网关 + 批量 SQL + 按需特征源，零语义漂移）**：
  - `MockMarketGateway` 在 `add_bars`/`load_bars` 时同步构建 `_timestamps[symbol][timeframe]` 升序列表，`get_recent_bars` 通过 `bisect_right(ts_list, self._current_time)` 定位上界切片，输出序列与原线性过滤逐元素严格一致，且修复了 `limit <= 0` 时 Python `[-0:]` 返回全表的边界缺陷。
  - `StoredFeatureSource` 改为按交易日惰性物化特征字典，并新增 `fallback_to_engine: bool = False` 选项；`_backtest_wiring.build_stored_feature_source` 在离线 DuckDB 可达时开启 `fallback_to_engine=True`，既利用 `stock_features` 列存预计算结果，又对库内缺行标的无缝回退 `FeatureEngine`，绝不静默产出空特征。
- **D-2（列表摘要与明细按需分离 + 实盘单连接快照，保持旧契约兼容）**：
  - `/api/research/backtests` 默认 `include_detail=True` 以兼容既有脚本与测试；前端页面显式传 `?include_detail=false` 将列表载荷从数 MB 降至数 KB，选中某条回测时再调 `/api/research/backtests/{run_id}` 并写入前端 `detailCache`。
  - `/api/live/snapshot` 抽取 `_query_*` 内部纯查询辅助函数在单次 `sqlite3` 只读连接内完成 `summary/cycles/executions/signals/account/audits/shadow` 组装，并通过 `load_trading_config` 读取强类型风控配置（消除散落的 `yaml.safe_load`）；`Live.vue` 5 秒快轮询（`status` + `orders`）保持不变，15 秒慢轮询由 8 个请求收口为 1 个。
- **D-3（Rust 静态类型门禁 `ty` + Ruff `B`/`RUF`/`T20` 分层治理）**：
  - 引入 Astral `ty`（全仓 `src/` 静态检查耗时 `<0.4s`）进入 `verify_all.py` 工程门禁。通过为 `StockSnapshot` 补充 `if TYPE_CHECKING:` 强类型属性声明，在不破坏运行时 `__slots__` 内存布局的前提下恢复了 30+ 因子与过滤器的静态类型安全。
  - Ruff 开启 `T20`（`flake8-print`），仅在 `per-file-ignores` 中豁免 CLI 终端交互层、`ConsoleNotifier`、可视化打印器、`scripts/` 与 `tests/`，从门禁层面根除核心业务层与网关层裸 `print()` 回潮。

## 失败语义、迁移与回滚

- **失败语义**：
  - `_backtest_wiring.build_stored_feature_source` 若遇 DuckDB 文件不存在或锁占用，优雅降级返回 `None`（由 `CrossSectionalStrategyRunner` 默认回退 `FeatureEngineFeatureSource` 在线现算），不阻断回测。
  - `/api/research/backtests/{run_id}` 查无记录时明确返回 HTTP `404`。
  - `/api/live/snapshot` 在 `trading.db` 尚未初始化时返回空态快照结构（与各子端点空库语义完全一致），不抛 `500`。
- **迁移与回滚**：无任何 DuckDB / SQLite 表结构变更；前端构建产物 `src/interfaces/api/static/` 与 `.build-stamp` 已同步重新构建入库；如需回滚，直接按 Git 提交还原即可。

实施分片、实测基准与缺陷修复清单见 [执行计划](2026-12-08-speedup-d5-quality-plan.md)。
