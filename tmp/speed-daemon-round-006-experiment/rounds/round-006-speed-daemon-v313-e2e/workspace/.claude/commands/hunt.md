---
description: 激活只读生产代码的独立反例阶段。
---

为一个 Requirement 生成 Hunter Slice 并激活：

`python ./.claude/kernel/scripts/activate_phase.py --role hunter --slice workbench/active/slice.json`

每次只新增一个派生用例和一个 Finding；不得修改生产候选。
