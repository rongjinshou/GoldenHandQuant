---
id: PLAN-0913-RUNNER-ASOF-GUARD
type: plan
status: implemented
authority: decision-record
design: ADR-0913-RUNNER-ASOF-GUARD
created: 2026-09-13
reviewed: 2026-09-13
---

# T−1 边界修复执行计划

## Goal / Current state

交付一个离线可验收的缺陷修复。当前 None 被 Builder 解释成当日的漏洞已纯内存复现；
现存测试只覆盖正常 T−1 和 T−3 回退，未覆盖无历史分支。

## Architectural impact

应用层决策前提和故障留痕变化；domain API、依赖方向、状态机、数据库不变。
失败语义与回滚见 [设计](2026-09-13-runner-asof-guard-design.md)。

## Decision trace / Implementation slices

| 切片 | 验收与设计 | 实现及验证 |
|---|---|---|
| 1 红测 | AC-1/2/5；D-1/5 | 缺历史/无交集、有持仓、实盘 fault 反例 |
| 2 修复 | AC-1/2/3；D-1/2/3/4 | runner 守卫、LiveSignalService fault、修正夹具 |
| 3 回归 | AC-3/4/5 | T−3、alias、一致性、首日预热到次日成交、合法清仓 |
| 4 关闭 | 全部 | 独立审查、ruff、文档检查、运行结果与限制留痕 |

## Verification / Rollback

独立临时目录运行 pytest，测试不连接 QMT、不访问生产库；另做生产数据质量只读检查。
不安装依赖、不改变交易配置。
回滚仅涉及代码/测试/文档，数据与外部状态无需恢复。

## Closure

2026-09-13 已完成代码、回归和独立审查；无生产数据或外部状态变更，未提交 Git。

- 新增 16 个参数展开用例：修复前 **13 failed / 3 passed**（先修正一处测试使用的成交时间字段，
  再确认剩余失败均为预期业务反例）；修复后，新增用例与现存前视/实盘信号测试共 **41 passed**。
- 更广回归 **1524 passed / 1 warning**，明确排除下列两个既有问题文件，不能称全仓全绿。
  warning 为 joblib 无法查询物理核心数，自动使用逻辑核心数。
- ruff 全仓、前端产物哈希、文档治理检查、git diff --check 通过。
- 全仓仅收集测试时仍因 `test_sync_market_cap.py` 的 AkShare 顶层导入缺 `bs4` 失败；
  pip check 还报告缺 lxml / tushare。该文件 3 项测试未执行。
- `test_factor_test_cli.py` 的 4 项测试会通过真实 wiring 打开生产 DuckDB 写连接，故本轮未执行；
  不以提高权限绕过隔离问题。这是 D7 的未解决状态，不是本次 runner 回归失败。
- 数据质量只读检查仍在新鲜度项失败：行情最新 2026-07-28，滞后 47 天。
  其他检查的 PASS 不代表过期参考数据已更新；本轮没有恢复数据。
- 独立审查重新运行原始漏洞，以及合法清仓、alias、预热成交、缺历史中止回测，未发现阻断问题。

可复跑命令（Python 使用本机 goldenhandquant 环境；临时目录须独立，避免旧目录/并行测试冲突）：

```powershell
$taskPython = 'C:\Users\11492\.conda\envs\goldenhandquant\python.exe'
& $taskPython -m pytest tests/application/test_strategy_runner_fundamental_guard.py tests/application/test_strategy_runner_lookahead.py tests/application/test_live_signal_service.py -o addopts= -q -p no:cacheprovider --basetemp=.pytest_tmp_asof_recheck
& $taskPython -m pytest tests/ --ignore=tests/scripts/test_sync_market_cap.py --ignore=tests/interfaces/cli/test_factor_test_cli.py -o addopts= -q -p no:cacheprovider --basetemp=.pytest_tmp_asof_suite
& $taskPython -m ruff check src/ tests/ scripts/
& $taskPython scripts/check_frontend_fresh.py
& $taskPython scripts/check_docs.py
```

偏差：未运行会触发生产库写连接的统一全量链，改为独立执行上述安全组件并披露未通过项。
旧回测影响审计单独留债 ASOF-1，不重写历史报告、不据测试通过推断策略盈利。
