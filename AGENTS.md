# AGENTS.md

This file provides guidance to Codex (Codex.ai/code) when working with code in this repository.

## 项目概述

GoldenHandQuant — A 股量化交易系统（实盘 + 回测框架），基于 DDD 单体架构, python3.13。

## 环境配置

```bash
# 创建 conda 环境
conda create -n goldenhandquant python=3.13 -y

# 激活环境
conda activate goldenhandquant

# 安装项目依赖（基于 pyproject.toml）
pip install -e ".[dev,api]"
```

### WSL 环境特殊说明

在 WSL 中使用 xtquant（QMT SDK）需要调用 Windows 的 Python：

```bash
# Windows conda Python 路径
WIN_PYTHON="/mnt/c/Users/11492/.conda/envs/goldenhandquant/python.exe"

# 使用 Windows Python 运行需要 xtquant 的代码
$WIN_PYTHON your_script.py

# 使用 WSL Python 运行回测等不需要 xtquant 的代码
python -m src.interfaces.cli.run_backtest
```

**注意：** xtquant 是 Windows 特定的包，只能在 Windows Python 环境中使用。

## 常用命令

```bash
# 日常离线工程验收（依赖一致性/ruff/文档/全量pytest/前端哈希 + vitest/typecheck）
# -s 排除用户级包；无需生产数据/QMT在线，但不是网络沙箱
$WIN_PYTHON -s scripts/verify_all.py --offline --frontend
# 完整就绪检查：默认额外执行只读生产数据门禁，缺库/过期退出 1，不自动刷新
# --skip-data 是 --offline 的兼容别名；离线通过不代表研究/交易可以运行
$WIN_PYTHON scripts/verify_all.py

# 运行全部测试（gateway 测试已回归标准命令: Windows 下全跑,
# WSL 无 xtquant 时由 tests/infrastructure/gateway/conftest.py 优雅跳过）
python -m pytest tests/

# 运行单个测试文件
python -m pytest tests/domain/trade/test_order.py

# 运行单个测试用例
python -m pytest tests/domain/trade/test_order.py::TestOrder::test_submit_should_change_status_to_submitted

# 运行 ruff lint（src/tests/scripts 全部纳入门禁, 全仓 0 违规基线 2026-07-10）
ruff check src/ tests/ scripts/

# 执行回测
python -m src.interfaces.cli.run_backtest

# 多策略对比
python -m src.interfaces.cli.compare_strategies --strategies dual_ma,micro_value --plot

# F01 可投性回测（离线全市场 MicroValue, top_n 敏感性, 入库 backtest_runs; resources/backtest.yaml
# 配 DuckDBHistoryDataFetcher → 基本面/宇宙也走 market.duckdb 离线, 无需 QMT 在线; --quick 计时冒烟）
$WIN_PYTHON scripts/run_f01_investability.py            # 全窗口 + top_n {20,10,30}
$WIN_PYTHON scripts/f01_investability_report.py         # 等权覆盖池基准 + IS/OOS/回撤 对照

# 市场数据库维护（DuckDB, 只刷缺口; 需 Windows Python + QMT）
$WIN_PYTHON -m src.interfaces.cli.quant data refresh --start-date 2021-01-01 --end-date 2025-12-31
$WIN_PYTHON -m src.interfaces.cli.quant data status
# 数据质量门禁（NULL固化哨兵/新鲜度/对齐; 有 FAIL 退出码 1, 进验收链）
$WIN_PYTHON -m src.interfaces.cli.quant data status --check

# 交易所日历同步（trade_calendar 表, 含未来节假日→影子盘/时段闸前瞻; 年度维护:
# 每年 12 月重跑; 需 TUSHARE_TOKEN 环境变量; WSL 可跑; 设计 docs/feat/0711-tushare-asset/）
python scripts/sync_trade_calendar.py
# tushare 数据收割器（落独立 data/tushare.duckdb, 断点续传; 运行时系统零依赖 tushare）
python scripts/tushare_harvest.py --interface daily_basic --mode date --start 2020-01-01

# 市值口径（MC-1, 2026-07-12 起 market_cap=时点总市值, 原 QMT 口径备份于 market_cap_qmt）
python scripts/migrate_market_cap.py        # 历史迁移(幂等, 一次性已跑)
python scripts/sync_market_cap.py           # 日增量: 最新交易日覆写(tushare→东方财富→新浪,
                                            # 全部来源失败退出 1; 影子盘编排上午段自动跑)
python scripts/refresh_instrument_names.py  # instruments 名称对齐交易所最新名(C9 观察项配套)

# 因子判决（结果自动入库 factor_verdicts）
$WIN_PYTHON -m src.interfaces.cli.quant factor-test --factors P0 --split-date 2024-06-30

# 投研驾驶舱（http://127.0.0.1:8501/ui/, 可交互: 网页内直接跑回测/因子检验/数据刷新/ML,
# 任务页看实时日志; 交易侧保持只读, Web 永不下单）
# 前端=Vue3+Vite 工程(frontend/), 生产=FastAPI 托管构建产物 src/interfaces/api/static/(入库);
# dashboard 命令不变, 起服即读 static/ 已构建产物, 无需 node。设计: docs/feat/0704-frontend-framework/
$WIN_PYTHON -m src.interfaces.cli.quant dashboard

# 前端开发（Vue3+Vite+TS, Anthropic 品牌视觉 v5; 六页原生JS已迁移）
# 铁律: npm 一律 Windows 侧(powershell 包装), WSL 直跑会毒化 node_modules(preinstall 有 win32 守卫)
powershell.exe -NoProfile -Command "cd C:\Codes\GoldenHandQuant\frontend; npm run dev"      # Vite dev :5173, /api 代理→:8501, HMR
powershell.exe -NoProfile -Command "cd C:\Codes\GoldenHandQuant\frontend; npm run build"     # 构建→static/(入库)+写.build-stamp; 改前端后必跑
powershell.exe -NoProfile -Command "cd C:\Codes\GoldenHandQuant\frontend; npm run test"      # Vitest 组件/纯逻辑
powershell.exe -NoProfile -Command "cd C:\Codes\GoldenHandQuant\frontend; npm run typecheck" # vue-tsc; npm run lint = ESLint
$WIN_PYTHON scripts/check_frontend_fresh.py   # 漂移防线: frontend/src 改了没 build 则退出1(进验收链)
# 开发期读图自查: frontend/scripts/shot.py <route> 截 dev server(:5173)双主题图到 data/ui_dev_shots/

# 驾驶舱 UI 冒烟 + 截图（Playwright 无头浏览器; 6 页签 data-testid 锚点截图到 data/ui_screenshots/
# 供 Codex 读图自查; --deep 附加真提交一个小回测走完任务卡闭环; 需先起 dashboard; UI_BASE 环境变量可指 :5173）
# WSL 为 mirrored 网络, WSL 内 Codex 可直接 curl http://127.0.0.1:8501 打到 Windows 服务
$WIN_PYTHON scripts/ui_smoke.py --deep

# 影子盘每日编排（QMT 看护提醒→refresh→采样→收盘比对+净值; 2026-07-14 起日频半个月,
# 任务计划 GHQ-Shadow-Morning/PostClose 工作日 09:20/15:10 经 scripts/windows/shadow_*.bat 自动跑;
# 调仓语义仍按周二, 其余日主要看防御信号; 设计 docs/feat/0711-shadow-control/）
$WIN_PYTHON scripts/shadow_tuesday.py --force                 # 上午段(--force=非周二也采)
$WIN_PYTHON scripts/shadow_tuesday.py --force --post-close    # 收盘段
# 影子盘过程仪表（采样台账/G1 有效样本≥10 交易日含≥2 调仓周二/判据 G1-G7; 异常退出码 1; WSL 可跑）
$WIN_PYTHON -m src.interfaces.cli.quant shadow status --gate

# 实盘页·真实账户快照（只读: 读 QMT 真账户资产/持仓 → data/trading.db, 网页再读;
# 需 QMT 交易端「极简模式」登录; 账号自动枚举或设 QMT_ACCOUNT_ID; 绝不下单;
# --watch N 每 N 秒采样攒真实权益曲线）
$WIN_PYTHON scripts/sync_live_account.py
$WIN_PYTHON scripts/sync_live_account.py --watch 30

# 实盘页·纸面演示数据（离线重放 dry_run 流水, 无需 QMT, 仅供 UI 开发/演示, 非真账户!）
$WIN_PYTHON scripts/seed_paper_trading.py --yes   # 清空生产 data/trading.db 须显式 --yes; 演示请 --db 指向别的库

# 自动交易循环（dry-run 默认=纸面前向; 留痕入 data/trading.db; 需 QMT 客户端）
$WIN_PYTHON -m src.interfaces.cli.quant auto-trade --once --enable
# live 真单需三重确认: 配置 mode:live + enabled:true + CLI --live（运行手册:
# docs/feat/0611-closed-loop/2026-06-12-morning-runbook.md）
```

## 核心架构

**依赖方向（由外向内）**: `interfaces → infrastructure → application → domain`

### 四层职责

- **`src/domain/`** — 纯业务逻辑，只能使用 Python 标准库。定义实体、值对象、领域服务和外部依赖接口（gateway interface / Protocol 类）。子域包括 `account`、`trade`、`market`、`strategy`、`risk`、`backtest`、`portfolio`。
- **`src/application/`** — 用例编排层，协调领域对象与基础设施。例如 `BacktestAppService` 串联行情推进 → 策略信号 → 下单撮合 → 日终结算的完整回测循环。
- **`src/infrastructure/`** — 外部依赖具体实现。`gateway/` 是 QMT/xtquant 对接，`mock/` 是回测模拟网关，`visualization/` 是图表绘制。
- **`src/interfaces/`** — 系统入口。`cli/` 是命令行入口，`api/` 预留 FastAPI 路由。

### 关键模式：接口隔离

领域层只定义 `Protocol` 接口（如 `ITradeGateway`、`IMarketGateway`），具体实现在 infrastructure 层（如 `QmtTradeGateway`、`MockTradeGateway`）。应用层通过依赖注入接收具体实现，永远不直接依赖 infrastructure。

### 回测主流程（`BacktestAppService.run_backtest`）

1. 推进行情时间（`market_gateway.set_current_time`）
2. 获取当前 Bar 数据
3. 策略生成信号（`strategy.generate_signals`）
4. PositionSizer 计算目标数量 → 创建订单 → `trade_gateway.place_order`
5. 日终结算（撤销未成交单 + T+1 持仓释放）
6. 记录每日快照 → 生成 `BacktestReport`

### 关键领域实体

- **`Order`** — 订单状态机：`CREATED → SUBMITTED → (PARTIAL_FILLED) → FILLED / CANCELED / REJECTED`。买入量必须为 100 的整数倍。
- **`Position`** — 区分 `total_volume` 和 `available_volume`（T+1：当日买不可卖）。
- **`Asset`** — 区分 `available_cash` 和 `frozen_cash`，下单时冻结，成交/撤单时解冻。

### A 股交易成本（已内置于 MockTradeGateway 和 DailySettlementService）

- 佣金：双向万 2.5，最低 5 元
- 印花税：仅卖出，千 0.5
- 过户费：双向，十万分之一
- 滑点：买入上浮 0.1%，卖出下浮 0.1%
- 流动性限制：单笔不超过当日成交量 10%

## 代码规范

文档总入口是 `docs/README.md`；完整规范见 `docs/rules/`（按主题拆分，入口
`architecture.md` 含索引；写代码读 `coding-style.md`、写测试读 `testing.md`、
动 domain/网关读 `domain-rules.md`、动实盘链路读 `live-trading.md`、动数据层读
`data-layer.md`、新建/关闭设计文档读 `document-governance.md`）。找代码优先用 `rg`；
`codebase-map.md` 只是人工导航，失配时以代码为准并修订地图。核心要点：

- **Python 3.13+**：使用 `list[X]`、`dict[K,V]`、`X | None`（弃用 `List`、`Dict`、`Optional`）
- **Dataclass**：实体/值对象使用 `@dataclass(slots=True, kw_only=True)`
- **状态机**：优先使用 `match/case` 语法
- **Domain 红线**：`src/domain/` 允许纯计算库（numpy/pandas/scipy，无 I/O、无网络、无全局状态）；仍禁止数据源 SDK（xtquant/tushare）、存储引擎（duckdb/sqlite 包装）、Web 框架、可视化、ML 训练库（变更记录：`docs/feat/0611-market-data-store/`）
- **测试**：pytest + AAA 模式；domain 层测试不需要 mock；测试文件命名 `test_<源文件名>.py`，目录结构与 `src/` 镜像映射
- **QMT/xtquant**：获取 K 线必须用 `get_market_data_ex()`（禁用旧版 `get_market_data()`），必须指定 `dividend_type='front'`

## 文档与计划治理

专题文档存放在 `docs/feat/`，目录格式为：

```
docs/feat/MMDD-feature-name/
  └── YYYY-MM-DD-feature-name-design.md
  └── YYYY-MM-DD-feature-name-plan.md
```

示例：`docs/feat/0520-agent-team-v2/2026-05-20-agent-team-v2-design.md`

- `docs/catalog.yaml` 是专题状态（active/implemented/superseded/archived）的单一真相源；
  不得因旧正文仍写“待评审”或引用 Claude/Superpowers 就把它当成当前任务。
- 复杂、跨层、数据迁移或实盘安全任务使用根目录 `PLANS.md`；SPEC 讲需求，
  Design/ADR 讲架构取舍，Plan 只讲实施与验证。
- 新建专题必须登记 catalog；完成后更新 catalog、`decision-log.md`，涉及债务时同步
  `debt-ledger.md`，然后运行 `scripts/build_docs_index.py` 和 `scripts/check_docs.py`。
- 可复用文档治理流程由仓库 Skill `.agents/skills/ghq-doc-governance` 提供；
  Skill 只保存流程，不复制项目架构事实。
