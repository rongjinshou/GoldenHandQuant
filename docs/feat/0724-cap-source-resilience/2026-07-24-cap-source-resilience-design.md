---
id: ADR-0724-CAP-SOURCE-RESILIENCE
type: design
status: implemented
authority: decision-record
created: 2026-07-24
reviewed: 2026-07-24
supersedes: []
code_anchors:
  - scripts/sync_market_cap.py
  - src/infrastructure/persistence/cap_regime.py
  - src/infrastructure/persistence/data_quality.py
  - scripts/repair_latest_features.py
---

# 日增量总市值数据源韧性设计

## Context and scope

MC-1 已规定 `fundamental_snapshots.market_cap` 为时点总市值，并以
Tushare `daily_basic.total_mv` 为主源、AkShare 东方财富实时快照为兜底。
2026-07-24 影子盘实证同时遇到用户级 Tushare token 失效和东方财富远端断连；
07-24 QMT 行情/基本面刷新成功，但总市值门禁按设计 fail-closed，中止决策采样。

本专题只增加一个保持相同字段语义的第三数据源，并修复 Windows BAT 中文注释的
代码页噪声。不改变策略、选股、风控、交易模式、数据库 schema 或影子盘步骤顺序。

实施验收时另发现 `fetch_index_bars.py` 在主特征刷新之后补入中证1000指数 bar，
而特征覆盖门禁把指数误计为可投资股票。覆盖分母同步收敛为 `instruments` 内证券，
指数继续只服务趋势闸，不制造无意义的股票特征要求。

## Decision

数据源优先级调整为：

```text
Tushare daily_basic.total_mv
  → AkShare / 东方财富 stock_zh_a_spot_em.总市值
  → 新浪 Market_Center.getHQNodeData.mktcap
  → 全失败则退出 1，禁止回退 QMT 市值
```

新浪 `mktcap` 的公开响应单位为万元，进入系统前乘 `10,000` 转为元。代码使用响应中的
`sh` / `sz` / `bj` 前缀生成标准证券代码，不按数字首位猜交易所。

## Completeness and failure semantics

- 先读取新浪声明的 A 股总数，按每页 80 条拉完所有页；
- 只有正价格、正总市值且交易所前缀可识别的记录进入结果；
- 有效记录必须同时不少于 4,000 条且达到声明总数的 95%，否则整源判失败；
- 任一请求、解码或完整性异常均返回不可用，继续遵守全源失败时 fail-closed；
- 成功日志把来源明确记为 `sina`，不伪装成 AkShare 或 Tushare。

## Runtime evidence

2026-07-24 13:xx 只读探针：

- 新浪声明/返回 5,530/5,530 行，有效总市值 5,526 行，重复 0；
- 与本地 2026-07-10 `ts_daily_basic.total_share` 重叠 5,513 行；
- `新浪总市值 ÷ 新浪现价 ÷ Tushare 总股本` 的 1%/中位/99% 分位为
  `0.999341 / 1.000000 / 1.004790`；
- 平安银行、浦发银行、安徽凤凰三市场抽样的隐含股本比值均为 1.0。

因此该源提供的是总市值而非流通市值，量纲与 MC-1 口径一致。

## Boundaries and dependencies

网络获取继续由 interfaces 层的维护脚本拥有；纯数据库覆写规则仍由
`infrastructure.persistence.cap_regime.sync_latest_market_cap` 拥有。
不向 domain/application 引入 requests、AkShare 或新浪依赖，分层方向不变。

## Observability and operations

- 脚本输出最终选择的 source 和更新行数；
- 新浪失败信息与既有源一样截断输出，避免任务日志无限膨胀；
- 计划任务 BAT 保持逻辑不变，仅把注释改为 ASCII，避免 UTF-8 中文被 `cmd.exe`
  错拆为命令。
- 最新交易日特征覆盖率只统计 `instruments` 中的 QMT 证券；指数/基准 bars 不进入分母。

## Rejected alternatives

- 使用 QMT `TotalVolume × close`：MC-1 已实证该字段不是稳定总股本，会让策略定义漂移。
- 用 07-10 `total_mv` 原值顶到 07-24：忽略价格变化，不是时点总市值。
- 只做一次性人工写库：下一交易日会再次失败，且没有可重复测试的来源契约。
- 取消市值门禁：把外部源故障变成静默错误，不接受。

## Verification and rollback

- mock 网络测试覆盖单位、三市场代码、优先级、部分页失败和覆盖率不足；
- 生产只读探针验证覆盖率与隐含股本；
- 实跑 `sync_market_cap.py` 后运行数据质量门禁与 07-24 dry-run 影子链；
- 无 schema 迁移。代码回滚即可移除第三源；已写入的新浪总市值与既有字段语义一致，
  后续可由恢复后的 Tushare 主源再次覆写。

## Actual outcome

生产同步使用新浪源覆写 2026-07-24 共 5,196 行。影子循环
`20260724-133202-54c17c` 以 `dry_run` 完成：数据健康 `ok`、宇宙 5,212、
过滤后 2,238、信号 5、模拟提交 5、拒绝/失败 0、模拟金额 ¥143,356；
当日快照已落库，等待 15:10 收盘链做最终一致性比对。

全量验收通过：ruff、文档治理、pytest、前端新鲜度和数据质量均为 PASS；
最新交易日可投资股票特征覆盖为 5,197/5,197。
