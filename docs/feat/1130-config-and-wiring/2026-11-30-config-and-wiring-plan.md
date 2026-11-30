---
id: PLAN-1130-CONFIG-AND-WIRING
type: plan
status: implemented
authority: decision-record
design: ADR-1130-CONFIG-AND-WIRING
created: 2026-11-30
reviewed: 2026-11-30
---

# 配置强类型化与回测统一装配工厂执行计划

## Goal

将 `src/infrastructure/config/settings.py` 重构为基于 Pydantic v2 的强类型严格校验配置模型（核销债务 `TD-07` 并提供 `quant config check` 校验命令），同时将散落在三处回测 CLI 入口的重复装配逻辑收口至 `src/interfaces/cli/_backtest_wiring.py`，补齐截面策略 `EqualWeightSizer`、风控配置与 `--params` 数值解析的一致性。

## Current state

- `pyproject.toml` 未在核心依赖中声明 `pydantic>=2.0`（仅随 `fastapi` 间接安装）。
- `settings.py` 使用 24 个 `@dataclass` 加两段手工 `.pop()` 字典拆解函数，原地修改字典且不拦截未知配置键。
- `run_backtest.py`、`commands/backtest.py`、`compare_strategies.py` 重复编写基础设施构建代码，且均未按 `position_sizing` 配置注入 `EqualWeightSizer`；`compare_strategies.py` 额外缺失 `risk_settings` 与风控指数装载；`commands/compare.py` 仍为占位桩。

## Architectural impact

- 受影响层/子域：`pyproject.toml`、`infrastructure/config`、`application/backtest_app`、`interfaces/cli`。`domain/` 层零改动。
- 依赖方向是否变化：不变（严格保持 `interfaces → infrastructure → application → domain`）。
- Protocol / schema / 状态机是否变化：无数据库 Schema 变更；`AppSettings` 及子模型启用 `extra="forbid"` 与关键边界校验；`BacktestAppService` 增加向后兼容的可选参数 `cross_section_sizer`。
- 失败语义、迁移和回滚：见 [设计文档](2026-11-30-config-and-wiring-design.md)。

## Decision trace

| 验收项 | 设计决策 | 实现位置 | 验证 |
|---|---|---|---|
| AC-1 | D-1, D-2 | `pyproject.toml`, `src/infrastructure/config/settings.py` | `tests/infrastructure/config/test_settings.py`, `tests/infrastructure/config/test_auto_trade_settings.py` |
| AC-2 | D-2 | `src/interfaces/cli/commands/config_cmd.py`, `src/interfaces/cli/quant.py` | `tests/infrastructure/config/test_settings.py`, `tests/interfaces/cli/test_quant.py` |
| AC-3 | D-3, D-4 | `src/interfaces/cli/_backtest_wiring.py`, `src/interfaces/cli/run_backtest.py` | `tests/interfaces/cli/test_backtest_wiring.py`, `tests/interfaces/cli/test_run_backtest_store.py` |
| AC-4 | D-3, D-4 | `src/application/backtest_app.py`, `src/interfaces/cli/commands/backtest.py`, `src/interfaces/cli/compare_strategies.py`, `src/interfaces/cli/commands/compare.py` | `tests/interfaces/cli/test_backtest_wiring.py`, `tests/interfaces/cli/test_compare_strategies.py`, `tests/architecture/test_layer_purity.py` |

## Implementation slices

1. **Slice 1：Pydantic v2 强类型配置重构与 `quant config check`**
   - 在 `pyproject.toml` 补入 `pydantic>=2.0`；重构 `settings.py` 为 `_SettingsBase(BaseModel)`，合并 `load_app_settings`，补齐 `TradingSectionSettings`、`PositionSizingSettings` 扩展参数与 `LiveTradeSettings.strategy_params`；实现 `quant config check` 子命令并编写未知键拦截、空段容错、环境变量替换及真实 `resources/*.yaml` 全通过单测。
2. **Slice 2：回测统一装配工厂 `_backtest_wiring.py` 收口与三处入口对齐**
   - 在 `BacktestAppService` 补充可选 `cross_section_sizer`；在 `_backtest_wiring.py` 收口 `build_history_fetcher`、`store_backtest_reports`、`build_sizers_from_settings`、`parse_strategy_params`、`assemble_backtest_runtime` 与 `prepare_backtest_data`；重构 `run_backtest.py`、`commands/backtest.py`、`compare_strategies.py` 与 `commands/compare.py`，保留旧导入兼容并补充装配契约测试。
3. **Slice 3：全量验收、债务核销与结项归档**
   - 运行 `quant config check` 与 `python -s scripts/verify_all.py --offline --frontend`；更新 `debt-ledger.md`（核销 `TD-07`）、`decision-log.md`、`catalog.yaml` 与专题结项记录，清理缓存并提交推送。

## Verification

- 针对性测试：`test_settings.py`、`test_auto_trade_settings.py`、`test_quant.py`、`test_backtest_wiring.py`、`test_compare_strategies.py`、`test_run_backtest_store.py`、`test_layer_purity.py`。
- 配置实测：`python -m src.interfaces.cli.quant config check`。
- 全量门禁：`python -s scripts/verify_all.py --offline --frontend`。

## Rollback

直接回退本次 Git 提交即可恢复原 dataclass 配置加载与回测 CLI 代码。

## Closure

2026-11-30 全部切片实施并验收通过：

- **实际交付**：
  1. `pyproject.toml` 核心依赖显式补齐 `pydantic>=2.0`；`src/infrastructure/config/settings.py` 全部配置类迁至 `_SettingsBase(BaseModel)`（`extra="forbid"`, `validate_assignment=True`），支持空段 `None -> {}` 与纯函数 `${VAR}` 展开，合并 `load_app_settings()` 并正式核销技术债 `TD-07`。
  2. 新增 `python -m src.interfaces.cli.quant config check` 子命令，本机 `resources/backtest.yaml`、`resources/backtest.yaml.example`、`resources/backtest_multi_factor.yaml`、`resources/trading.yaml` 全部在严格 Schema 下校验通过。
  3. `src/interfaces/cli/_backtest_wiring.py` 升级为回测唯一装配根，`BacktestAppService` 支持可选 `cross_section_sizer` 双轨仓位器，`run_backtest.py`、`commands/backtest.py`、`compare_strategies.py` 与 `commands/compare.py` 全部收敛复用，修复了此前 CLI/驾驶舱截面回测静默退化为 `FixedRatioSizer` 以及 `compare_strategies` 漏接风控配置与 `--params` 数值转换的问题。
- **偏差与回滚**：无计划偏离；无需数据迁移，回退代码提交即可恢复旧实现。
