---
id: PLAN-0913-OFFLINE-VERIFICATION
type: plan
status: implemented
authority: decision-record
design: ADR-0913-OFFLINE-VERIFICATION
created: 2026-09-13
reviewed: 2026-09-13
---

# 离线验收恢复执行计划

## Goal / Current state

恢复一条可重复的工程验收命令。当前已确认 CLI 单测会打开生产库，数据质量单测会默认
ATTACH 生产对照库；新浪脚本顶层 AkShare 初始化阻塞测试收集；环境有缺失依赖，
统一脚本复用旧临时目录、硬编码前端路径，缺数据文件还会显示通过。

## Architectural impact / Decision trace

仅调整脚本依赖、测试隔离与验收失败语义；无业务数据/交易状态迁移。
边界与回滚按 [设计](2026-09-13-offline-verification-design.md)。

| 切片 | 需求 / 决策 | 实施与验证 |
|---|---|---|
| 1 | AC-1/2；D-2 | 两组测试隔离，先以路径/构造哨兵复现，再全文件回归 |
| 2 | AC-3；D-3/5 | 解析器显式依赖、格式/失败回归、补齐本机缺失依赖并 pip check |
| 3 | AC-4/5/6；D-1/4/5 | 验收入口回归，离线模式、缺库/缺命令失败、临时目录、动态前端路径 |
| 4 | 全部 | 独立审查、两次完整离线验收、默认数据门禁结果、文档闭环 |

## Verification / Rollback

全部测试使用 mock、内存或临时数据库；不启动 sync_market_cap 的生产写入口。
前端只运行现有测试/类型检查，不重构 UI，不修改 node 或 PowerShell 安全策略。
环境安装仅补缺；如安装被权限/网络阻塞，记录阻塞，不以忽略测试换取全绿。

## Closure

2026-09-13 已完成，未提交 Git。上个切片 runner 修复保持原样，本轮不扩展策略功能。

### 实际交付与反例

- CLI 测试：原 4 项均在真实 store 构造前被哨兵拦截；修复后 4 项全部通过，
  覆盖非空内存判决入库、向量/对象数据流与原参数转发；数据库/SDK 尝试在 teardown 复核。
- 质量检查测试：安全红测 7 failed / 2 passed，失败全部发生在生产 ATTACH 之前；
  8 次调用显式指定临时对照路径，9 项全部通过。跨源 PASS/FAIL/SKIP 仍用临时库验证。
- 新浪脚本：导入解耦反例修复前 1 failed / 8 passed，修复后 9 项通过。
  新旧解析器对标准 JSON、单引号/裸字段、注释/尾逗号、空列表的结果一致；
  没有初始化 AkShare 或访问行情服务。保留分页、单位和最低覆盖数测试。
- 统一入口：17 项新契约先红后绿，独立审查后再补普通进程退出 0/7 的 2 项测试，
  共 19 项；覆盖别名、默认缺库/数据失败、命令启动异常、重复临时目录、清理失败与 Windows cwd。

### 完整验收证据

- `verify_all.py --offline --frontend` 连续两次成功，均为 **1556 后端测试通过、
  59 个前端测试文件 / 715 项通过**；无 `--ignore`、无新增 skip。
  两次 pytest 用时 31.30s / 32.74s，前端用时 6.13s / 12.21s；
  依赖一致性、Ruff、文档治理、前端产物哈希与类型检查均通过。
- 另跑默认 `verify_all.py`：1556 passed / 1 warning，工程链通过，
  **数据质量失败，总退出 1**。行情/基本面/特征仍止于 2026-07-28，
  新鲜度滞后 47 天。未降低门槛；其余检查通过不能证明旧对照数据已刷新。
- 正常沙箱首次前端因 `.vite-temp` 写入 EPERM 失败，整链正确返回 1；
  经授权以相同命令在沙箱外重跑并完成上述两次成功。没有更改 PowerShell/Node 安全设置。
  受限环境的 joblib 物理核心探测产生 1 条 warning 并回退逻辑核心；未屏蔽告警。
- 完整验收前后 `market.duckdb`、`tushare.duckdb`、`trading.db` 的 SHA256 均一致。
  未刷新数据、读取账户内容、发单、改交易配置或创建定时任务；仅安装依赖时访问包仓库。
- 独立审查覆盖测试隔离、解析兼容、验收失败语义与数据入口的只读装配；未发现阻断项。
  实测 PowerShell 原生命令非零/命令不存在均传出非零退出码。

### 环境修复与可复跑入口

本机 Python 3.13.13，环境 `goldenhandquant`。排除用户级包后补入：
demjson3 3.0.6、beautifulsoup4 4.14.3、lxml 6.1.0、tushare 1.4.29，
及其缺失依赖 bs4 0.0.2、simplejson 4.1.2、soupsieve 2.9.2、websocket-client 1.9.2。
未升级已有包；项目 editable 元数据已刷新，`python -s -m pip check` 无冲突。
此前三个主要缺包实际只在用户级目录存在，不能当作项目环境已齐全。

在仓库根目录、Windows PowerShell 中运行（已激活项目环境）：

```powershell
python -s scripts/verify_all.py --offline --frontend
python -s scripts/verify_all.py  # 默认数据门禁仍预期失败，直到另行恢复数据
```

首次配置使用 `python -s -m pip install -e ".[dev,api,ml]"`；需要 Windows QMT 网关测试时
另外安装 qmt extra，需要东方财富兜底源时安装 market-data extra。前端依赖须在 Windows 安装。
这些是配置步骤，不是离线验收会自动执行的操作。

### 偏差与剩余边界

相对最初仅修 D7，额外修复了审查发现的质量测试 ATTACH 泄漏；未引入通用网络/数据库代理。
工程测试隔离不等于全进程网络沙箱，原生 SDK 导入和本地微脚本子进程仍按现有测试契约运行。
没有 Python 全锁版本重建保证；新机器安装与生产数据恢复不是本次通过所证明的事实。
下一切片仍是隔离的同口径 F01 基线与 ASOF-1 历史影响核查；本轮没有启动它或重判策略收益。
