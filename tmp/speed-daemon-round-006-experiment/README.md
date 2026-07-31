# Speed Daemon Round 006 实验数据包

来源工作区：`C:\Codes\Contest\AI_NE_REHEARSAL_01_FULL_KIT`

## 目录

- `rounds/round-006-speed-daemon-v313-e2e/`：原始 Claude Code 运行，包含 prompts、events、debug logs、Hook 轨迹及中间治理产物。
- `rounds/round-006-speed-daemon-v313-clean/`：干净重试工作区，最终 public 5/5、candidate PASS、Gate PASS、`SUBMITTABLE=true`。
- `reports/`：Round 006 机器可读报告、Markdown 复盘和 v3.1.3 Navigator 写权限热修复报告。
- `toolkit/ICT_2026-v3.1.3/`：本轮使用的最新版套件完整副本。

## 重要结论

原始 Claude Code Integrator 没有产出可用代码：第一次运行有 9 次 Hook 阻断、0 次代码写入、无 completion event；第二次运行在 6 次读取后被外部超时终止，同样没有代码写入或 completion event。`Agent`/`Task` 在启动参数中被禁用，因此 subagent 数为 0。

最终通过 Gate 的 Speed Daemon 代码是 Codex 人工补齐后，在 clean retry 中完成治理绑定与验证的结果，不应视为 Claude Code 独立开发成果。

最终候选 SHA-256：`eda4981602b4a450d3afee1f9635946eed0fbf8d1660a65c3fbf527dc5fa2cdb`。

## 关键证据

- `rounds/round-006-speed-daemon-v313-e2e/evidence/02-integrator-slice-001.jsonl`
- `rounds/round-006-speed-daemon-v313-e2e/evidence/02b-integrator-slice-001.jsonl`
- `rounds/round-006-speed-daemon-v313-clean/workspace/workbench/runs/candidate-report.json`
- `rounds/round-006-speed-daemon-v313-clean/workspace/workbench/runs/latest-gate-decision.json`
- `rounds/round-006-speed-daemon-v313-clean/workspace/workbench/candidates/last-green.json`
- `reports/v3.1.3-round-006-e2e-rehearsal.json`
