# 数据获取与持久化规范 (Data Layer)

## 1. QMT (xtquant) 调用规范

绕过 QMT 底层 C++ 接口常见陷阱的强制规则：

### 1.1 历史行情 API

1. **禁用** `xtdata.get_market_data()`（返回 `{字段: DataFrame}` 反人类结构）。
2. **强制** `xtdata.get_market_data_ex()`（返回 `{stock_code: DataFrame}`，
   含 open/high/low/close/volume 完整字段）。
3. 用于回测与指标计算的 K 线必须 `dividend_type='front'`（前复权）。

### 1.2 时间格式

1. 请求参数：`YYYY-MM-DD` 必须去横杠转为 `YYYYMMDD`（或 `YYYYMMDDHHMMSS`）再传给
   `download_history_data` / `get_market_data_ex`。
2. 返回解析：时间在 DataFrame 的 `index` 里，必须 `pandas.to_datetime(df.index)`
   转标准 datetime 再向领域模型传递。

### 1.3 连接模型

1. **行情 (xtdata)**: 无状态调用，`import xtdata` 直接用；前提是本地 QMT 终端已启动。
2. **交易 (xttrader)**: 必须显式实例化 `XtQuantTrader`（`qmt_path` + `session_id`），
   严格执行 `connect()` + `subscribe()` 握手。撤单走
   `cancel_order_stock(account, int(order_id))`，result==0 表示受理。

### 1.4 缓存与履约唯一真相源（1201-legacy-data-retirement）

1. 早期每股 `data/{symbol}_{timeframe}.csv` 透明缓存、`data/_fetch_meta.json` 以及运行时 `tushare_*_fetcher.py` 已全部退役；`src/` 运行时代码严禁直接导入 `tushare` / `efinance`（由 `tests/architecture/test_layer_purity.py` 自动门禁守护）。
2. 行情与特征持久化唯一真相源为 `data/market.duckdb`（含 `fetch_meta` 履约账本），在线刷新层直接复用 QMT 客户端本地幂等行情库（`xtdata.download_history_data`）。

## 2. 数据源矩阵

| Fetcher | 路径 | 用途 |
|---|---|---|
| `DuckDBHistoryDataFetcher` | `gateway/duckdb_history_data.py` | **默认历史行情源**：回测/研究直读 `market.duckdb`，QMT 离线可跑；缺失标的（如未入库指数）可选回退 QMT；**用完必须 `close()`** |
| `DuckDBFundamentalFetcher` | `gateway/duckdb_fundamental_fetcher.py` | 回测/影子盘离线基本面快照源（直读 `market.duckdb`） |
| `QmtHistoryDataFetcher` | `gateway/qmt_history_data.py` | QMT 客户端历史 K 线直连源（供 `quant data refresh` 补数及在线回测） |
| `QmtFundamentalFetcher` | `gateway/qmt_fundamental_fetcher.py` | QMT 客户端财务数据获取器（供 `quant data refresh` 补数） |
| `QmtRealtimeQuoteFetcher` | `gateway/qmt_realtime_quote.py` | 实时五档报价（实盘/半自动盘前安全闸用） |

回测入口统一经 `build_history_fetcher()`（`src/interfaces/cli/_backtest_wiring.py`，`run_backtest.py` 兼容重导出）按配置 `data.history_fetcher` 构建，所有回测入口共用。

## 3. 三库格局（职责分离，严禁混用）

| | `data/market.duckdb`（行情特征底座） | `data/research.db`（投研实验与任务库） | `data/trading.db`（交易留痕账本） |
|---|---|---|---|
| 引擎 | DuckDB（列存） | SQLite (WAL) | SQLite (WAL) |
| 表 | instruments / bars / fundamental_snapshots / stock_features / fetch_meta / trade_calendar / st_status_periods | factor_verdicts / backtest_runs / research_jobs / schema_migrations | trading_cycles / execution_records / account_snapshots / position_snapshots / breaker_states / signal_snapshots / audit_logs |
| 写入方 | 仅显式数据维护 ETL（`quant data refresh`、`sync_*`、`backfill_*`、`repair_*`） | `factor-test` / 回测入库钩子 / 驾驶舱 `JobManager` 与删除端点 | 自动交易循环 / 受控下单 / 真实账户同步 |
| 访问类 | `MarketDataStore`（默认 `read_only=True`） | `ResearchStore`（`persistence/research_store.py`） | `TradingStore` + `Database`（`persistence/trading_store.py`, `database.py`） |

**DuckDB 约束（1130-storage-split 收口）**：
- 默认只读：`MarketDataStore(db_path)` 对文件路径默认 `read_only=True`，仅显式传 `read_only=False` 的 ETL 入口可申请写锁。
- 研究只读化：`quant factor-test` 默认纯只读装载 `market.duckdb`（不隐式跑 `ensure_*`），结果写入 `research.db`；仅显式加 `--refresh` 时才在线补缺口并在计算前释放写锁。
- 最小锁窗口：外部网络拉取（如 `sync_market_cap.py`）必须在无锁阶段完成，仅在最终 `UPDATE` 时开极短写连接。

**SQLite 约束（`research.db` 与 `trading.db` 共用）**：
- 开启 `PRAGMA journal_mode=WAL` + `synchronous=NORMAL` + `busy_timeout=5000`，支持多读单写并发无锁。
- 只读消费端用 sqlite URI `?mode=ro` 打开；两库物理隔离，研究侧清理或大 JSON 写入严禁触碰 `trading.db`。

## 4. 数据维护 CLI

```powershell
# 行情库刷新（只刷缺口，唯一常规写入口）与状态
python -m src.interfaces.cli.quant data refresh --start-date ... --end-date ...
python -m src.interfaces.cli.quant data status
# 因子判决（默认纯只读读 market.duckdb，判决入 data/research.db）
python -m src.interfaces.cli.quant factor-test --factors P0 --split-date 2024-06-30
```

日增量总市值由 `scripts/sync_market_cap.py` 按
Tushare `daily_basic.total_mv` → AkShare 东方财富 `总市值` → 新浪 `mktcap`
的顺序获取；三个来源必须保持“时点总市值（元）”语义。全部来源失败或新浪有效覆盖率
低于声明总数 95% 时退出 1，禁止回退 QMT 不稳定股本口径。

最新交易日特征覆盖门禁的分母是 `instruments` 中至少有 2 根 QMT bars 的可投资证券；
指数/基准只服务趋势闸，不要求写入股票特征。

特征列由 `feature_engine`（domain）计算、refresh 写入 `features` 表；新增因子
表达式前先确认字段在管道中真实存在（F10 毛利率字段缺失判决无效的教训，
factor-test 引擎字段存在性校验为登记债）。
