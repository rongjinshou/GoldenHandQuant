---
name: verify-change
description: Verify a changed multi-file candidate with registered layered checks, Slice Evaluation, and machine evidence, or forward-test a toolkit release with a real CodeAgent rehearsal. Use after production or test changes, before saving Last Green, when reproducing a Finding, before candidate freeze, or after the seven internal toolkit steps when OpenCode should be tried and Claude Code used as an evidenced fallback. Classify candidate failures without weakening the contract, and classify external rehearsals as PASS, PARTIAL_PASS, FAIL, or INFRA_ERROR.
---

# 验证代码变更

1. 绑定当前候选、合同、Scope、Baseline、Problem Model、Backlog、Slice、测试和
   Runtime Policy 哈希。
2. 先运行环境检查，再运行 focused、task 或 candidate 层注册检查。
3. 将每个非通过结果按 [test-result-protocol.md](references/test-result-protocol.md)
   分类；异常和缺失证据不得归为 SUT_FAIL。
4. 对关键派生测试验证前置条件，并执行反向破坏/敏感性检查。
5. 运行 Slice Evaluation，覆盖相对空 Baseline/Last Green 新建的目录和文件、已跟踪
   和未跟踪文件、Diff 预算与行为差分。
6. 在候选边界至少重复两次 fresh subprocess；要求候选哈希无漂移。
7. 生成机器报告，保留 stdout/stderr 和 PID 证据。不得把公开全绿解释为隐藏覆盖。

验证套件发布而非普通 Slice 时，读取
[codeagent-rehearsal-protocol.md](references/codeagent-rehearsal-protocol.md)，在干净公开
题上优先运行 OpenCode 并保留原始失败；必要时再使用 Claude Code。外层必须重跑公开与
派生检查并检查 Diff，Agent 自报不能决定 PASS。

只运行 `phase_exec.py` 或 Harness 注册命令；不得修改生产代码或测试。
