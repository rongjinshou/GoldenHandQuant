---
id: ADR-1130-CONFIG-AND-WIRING
type: design
status: implemented
authority: decision-record
created: 2026-11-30
reviewed: 2026-11-30
supersedes: []
code_anchors:
  - src/infrastructure/config/settings.py
  - src/interfaces/cli/_backtest_wiring.py
  - src/interfaces/cli/commands/config_cmd.py
  - src/interfaces/cli/run_backtest.py
  - src/interfaces/cli/commands/backtest.py
  - src/interfaces/cli/compare_strategies.py
  - src/application/backtest_app.py
---

# 配置强类型化（Pydantic v2）与回测统一装配工厂收口

## 范围与验收需求

项目配置模块 `src/infrastructure/config/settings.py` 长期通过两套手工 `.pop()` 字典拆解函数（`load_backtest_config` 与 `load_trading_config`）构造嵌套 dataclass（债务 `TD-07`）：既在原地修改输入字典，又对拼写错误的 YAML 键缺乏统一门禁，历史上曾发生 `load_trading_config` 漏解析整段 `risk` 配置导致实盘通知静默失效的线上级缺陷。与此同时，三处回测 CLI 入口（`run_backtest.py`、`commands/backtest.py`、`compare_strategies.py`——后者同时承载驾驶舱网页回测任务）各自复制了约 60 行基础设施装配逻辑，且存在实质性行为分叉：三处入口均忽略了 `backtest.yaml` 中的 `position_sizing.type: EqualWeightSizer` 而静默回退 `FixedRatioSizer(0.2)`，`compare_strategies.py` 还漏传了 `risk_settings` 与风控指数 `index_symbol`，且 `--params` 字符串参数未做数值类型转换。

本次在不改变领域层纯度与既有调用方构造签名的前提下，完成配置 Schema 强类型化与回测装配根收口。

| 验收项 | 必须满足的行为 |
|---|---|
| AC-1 | `pyproject.toml` 核心依赖显式声明 `pydantic>=2.0`；`settings.py` 全部配置模型迁至 Pydantic v2 `BaseModel`（`extra="forbid"`, `validate_assignment=True`），支持空文件/空配置段（`None -> {}`）与无副作用递归 `${ENV_VAR}` 展开，对未知字段与越界核心参数（如非正 `initial_capital`、非法 `auto_trade.mode`）立即抛出 `ValidationError`；`load_backtest_config` 与 `load_trading_config` 收敛为同一 `load_app_settings` 实现，核销 `TD-07` |
| AC-2 | 仓库内全部真实配置文件（`resources/backtest.yaml`、`resources/backtest.yaml.example`、`resources/backtest_multi_factor.yaml`、`resources/trading.yaml`）在 `extra="forbid"` 严格模式下零报错通过；新增 `quant config check` 子命令，支持按需校验回测/实盘/指定 YAML 文件并在失败时以退出码 `1` 报告精确字段路径 |
| AC-3 | `src/interfaces/cli/_backtest_wiring.py` 升级为回测唯一装配根（统一管理配置加载回退、`build_history_fetcher`、`StockStatusRegistry`、按配置构建 `EqualWeightSizer`/`FixedRatioSizer`、截面基本面与宇宙装载、含风控指数的 `data_symbols` 组装、`prepare_data` 连接释放与 `store_backtest_reports`）；`run_backtest.py` 保留 `build_history_fetcher` 与 `store_backtest_reports` 兼容重导出 |
| AC-4 | `BacktestAppService` 支持可选 `cross_section_sizer` 以便同轮对比时序策略（`FixedRatioSizer`）与截面策略（`EqualWeightSizer`）互不串味；`run_backtest.py`、`commands/backtest.py`、`compare_strategies.py`（及 `commands/compare.py`）全部接入统一装配工厂并补齐 `risk_settings`、风控指数与 `--params` 数值解析 |

## 架构决策与边界

- **D-1（Pydantic 边界严格限定在 `infrastructure` 与 `interfaces`）**：遵循 DDD 分层红线，`src/domain/` 保持零外部框架依赖，`src/application/` 顶层不导入 `src/infrastructure/`（仅 `TYPE_CHECKING` 引用类型注解）。`settings.py` 各配置类继承共享 `_SettingsBase(BaseModel)`，保持与原 `@dataclass(kw_only=True)` 完全一致的关键字构造与属性访问契约。
- **D-2（严格未知键拦截 + 存量配置全兼容）**：开启 `extra="forbid"` 拦截 YAML 键名拼写错误（如 `inital_capital`、`per_order_cap`）；针对生产 `resources/trading.yaml` 存量顶层 `trading:` 段与 `live_trade.strategy_params` 可选段，显式建模 `TradingSectionSettings` 与 `LiveTradeSettings.strategy_params`，消除原手工 `live_trade_data.pop("strategy_params", None)` 的黑盒丢弃逻辑。
- **D-3（单策略与截面策略双轨 Sizer 装配）**：`EqualWeightSizer` 是面向截面组合批量再平衡（`calculate_targets`）的仓位器，而时序单标的策略（`SingleStrategyRunner`）逐信号调用 `calculate_target`。当配置声明 `position_sizing.type == "EqualWeightSizer"` 时，统一装配器为截面策略注入 `EqualWeightSizer`，同时保留 `FixedRatioSizer` 供同场对比的时序策略使用，彻底修复 CLI 与驾驶舱回测截面策略此前静默退化为 `FixedRatioSizer(0.2)` 的历史断层。
- **D-4（装配根归位 `interfaces/cli/_backtest_wiring.py`）**：因装配根需同时连接 `MockMarketGateway`、`MockTradeGateway`、`DuckDBHistoryDataFetcher`、`ResearchStore` 与 `BacktestAppService`，按依赖方向置于最外层 `src/interfaces/cli/_backtest_wiring.py`，既满足 `test_layer_purity.py` 门禁，又让 `run_backtest`、`quant backtest`、`compare_strategies` 与 `quant compare` 共享单一事实来源。

## 迁移、可观测性与回滚

- **平滑兼容**：所有现有 `Settings` 类名、字段名、默认值以及 `load_backtest_config`/`load_trading_config`、`run_backtest.build_history_fetcher`/`run_backtest.store_backtest_reports` 导出路径全部保持不变。
- **可观测门禁**：`python -m src.interfaces.cli.quant config check` 可在盘前或修改 YAML 后一键校验配置合法性并打印关键参数摘要。
- **回滚**：无数据库 Schema 变更；直接回退本次 Git 提交即可恢复原实现。

实施分片与交付证据见 [执行计划](2026-11-30-config-and-wiring-plan.md)。
