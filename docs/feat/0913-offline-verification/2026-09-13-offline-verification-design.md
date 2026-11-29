---
id: ADR-0913-OFFLINE-VERIFICATION
type: design
status: implemented
authority: decision-record
created: 2026-09-13
reviewed: 2026-09-13
code_anchors:
  - scripts/verify_all.py
  - scripts/sync_market_cap.py
  - tests/interfaces/cli/test_factor_test_cli.py
  - tests/infrastructure/persistence/test_data_quality.py
---

# 离线工程验收与生产数据就绪分离

## 范围与验收需求

第二个重启切片：恢复可重复执行的完整工程验收，不刷新生产数据、不连接 QMT、不启用交易，
不开始策略重判。本次不改变 DDD 分层、数据库 schema、市值口径或交易安全闸。

| 验收项 | 必须满足的行为 |
|---|---|
| AC-1 | factor-test CLI 的 4 项测试全部使用隔离装配，并验证参数转发、向量/对象路径与判决写入；真实 store/SDK 哨兵不得触发 |
| AC-2 | 数据质量普通单测显式指定临时对照库路径；禁止默认 ATTACH 本机生产 tushare.duckdb |
| AC-3 | 新浪解析不初始化 AkShare；保留宽松 JSON、单位转换、分页和覆盖率防线，坏响应整源失败 |
| AC-4 | --offline（兼容 --skip-data）执行全部工程检查，不访问生产数据质量入口，明确标记生产数据未验证 |
| AC-5 | 默认验收保留只读数据门禁；缺库、过期、命令缺失或任一检查失败必须非零，不能显示全绿 |
| AC-6 | pytest 临时目录每次独立；前端命令不依赖固定仓库路径，不放松系统脚本执行策略 |

## 决策、边界与替代方案

- D-1：`verify_all` 是聚合入口，不是数据修复器。工程结果与数据结果分别汇总；
  离线成功仅表示工程链通过，默认模式仍要求数据质量成功。无数据库由静默跳过改为失败。
- D-2：修复泄漏的测试依赖，在具体边界保留 fail-loud 哨兵。DuckDB 的 SQL ATTACH
  也能读外部文件，不能仅 mock connect 就声称隔离。离线模式不是进程/原生扩展网络沙箱，
  新测试仍须按测试规范隔离 I/O；不为本切片新造通用 SQL 代理或网络沙箱。
- D-3：新浪只需要宽松 JSON 解析，显式依赖独立 `demjson3`，不再从 AkShare 内部导入。
  requests 也显式声明；AkShare 作为东方财富可选源延迟导入，按既有异常边界回退。
  不改源顺序、万元转元、最低 4000 条与 95% 覆盖率。拒绝 strict json.loads（格式不兼容）
  和 JS eval（执行供应商内容）。候选 API 与许可依据：[demjson3 官方包页](https://pypi.org/project/demjson3/)。
- D-4：验收每次在仓库内创建独立临时父目录，pytest 使用其子目录，结束清理本次目录；
  不复用或删除旧 `.pytest_tmp`。前端用 Windows PowerShell 调用 npm.cmd、动态 cwd，
  避开 npm.ps1 的执行策略限制；非 Windows 请求前端检查须明确失败。
- D-5：缺失可执行程序、临时目录创建/清理异常均记录失败并保留汇总，不伪装通过。
  仅安装本机已声明的缺失依赖与新增解析器，不升级整套环境、不修改全局安全设置。
  各 Python 子进程显式加 `-s` 排除用户级包，工程链增加 `pip check` 检查依赖一致性；
  `market-data` extra 声明可选 AkShare 源，未安装时仍按既有回退语义处理。

## 验证、可观测性与回滚

先用边界哨兵复现两处测试泄漏，新增验收入口反例，再补实现。解析器使用合成标准/非标准响应
与本机旧解析器纯内存对照，不请求供应商。完成后运行完整后端、前端测试/类型检查、依赖一致性检查，
重复离线链确认；默认链应如实报告生产数据过期，不据此刷新生产库。

代码回滚只需撤回本切片代码/测试/文档；依赖新增保留安装清单，可单独卸载新增包，
不迁移或回滚任何生产数据。环境不是锁版本重建，本次验收不证明任意新机器位级可重复。
实际结果、偏差和剩余风险见 [执行计划](2026-09-13-offline-verification-plan.md)。
