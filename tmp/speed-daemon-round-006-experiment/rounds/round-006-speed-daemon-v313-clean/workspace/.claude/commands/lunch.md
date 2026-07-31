---
description: 进入午休无人值守的只读猎手模式。
---

午休前冻结当前候选哈希，激活 hunter Policy。只允许派生测试、Finding、只读审查和
注册验证命令；禁止生产写入、合并、冻结新候选和提交。回场后由人类审计全部 Diff、
TEST_ERROR、INFRA_ERROR 和遗留进程。
