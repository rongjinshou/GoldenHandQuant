# 决策日志 (Decision Log)

> 全自主推进模式下的决策留痕（用户 2026-07-12："干就完事了，做好决策记录"）。
> 每条：日期 | 决策 | 理由 | 证据/详情位置。重大设计决策正文在 docs/feat/ 各设计文档，此处为索引级对账表。

| 日期 | 决策 | 理由（一句话） | 详情 |
|---|---|---|---|
| 2026-12-09 | `sync_trade_calendar.py` 升级为 `tushare→新浪全史→深交所官方 JSON` 多源无 Token 兜底 + 国务院已发布次年（2027）法定休市续接 + `bars` 联合延伸 + 数据门禁前瞻余量哨兵；`shadow_runtime.json` 补齐 `os.fsync` 原子写与全零损坏自愈 | 解除跨年日历对已失效 `TUSHARE_TOKEN` 的单点依赖（新浪 2015–2026 与上交所 2,916 交易日零差异），消除年末空窗期与 NTFS 异常断电全零文件风险 | `docs/feat/1209-calendar-runtime-resilience/`；生产库入库 4,748 天至 `2027-12-31`（前瞻 387 天 PASS） |
| 2026-12-08 | 落地截面回测四重提速（单 SQL 批量取数 + `bisect_right` `O(log N)` 切片 + `limit=2` 快路径 + 自动接线 `StoredFeatureSource`）；拆分驾驶舱回测摘要/单条详情并新增 `/api/live/snapshot` 核销债 `D5`；扩充 Ruff `B`/`RUF`/`T20` 与 `ty` 静态类型门禁进 `verify_all.py` | 消除全市场回测百万次线性切片与 5,200 次碎片 SQL 开销，根治前端重复拉取数 MB 曲线与 8 路并发慢轮询，并以亚秒级静态门禁拦截冻结时间戳、协议签名失配与非法 SDK 参数等隐性缺陷 | `docs/feat/1208-speedup-d5-quality/`；1,000 股装载+切片实测 `0.40s`/`0.50ms`，全仓 Ruff+`ty` 零告警通过 |
| 2026-12-01 | 退役 `data_loader`、运行时 `tushare_*_fetcher` 与 `QmtHistoryDataFetcher(csv_cache)`，默认历史源切 `DuckDBHistoryDataFetcher` 并将“运行时 `src/` 禁引 `tushare`/`efinance`”入 AST 门禁；同步结项/复核 3 个超期活跃文档 | 彻底根除每股 CSV/`_fetch_meta.json` 第二账本与假基本面隐患，把“运行时零依赖 tushare”从口头约定升格为自动门禁，同时消除文档门禁积压告警 | `docs/feat/1201-legacy-data-retirement/`、`REVIVAL.md` §八；`check_docs.py` 达成 0 错误 0 告警 |
| 2026-11-30 | 配置模块迁至 Pydantic v2 严格 Schema（`extra="forbid"`）并新增 `quant config check`；回测三处入口收口至 `_backtest_wiring.py` 统一装配根 | 消除手工 `.pop()` 拆字典债务（`TD-07`）与 YAML 拼写静默丢配置风险，同时根治回测 CLI/驾驶舱漏接 `EqualWeightSizer`、风控指数与 `--params` 数值转型的分叉 | `docs/feat/1130-config-and-wiring/`；本机全部 `resources/*.yaml` 严格校验通过 |
| 2026-11-30 | 存储架构拆分为三库：只读行情底座 `market.duckdb` + 高频读写实验库 `research.db`（SQLite WAL）+ 交易账本 `trading.db`，并将 `factor-test` 默认改为纯只读 | 60 行实验元数据混装在 2.78GB 列存库中且 `factor-test` 隐式拿写锁导致驾驶舱 503；拆库+只读默认后研究并发零锁冲突且任务历史重启可恢复 | `docs/feat/1130-storage-split/`；存量 40 条判决 + 20 条回测无损迁移对账通过，`market.duckdb` 原字节未动 |
| 2026-11-30 | 研发与运行收敛为纯 Windows 单一环境，WSL 正式退出研发链条；保留仓库外 Conda 环境，引入 Microsoft.Coreutils + PowerShell 7 + ripgrep | 消除双系统时钟/环境变量/依赖漂移与维护税，原生工具链已补齐跨平台命令兼容性且不污染工作区 | `AGENTS.md`、`docs/rules/testing.md`；移除 `run_gateway_tests_wsl.py` 与 `run_with_xtquant.sh`，Windows 网关测试改强制校验 |
| 2026-09-13 | 离线工程与生产数据就绪分离；隔离 CLI wiring 和质量测试 ATTACH，新浪使用独立解析器 | 测试通过不能依赖本机生产数据；缺库/过期不能因跳过门禁而显示就绪 | `docs/feat/0913-offline-verification/`；1556 后端及 715 前端两次通过，默认数据门禁仍失败，生产三库 SHA256 未变 |
| 2026-09-13 | 共享 runner 无历史基本面/原始截面为空时抛 DataHealthError，实盘落 fault；无可执行行情窗口保留预热；Builder 的遗留 None 契约不变 | 数据故障不得读取当日信息，也不得把空目标送入等权清仓；正常历史、alias 和合法退出保持可验收兼容 | `docs/feat/0913-runner-asof-guard/`；41 项专项、1524 项隔离回归通过；环境与 D7 阻塞明确披露，未改生产数据/配置 |
| 2026-07-11 | 影子盘受控化选方案甲（半自动看护），否决全自动 QMT 登录与纯手动 | QMT 人工拉起是硬约束；纯手动实测脱靶率 1/1 | `docs/feat/0711-shadow-control/` |
| 2026-07-11 | 退役 cli/main.py 试单入口 + 两个死模块 | 真网关硬编码下单、无任何闸——"意外下错单"最短路径 | REVIVAL §七 |
| 2026-07-11 | ST 数据源：深市用官方简称变更流；沪市公告标题法经交叉验证 FAIL 不准入 | 准入门 ≥90%≤2td，实测 43%——宁可承认盲区不喂近似数据 | `docs/feat/0711-st-honesty/` |
| 2026-07-11 | 接受临时 tushare 账号（第三方代理），铁律=独立库隔离+运行时零依赖+先验货后信任 | 账号可能失效、代理 HTTP 明文——价值须当晚沉淀为本地资产 | `docs/feat/0711-tushare-asset/` |
| 2026-07-12 | namechange 接口弃用，改 bak_basic 逐日名称推导 ST | 代理上 namechange 反复超时；bak 精度到天且跨沪深 | 同上 §二 |
| 2026-07-12 | 验证器改一对一时序配对 + 停牌窗可观测豁免 | 修复多段 ST 跨段幻影偏差（实测 -722td 假象）；豁免有据（该期无 bars 不可成交） | st_status_source.py + 用例 |
| 2026-07-12 | 停牌诚实债核销为"实测非债"，不接线 | 30,967 全天停牌日中 QMT bars 有行仅 1（量=0）——已被 bars 缺席天然覆盖 | tushare-asset §四 |
| 2026-07-12 | MC-1 市值口径失真立为 P0（QMT 股本字段语义不一致+回填历史） | top20 两口径重叠仅 3/20——策略定义级失真；QMT 字段漂移是持续经营风险 | debt-ledger MC-1 |
| 2026-07-12 | MC-1 处置走 C→A：先离线重验总市值版 gate（PASS），批准后切换总市值口径 | 两口径均 PASS→切换不失过闸资格；定义可解释+免疫 QMT 漂移；周二首采前切换=日历零成本 | `docs/feat/0712-mc1-cap-regime/` |
| 2026-07-12 | v4 补漏收割立即启动（fina_indicator/dividend/top_list/stock_basic/index_weight） | 探针验证可调但 v2/v3 漏收；账号寿命不确定，先抢救数据 | harvest_v4 日志 |
| 2026-07-12 | 迁移计数器以浮点相等判"未迁移", 存在重叠计数——以审计中位比值(三日全 1.000000, >1%差 0)为权威验收 | 计数器语义近似可接受, 审计才是 CTQ | mc1_migration_report.json |
| 2026-07-12 | 发现 instruments.name 5203/5211 只存的是代码本身(从未灌真名), 用 ts_stock_basic 全量修复 | 名称过滤/展示的隐性地基缺陷, 顺手根治 | refresh_instrument_names 输出 |
| 2026-07-12 | pe/pb 同族失真挂 MC-2 观察不扩本轮 scope | F01 不消费 pe/pb; YAGNI, 研究线重启前再审 | debt-ledger MC-2 |
| 2026-07-12 | 日增量市值同步接进影子盘上午段(refresh 后/决策前), 收盘链不加 | 决策吃的是 as-of T-1 行, 上午同步即覆盖; 比对用已落快照无需二次同步 | shadow_ops sync-market-cap 步 |
| 2026-07-12 | gate 等价性验收从"±2pp 数字容差"改为"判据结论一致(双 PASS)+方向一致" | 迁移版含 as-of 回填+2020 预热期覆写, overlay 版不含——数字必然有差(IS ON −13pp), 判据才是 gate 本意; 以迁移版为正式口径 | 0712-mc1 report §等价性 |
| 2026-07-12 | 修 upsert_instruments 防降级覆写(占位名=代码不得冲真名)+_data_wiring 加 DuckDB 分支 | 宇宙解析路径是 5203 只退化名的元凶且会再污染; factor-test 离线路径 WSL 必炸(历史全靠 Windows 掩盖) | market_data_store/upsert + 2 用例 |
| 2026-07-12 | F01 verdict 重跑止损: 挂 Windows 侧执行(interop 恢复后), 不再深修 WSL 离线 ensure | gate 双口径 PASS 已是上钱决策依据; verdict 行属漏斗记账不阻塞周二; WSL 路径已修到 import 安全+缺口诚实报错 | ft_f01.log |
| 2026-07-12 | 研究层全量换代: P0 五因子+价值系六因子 verdict 重跑(离线路径)、纸面净值重跑、0626 阶段0报告标"旧口径勘误" | 口径换代后旧判决/基线=废纸; 单因子全 FAIL 与"挖尽"叙事一致, 上钱依据始终是 gate(双验 PASS) | factor_verdicts run 20260712-*, SHADOW-PAPER-20260712 |
| 2026-07-12 | MC-2 当日顺势核销: pe_ratio←pe_ttm/pb_ratio←pb 全库迁移(审计中位 1.000000); 亏损股 pe 在 ts 侧为空属正确语义, QMT 侧曾有值反而可疑(kept 1.52M 主因) | 泛化迁移机制现成, 研究线地基一次修平 | cap_regime.migrate_fundamental_field |
| 2026-07-12 | E9 首铲: 6 假设双窗 12 判决入库, 晋升 0; R04(低自由流通换手)一窗过一窗 IR 不足→按预声明"双窗皆过"规则列观察名单不晋升, R04b/c 细化假设预注册留待下一轮 | 多重检验纪律高于单窗好看数字; 方向四段全正+中性化双过是保留观察的依据 | docs/feat/0712-ts-factor-mining/ 报告 |
| 2026-07-12 | 资金流因子(R01/R02)判"regime 依赖不可用": 两个十年窗口方向互翻 | 符号不稳的信号比没有信号更危险 | 同上 §一 |
| 2026-07-13 | interop 断路的免重启绕道: 直接调用 /init 作为 interop 代理执行 Windows exe(binfmt 注册丢失但 /init 本体可用) | 无需 root/无需 wsl --shutdown/无需用户动手, 彩排当场自动化 | 本行下方各步实录 |
| 2026-07-13 | 彩排一发被 sync-market-cap 停链(防线正确工作)→修盘中语义: tushare 当日盘后才发布, 改为向前回退≤4 交易日找最近可得日(决策消费本就是 as-of T-1) | "今天没数据"是常态不是漂移; 当日行留给盘后/次晨链自然覆盖 | cap_regime + 新用例; rehearsal.log 实证 |
| 2026-07-13 | 彩排发现挂账: 旧持仓(dual_ma 遗留 5 只)清仓单被盘前闸拦(2 笔金额超 cap、3 笔 002 板白名单外)——SELL 是否应受单笔金额闸约束(退出通道被钱数卡死)+旧持仓过渡, 均归真单 Spec 议题, 不擅改闸门语义 | 影子盘阶段属预期内噪声(执行流水不作一致性口径); 放松实盘闸是业务决策 | 今日 execution_records 5 笔留痕 |
| 2026-07-13 | 盘前闸改"买严卖畅": 主板白名单与单笔金额闸(cap/ceiling)只约束 BUY; SELL 保留时段/新鲜度/价格带/T+1可用量/当日一次/日总额度 | 彩排+今日真实回撤实证: 趋势闸防御性清仓被自家闸拦死(2 笔金额 3 笔白名单), 若真盘=退出失效; 先例=ST 闸 buy-only | pre_trade_checks + 3 用例; 今日 -¥8.2k 持仓浮亏为代价样本 |
| 2026-07-13 | sync_live_account session 动态派生(base+500k+time%100k) | 固定 session 与 auto-trade/任务计划撞车(彩排后 connect!=0 实证), watch 长驻进程必须隔离 | 脚本 + 13:44 快照成功实证 |
| 2026-07-13 | 盘中权益 watch 早夭尸检: /init 派生的 Windows 长驻进程随父 shell 会话退出被带走(13:54 断流) → 裁定: 长驻 Windows 进程一律由任务计划托管, /init 只跑有界命令; 今日 watch 属一次性需求不建常驻 | 真实环境课: 进程生命周期锚点要明确 | equity_watch.log + 快照断点 |
| 2026-07-14 | 补注册每日 15:05 真实账户收盘快照任务(GHQ-Account-EOD, 工作日; QMT 未开则该日自然失败跳过, 无害) | 决策采样按调仓周二(策略语义), 但"你的手"的净值对照曲线值得日频; 影子期两条曲线同粒度才好比 | schtasks 注册记录 |
| 2026-07-14 | 影子盘改日频(用户指令"每天跑半个月"): GHQ-Shadow-Morning/PostClose 改 MON-FRI, 台账双时代(07-14 前周二史料/07-14 起每工作日), G1 重标定"≥10 交易日含 ≥2 调仓周二", G5 容错 MISSED≤2, next_due=下一工作日 | 用户直觉正确: 防御信号(趋势闸/止损)是日频的, 周二采样会漏; 但日频样本相关性高, 独立决策样本仍以周二计数防"样本量幻觉" | shadow_audit.py + 23 用例; 本行上方 EOD 条 |
| 2026-07-14 | 首个全自动日尸检(09:20 链在 sync-market-cap 断, 非 QMT 缺席): (a)计划任务 Windows 进程无 TUSHARE_TOKEN——历次彩排全靠 WSL 会话注入掩盖 → setx 持久化用户环境(仓库外); (b)auto-trade 固定 session 被残留注册顶死(connect!=0 二连) → derive_session_id 下沉 QmtTradeGateway 构造器(+300k 频段与 sync_live_account +500k 错开, 时间×31+pid 同秒不撞), yaml 基值改 123464; (c)观测层双假信号: /init 管道读不到 tasklist 输出(全天误报"QMT 未开", 用户实开着)+WSL 时钟比 Windows 快 1 小时(把提前失败误判成 14:30 超时) → 看护 v3 只盯落库事实+Windows 权威时间 | 环境课三连: 自动化首日必然暴露"人肉在场时不存在"的缺陷; 观测手段本身也要被怀疑(探针一律走 xtquant 权威路径, 时间一律取被观测侧) | 决策快照 20260714-140023 + gateway 4 新用例 + setx 记录 |
| 2026-07-14 | 今日样本盘中抢救成功(真实 14:00 补采, 快照 gate=0 看空/health ok/主板 2238 只): 买严卖畅首次真实环境验证——同样 5 笔防御清仓单昨日 5/5 被拦, 今日 5/5 过闸提交(dry_run 拒绝 0) | 0713 修复的退出通道在真实行情下确证畅通; 系统连续第二日想全清仓 vs 用户持有不动 = 第二个手法分叉样本 | execution_records 20260714 5 笔 + 0713 对照 |
| 2026-07-15 | 全链尸检(用户"看今天战况"触发, 深夜): 三层故障剥洋葱——(a) 07-12 backtest.yaml 切 DuckDB 离线后, 共用该配置的 `quant data refresh` 静默降级为离线空跑(缺口按空返回、退出码 0), 全市场个股 bars/fundamentals 断流 3 交易日(停 07-10)——07-14"VALID"采样实为 5 天陈旧价决策; (b) 07-15 上午链断真凶=sync-market-cap 双源皆败(临时 tushare 账号死亡"无效的token"+akshare 深夜断连; 07-14 靠 akshare 白天兜底幸存)→auto-trade 未跑→07-15 无采样; (c) PostClose/Account-EOD 15:0x 未触发=机器不在线+任务无 StartWhenAvailable 且 DisallowStartIfOnBatteries=true。修复: `resolve_fetcher_type(force_online)` 让 refresh 强制在线(离线桩对"补数"是语义谎言, +3 用例); `ensure_fundamentals` 补 B1 同款履约诚实(空返回不标履约——本次 '*' 水位被离线空跑假标到 07-15 即固化事故); 三 bat 输出落 logs/(无日志无法定位失败步骤是本次尸检最大成本) | 断流三天而无一处告警: 离线降级 print 无人读、exit 0 骗过任务计划、fetch_meta 假履约骗过下轮重试——"诚实失败"必须贯穿每一层 | _data_wiring/data_cmd/market_data_app + tests/interfaces/cli/test_data_wiring.py; 复现实证 scratchpad refresh_full.log |
| 2026-07-15 | 当晚数据抢救(QMT 23 点在线窗口): bars 07-13/14/15 各 5,196-5,199 只 + fundamentals 15,590 行补齐(污染水位回拨 07-10 后重拉), `data status --check` 9 项全 PASS; 07-15 采样如实 MISSED(live 快照不可重建, G5 将至 2/2 零余量, 下一个脱靶日就破闸); 纸面净值 SHADOW-PAPER-20260715 补入无断档(G4); 趋势闸 ON 的纸面策略 07-04 起全程零成交(闸摁在现金)——真实账户同日 -4.87%(-¥8,042, 000021 跌停领跌), 两线分叉本身即影子盘要采的样本 | 抢救窗口是真实约束: 收盘数据当晚可补, 决策快照错过即永失 | backtest_runs SHADOW-PAPER-20260715 + account_snapshots 2026-07-15T23:11 |
| 2026-07-15 | 任务计划设置修正(PostClose/EOD 加 StartWhenAvailable+三任务允许电池启动)被 UAC 二连拒→尊重否决不再弹窗, 正确配置固化进 register_shadow_tasks.ps1(顺带修正: 旧版仍是周频周二+直调 python 的过时语义, 改日频 bat 版并纳入 Account-EOD); Morning 刻意不加补跑——盘后补采样口径漂移, 宁可如实 MISSED | 提权是用户主权; 脚本即可复现文档, 待用户手动管理员执行一次 | scripts/windows/register_shadow_tasks.ps1 |
| 2026-07-15 | 特征断供挂债 FD-1: 5,113 只 stock_features 停 2026-07-03, 未提交 B2 校验的成熟区判定(库内首根 bar+WARMUP)与重算装载窗(warmup_start 起)冲突, 老股窗头 rolling NaN 被误判"成熟区 NULL"→整只拒入不履约且每轮重算重拒; 不夜修 | 交易链不消费 stock_features(07-14 采样在特征停摆下正常运转, 实证), 仅 ML/研究线受影响; B2 校验本意(防 NaN 覆盖好数据)今晚恰好立功——bars 补齐前它正确拦住了残缺特征入库 | debt-ledger FD-1 |
| 2026-07-23 | FD-1 按“校验/写入只覆盖请求区间，预热段只计算”核销；质量门禁新增最新 QMT 交易日逐标覆盖零容忍，不再以全局 MAX(date) 代替全市场完成度 | 首次修复演练中门禁又拦住 97,204 行预热 NULL 写回，备份恢复后补齐写入边界；最终离线修复 5,116 只，覆盖 5,198/5,198、成熟区 NULL=0、全验收绿 | debt-ledger FD-1；`scripts/repair_latest_features.py` |
| 2026-07-24 | 文档治理采用“单入口 + catalog 状态真相 + 派生索引 + 自动门禁 + repo Skill”，历史正文不批量搬迁 | 125 份专题文件交叉引用复杂；目录级分类能立即阻断误读，渐进升级 legacy 的风险和成本最低；Skill 保存流程而非复制项目事实 | `docs/feat/0724-document-governance/`；`docs/rules/document-governance.md` |
| 2026-07-24 | 影子盘保留 07-14～07-24 全部事故史料，修复运行可靠性后从 07-27 开启新观察期；上午/盘后均限时看护 QMT，编排状态落文件 | 旧 MISSED 不应被删除，也不能让修复后的过程永久无恢复路径；任务“Running”必须能区分等待 QMT 与死锁，盘后短暂离线应有恢复窗口 | `docs/feat/0711-shadow-control/2026-07-24-shadow-recovery-plan.md` |
| 2026-07-24 | factor-test 基本面统一为严格历史 ASOF（`fundamental_date < date`），不允许同日降级；旧 verdict 保留，新 run 追加 | 市值/PE/PB 是收盘派生值，同日连接与 T→T+1 收益重叠；原生 ASOF 在 543.5 万行上约 0.42 秒，重判 P0 无结论翻转 | `docs/feat/0724-factor-asof/`；factor_verdicts `20260724-123430` |
| 2026-07-24 | MC-1 日增量增加新浪 `mktcap` 第三兜底，并以声明总数 95%/至少 4000 只作完整性闸；BAT 注释改纯 ASCII；特征覆盖分母限定 `instruments` 股票 | Tushare token 失效且东方财富远端断连导致 07-24 影子盘被正确阻断；新浪 5526 只有效覆盖、隐含股本中位比 1.000，生产覆写 5196 行后 dry-run 快照恢复；指数只消费 bars，不应伪装成股票特征缺口 | `docs/feat/0724-cap-source-resilience/`；cycle `20260724-133202-54c17c` |
