# 单元测试规范 (Testing Standards)

> 框架：pytest（+ pytest-mock）。测试代码质量必须等同甚至高于生产代码。

## 1. 核心原则 (FIRST)

- **Fast**: 测试秒级运行完毕。
- **Isolated**: 用例间绝对独立，禁止共享状态或依赖执行顺序。涉及 infrastructure 层
  的外部网络调用或 QMT 客户端连接，必须 Mock 拦截。
- **Repeatable**: 任何环境、任何时间运行结果完全一致。
- **Self-validating**: 只输出 Pass/Fail，禁止人工肉眼比对 print 日志。
- **Thorough**: 关键业务流（资金冻结、订单状态机、策略池状态机、熔断器状态机、
  盘前闸、预算闸）必须覆盖边界条件与异常分支。

## 2. AAA 结构 (Arrange-Act-Assert)

每个用例内部清晰划分三块，用空行或注释隔开：

1. `Arrange`: 准备数据/替身、实例化实体、设置初始状态。
2. `Act`: 调用被测方法。
3. `Assert`: 严格断言返回值或状态变化。

## 3. 语义化命名

- 测试文件、类、函数一律 `snake_case`。
- 函数命名公式：`test_<待测方法名>_<特定场景>_<预期行为>`。
- ❌ `test_order_logic()`
- ✅ `test_apply_trade_with_partial_fill_should_update_filled_volume_and_keep_submitted_status()`

## 4. DDD 分层测试策略

- **领域层**: 覆盖率目标 90%+。纯业务逻辑**完全不需要也不允许 Mock**。
  重点死磕 `Position` T+1、`Order` 状态机、`StrategyPoolEntry` 状态机、
  `CircuitBreaker` 状态机、`pre_trade_checks` 闸函数。
- **应用层**: 测业务流编排。完整 Mock/Fake 掉所有 Gateway，验证编排逻辑正确调用
  领域服务与基础设施。
- **基础设施层**: 测防腐层数据转换（QMT/Tushare 映射）与通知渠道适配。

## 5. 目录镜像映射

- 测试目录按**层与子域**镜像 `src/`；子域内部（entities/services/value_objects）
  允许扁平放置；文件名 `test_<源文件名>.py`。
- 例：`src/domain/account/entities/asset.py` → `tests/domain/account/test_asset.py`；
  `src/application/auto_trade_app.py` → `tests/application/test_auto_trade_app.py`。
- 例外：需要 `xtquant` SDK 的网关测试在 `tests/infrastructure/gateway/`（Windows 主环境下强制运行；非 Windows CI 才跳过），
  无 SDK 依赖的网关测试放 `tests/infrastructure/gateway_offline/`。

## 6. 测试工具约定

- 优先手写 `Fake` 对象替代 `MagicMock`，可读性与可维护性更高。
- 共享 fixture 放 `tests/conftest.py`。
- 测试替身的轮询/时钟类行为要防死循环：替身状态序列耗尽后应返回终态而非中间态
  （教训记录：`docs/feat/0611-closed-loop/2026-06-11-night-review.md`）。

## 7. 本机环境注记（纯 Windows 单一环境）

- 项目统一在 Windows 原生环境运行（WSL 已退出研发链条）。
- 运行命令：`python -m pytest tests/`（`tests/infrastructure/gateway/conftest.py` 在 Windows 下强制要求 `xtquant.xttrader` 可导入并全跑，禁止静默跳过）。
- 日常离线工程验收：`python -s scripts/verify_all.py --offline --frontend`
  （依赖一致性、ruff 全仓、文档治理、pytest 全量、前端产物哈希、vitest/typecheck）。
  不需生产数据/QMT 在线；`--skip-data` 为兼容别名。各 Python 子进程带 `-s`，
  排除用户级 site-packages；初次安装依赖需联网，离线不是进程网络沙箱。
- 默认 `verify_all.py` 保留只读生产数据质量门禁，缺库/过期退出 1，不自动刷新或创建库。
  工程通过与生产数据就绪分别显示，不能据离线工程通过启动实盘。
- `pyproject.toml` 已配置 `--basetemp=.pytest_tmp`（系统 Temp 下 pytest-of-* 目录
  ACL 损坏不可用，**勿改回**；`.pytest_tmp/` 已 gitignore）。统一验收入口会覆盖为本次独有的
  `.pytest_tmp_verify_*/pytest` 并自动清理；手工并行运行单测也必须显式使用不同临时目录。
- Windows 前端由 PowerShell + `npm.cmd` 执行，cwd 按仓库位置计算。若 Codex 沙箱拒绝 Vite
  缓存写入，申请本次验证权限并重跑，不更改系统执行策略，不将该次失败记成通过。
- pytest 末尾汇总行偶被终端吞掉，以 **exit code** 为准。
- 2026-09-13 测试隔离：factor CLI 测试必须替换 wiring/universe，禁止真实数据库/SDK；
  数据质量测试必须显式传临时 `ts_db_path`，不能让 SQL ATTACH 回退生产对照库。
  两处保留 fail-loud 哨兵，具体修复与证据见 `docs/feat/0913-offline-verification/`。
