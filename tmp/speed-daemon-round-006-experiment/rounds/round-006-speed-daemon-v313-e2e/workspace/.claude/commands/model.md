---
description: 从大需求生成可执行的 Greenfield 架构蓝图，并兼容已有或混合项目。
---

以 navigator 身份从公开材料、公开测试和可选 Starter 生成
`workbench/problem-model.json`。默认 `project_mode=GREENFIELD`，依次：

1. 识别入口/协议、业务能力、状态所有权、不变量、外部系统和生命周期；
2. 划分最小模块，登记关键接口、状态机、事务边界和事件链；
3. 生成目录/文件计划、模块允许/禁止依赖、组合根和构建顺序；
4. 建立端到端业务链、公开测试覆盖和高风险区；
5. 让所有目录计划和架构决策绑定 Requirement ID 与证据类型。

运行：

`python ./.claude/kernel/scripts/validate_artifact.py --kind problem-model --file workbench/problem-model.json --gate-ready`

目录结构由需求、状态与外部边界推导，不强制 DDD。只有真实 Starter 存在时才使用
`EXISTING` 描述现状；部分现有、部分新建时使用 `HYBRID`。后续 Slice 只能创建或修改
Scope 内且被目录计划、模块和 Requirement 联合授权的路径。
