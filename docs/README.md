---
id: DOCS-ROOT
type: index
status: active
authority: normative
reviewed: 2026-07-24
---

# GoldenHandQuant 文档入口

本页是人类与 Codex 的唯一文档入口。不要从 `docs/feat/` 随机挑一份旧设计当成当前事实。

## 权威顺序

发生冲突时，按以下顺序裁决：

1. 代码、测试、数据库 schema 与可执行验收结果；
2. `AGENTS.md` 的仓库级强制指令；
3. `docs/rules/` 的当前规范；
4. `docs/catalog.yaml` 对专题状态与权威级别的判定；
5. 已接受的 SPEC / Design / ADR；
6. active plan；
7. implemented、superseded、archived 的历史文档。

历史文档解释“当时为什么这样做”，不能单独证明“现在仍然如此”。

## 开始一项工作

1. 先读 `AGENTS.md`。
2. 按改动类型读取下表中的当前规范。
3. 从 [INDEX.md](INDEX.md) 确认相关专题是 active、implemented 还是历史档案。
4. 复杂或跨层任务按根目录 [PLANS.md](../PLANS.md) 建立执行计划。
5. 完成时更新专题状态、决策/债务记录和验收证据。

| 工作类型 | 必读文档 |
|---|---|
| 任意代码改动 | [architecture.md](rules/architecture.md) |
| Python 代码 | [coding-style.md](rules/coding-style.md) |
| 测试 | [testing.md](rules/testing.md) |
| domain / 交易规则 | [domain-rules.md](rules/domain-rules.md) |
| 实盘链路 | [live-trading.md](rules/live-trading.md) |
| 数据获取/持久化 | [data-layer.md](rules/data-layer.md) |
| 大改或事故修复 | [debt-ledger.md](rules/debt-ledger.md)、[decision-log.md](rules/decision-log.md) |
| 新建/关闭 SPEC、Design、Plan | [document-governance.md](rules/document-governance.md) |

`codebase-map.md` 是人工维护的导航视图，不是架构真相；找代码优先用 `rg`，发现地图失配时应修订地图。

## 当前工作与历史

- 专题状态总表：[INDEX.md](INDEX.md)（由 `docs/catalog.yaml` 生成）
- 机器可读目录：[catalog.yaml](catalog.yaml)
- 文档生命周期规范：[document-governance.md](rules/document-governance.md)
- 当前技术债：[debt-ledger.md](rules/debt-ledger.md)
- 决策留痕：[decision-log.md](rules/decision-log.md)

旧文档中的 `superpowers:*`、ClaudeCode 工作流、未完成 checkbox 等仅代表当时的执行环境。
除非该专题在 catalog 中仍是 `active`，否则不得把这些指令带入当前任务。

## 自动检查

```powershell
python scripts/build_docs_index.py --check
python scripts/check_docs.py
python -s scripts/verify_all.py --offline --frontend
```

`INDEX.md` 禁止手工编辑；修改 `catalog.yaml` 后运行 `scripts/build_docs_index.py` 重新生成。
