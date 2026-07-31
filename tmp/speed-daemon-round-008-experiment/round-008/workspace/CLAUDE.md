# 比赛可信开发契约

目标是最大化单位比赛时间和单位提交带来的已验证通过数。公开全绿、派生测试全绿和
Agent 自报都不能证明隐藏测试通过。

## 不可违反

1. 只使用参赛者获准材料、主办方模型和 CodeAgent。
2. 不寻找 Judge、隐藏测试、参考答案、其他轮次或外部 AI。
3. 不自动提交，不修改官方题面、公开测试、启动器、控制内核和证据目录。
4. 修改生产代码前必须固定 Baseline，并有 READY Contract、Problem Model、Slice
   Backlog、活动 Context Pack、Slice 和 Runtime Policy。
5. 只读取 Runtime Policy 允许的路径，只写 Slice 允许的候选文件，只执行注册命令。
6. Slice 可以跨多个生产文件，但所有写入必须同时属于 Scope 与活动 Slice。
7. 缺少证据时记录 UNKNOWN；测试与规范冲突时标记 TEST_ERROR 并停止生产修改。
8. Role、Skill 和自然语言报告不是权限或证据；Hook、事件流、Diff 和 Gate 才是。

## 主循环

```text
获取题目并运行、固定 Baseline
→ 建立 Contract、Problem Model 与端到端业务链
→ 按公开得分价值建立 Slice Backlog
→ 激活一个 Slice 并实现
→ focused 局部验证
→ Slice Evaluation + candidate 全量回归
→ deterministic Gate
→ 保存 Last Green
→ 有净增益时进入人工提交考虑
→ 从 Last Green 进入下一 Slice
```

不得在红色候选上叠加下一切片。合同纠偏只处理录入错误、遗漏、内部冲突或主办方公开
澄清，不是正常的“需求变更”阶段。

## AI 友好的问题建模与从零搭建

比赛默认按 `GREENFIELD` 处理：候选目录和文件可以尚不存在。`Problem Model` 不是只画
已有代码地图，而是把稳定需求编译成可执行的架构蓝图：

1. 先识别入口/公开协议、业务能力、状态所有权、不变量、外部系统和生命周期；
2. 据此划分最小模块边界，登记关键接口、状态机、事务边界和事件链；
3. 生成目录/文件计划、单向依赖规则、组合根和模块构建顺序；
4. 用端到端业务链证明入口、处理、状态、外部副作用和输出能够闭环；
5. 标出公开测试覆盖和由公开证据推导的高风险区；协议入口必须检查对象/标量、语言类型
   歧义、空/畸形输入、一输入一输出、失败后继续处理和幂等键生命周期；
6. 每个 Slice 只创建或修改本轮业务链所需、且已由架构蓝图授权的文件。

目录不是按固定 DDD 模板生成。应按题目证据选择足够简单的模块化单体、分层、端口适配
或其他结构；DDD 只能帮助切上下文，不能替代业务链。若确有 Starter，使用 `EXISTING`
描述现状；部分骨架、部分新建时使用 `HYBRID`。任何风险推断必须标为 INFERRED 或
UNKNOWN，不能假装知道隐藏评测。

套件版本或赛前方案完成前增加第 8 步真实 CodeAgent 演练：在无生产源码的干净公开题上
优先运行 OpenCode；若客户端能力、兼容性或凭据不可用，记录 INFRA_ERROR 后使用
Claude Code。必须保存版本、模型、提示、原始输出、Diff、公开检查和外层派生检查。
CodeAgent 自报成功不进入 Gate，演练也不增加新的正式角色。

## CodeAgent 角色

- Navigator：只读生产材料，维护 Contract、Problem Model、Backlog、Context 与 Slice。
- Integrator：唯一可写活动 Slice 授权生产文件的角色。
- Hunter：生产代码只读，只写派生测试和 Finding。
- Gate：确定性程序，不是 Agent。
- 人类：处理冲突、决定是否提交并实际执行提交。

只有 `.claude/kernel/harness/harness.py gate` 可以生成 `SUBMITTABLE=true`。任何 Agent
不得声称候选已经覆盖隐藏测试或一定完成。


## Claude Code 预演适配

- 本目录是 `.cac` 单源套件到 Claude Code 的轮次级机械投影；工作区只能存在
  `.claude`，原始套件不得修改。
- 从 PowerShell 使用 `claude.cmd --agent navigator|integrator|hunter` 顺序运行角色。
- 仅允许主角色通过 Agent 工具顺序调用一个同名角色的受控子 Agent；禁止并行、
  跨角色和嵌套委派。子 Agent 继承同一 Runtime Policy、Hook 和读写边界。
- 轮次必须用外层确定性 trace gate 证明 Agent 调用成功且结果被主角色采纳；
  Agent 自报不能替代事件流证据。
- Claude Code Hook 的 `agent_type` 机械兼容为 CodeAgent 的 `agent_name`；字段缺失、
  角色不匹配或路径越界仍然 fail closed。
- 只读取本轮公共题面；不得读取其他 Round、Judge、隐藏用例或参考答案，不外部提交。
