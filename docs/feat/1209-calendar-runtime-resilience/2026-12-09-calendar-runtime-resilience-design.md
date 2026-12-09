---
id: ADR-1209-CALENDAR-RUNTIME-RESILIENCE
type: design
status: implemented
authority: decision-record
created: 2026-12-09
reviewed: 2026-12-09
supersedes: []
code_anchors:
  - src/infrastructure/persistence/trade_calendar_sync.py
  - src/infrastructure/persistence/shadow_runtime_store.py
  - src/infrastructure/persistence/market_data_store.py
  - src/infrastructure/persistence/data_quality.py
  - src/domain/trade/services/trading_calendar.py
  - src/interfaces/cli/auto_trade.py
  - src/interfaces/cli/commands/shadow_cmd.py
  - scripts/sync_trade_calendar.py
  - scripts/shadow_tuesday.py
---

# 交易所日历多源无 Token 兜底（覆盖 2027）与影子盘运行态断电韧性

## 范围与验收需求

2026-12-09 巡检生产环境暴露两项跨年与断电可靠性隐患：

1. **年末交易日历断供倒计时与单点依赖**：`market.duckdb.trade_calendar` 仅覆盖至 `2026-12-31`（仅余 22 天），而 `scripts/sync_trade_calendar.py` 硬依赖早已于 2026-07-15 失效的临时 `TUSHARE_TOKEN`（直接报错 `您的token不对`）。此外，`auto_trade.py` 与 `shadow_cmd.py` 在 `trade_calendar` 非空时完全旁路 `bars` 日期推导——一旦日历表逾期而 `bars` 已刷新到新年份，新交易日将被永久误判为 `UNKNOWN`。
2. **NTFS 断电导致 `shadow_runtime.json` 全零损坏**：`scripts/shadow_tuesday.py` 采用 `tmp.write_text(...) + tmp.replace(path)` 但未执行 `os.fsync`，主机掉电或强制重启后元数据长度（160 字节）已落日志而数据簇全零填充（`b"\x00" * 160`）；同时 `shadow_cmd._load_runtime_status` 仅捕获 `(OSError, json.JSONDecodeError)`，未捕获非法 UTF-8 触发的 `UnicodeDecodeError`，且对已损坏文件无自愈清理。

| 验收项 | 必须满足的行为 |
|---|---|
| AC-1 | `sync_trade_calendar.py` 解除对 `TUSHARE_TOKEN` 的硬依赖，建立 `tushare_sse → akshare_sina → szse_official` 三级在线源兜底，并在年末在线源仅覆盖至当年 `12-31` 时按国务院正式发布的次年节假日通知（国办发明电〔2026〕10号）自动续接 2027 全年日历（逐行标记 `gov_cn_2027`，在线源上线次年后自动覆写；未发布年份严禁猜测） |
| AC-2 | 日历写入具备完整性闸（连续无断档、周末零开市、完整自然年开市天数处于 `230~255`）与防回退守卫（默认拒绝缩短库内 `MAX(cal_date)`），并以单事务批量 `executemany` 落库；`quant data status --check` 新增 `trade_calendar 前瞻余量` 哨兵（前瞻 `<25` 天 `WARN`，过期 `FAIL`，空表 `SKIP`） |
| AC-3 | `TradingCalendar.extend_with_bar_dates` 在 `auto_trade.py` 与 `shadow_cmd.py` 统一接线：当 `bars` 最大日期超过 `trade_calendar` 末端时，自动以 `bars` 真实交易日向右延伸已知边界 |
| AC-4 | 收口 `shadow_runtime_store.py`：写入强制 `flush() + os.fsync() + os.replace()`（异常清理残留 `.tmp`），读取在字节层防御空文件、`\x00` 全零簇、`UnicodeDecodeError`、`JSONDecodeError` 与缺键并在 CLI 巡检时自愈清理损坏文件 |

## 架构决策与边界

- **D-1（分层纯度与注入式多源编排）**：与 `cap_regime.py` 同构，`src/infrastructure/persistence/trade_calendar_sync.py` 保持零 `tushare` / `akshare` 导入（严守 `test_layer_purity.py` AST 门禁），在线拉取闭包由 `scripts/sync_trade_calendar.py` 注入。经对生产库 2015–2026 共 4,383 天逐日交叉比对，新浪沪市全史交易日（2,916 个开市日）与原 `tushare_sse` 记录 **100% 零差异**；深交所官方月度 JSON 接口（`szse.cn`）作为无第三方收割库依赖的第三兜底。
- **D-2（法定节假日续接的诚实边界）**：国务院每年 11–12 月先发布次年放假安排，而交易所/财经 API 通常在 12 月下旬才滚动上线次年数据。基于 A 股“周末恒休市（周末调休上班日不交易）+ 国务院法定放假区间休市”的确定性规则，仅对已由 `www.gov.cn` 正式发文核实的年份（2027）做年末空窗续接，且在 `trade_calendar.source` 列显式标注 `gov_cn_2027` 与在线源区分；一旦在线交易所源返回 2027 数据，`> online_max` 过滤条件使其自动退位；2028 及以后未发布年份绝不外推，严格保持 `None`（`UNKNOWN`）。
- **D-3（日历表与 `bars` 联合边界）**：交易所日历负责提供“未来节假日前瞻”，历史与最新已发生交易日则有 `bars` 事实兜底。通过 `TradingCalendar.extend_with_bar_dates` 取并集后，即便跨年未及时重跑日历脚本，只要行情正常刷新，历史与当日开休市判定依然精确不失明。
- **D-4（NTFS 崩溃一致性与抗损读取）**：`write_shadow_runtime` 在 `os.replace` 前对临时文件描述符执行 `os.fsync`，确保数据簇先于目录项重命名落盘；`read_shadow_runtime` 改用 `read_bytes()` 先拦截 `\x00` 与 `UnicodeDecodeError`，彻底消除断电脏文件炸穿 CLI 的风险。

## 失败语义、迁移与回滚

- **失败语义**：三级在线日历源全部失败或完整性校验不通过时，`sync_trade_calendar.py` 抛错并以非零退出码终止，事务回滚不破坏既有 `trade_calendar`；新日历末端若早于库内既有最大日，默认拒绝覆写（除非显式 `--allow-shrink`）。
- **迁移与回滚**：`trade_calendar` 表结构不变（复用既有 `source` 列记录逐行来源）；生产库已无损升级至 `2015-01-01 ~ 2027-12-31`（4,748 行），损坏的 `data/shadow_runtime.json` 已自愈清理。如需回退仅保留在线源区间，执行 `python scripts/sync_trade_calendar.py --no-statutory-supplement --allow-shrink` 即可。

实施分片与验证记录见 [执行计划](2026-12-09-calendar-runtime-resilience-plan.md)。
