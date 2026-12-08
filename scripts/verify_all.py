"""一键验收：工程可运行性与生产数据就绪分别报告。

    python scripts/verify_all.py --offline --frontend  # 日常完整工程验收，无需生产数据/QMT 在线
    python scripts/verify_all.py --frontend            # 工程 + 只读生产数据质量门禁

工程链：pip check、全仓 ruff、静态类型门禁 ty、文档治理、全量 pytest、前端产物哈希；
--frontend 附加 Windows vitest/typecheck。--skip-data 是 --offline 的兼容别名。
离线模式不是网络沙箱；测试必须自行 mock 外部依赖并使用临时数据库。
"""

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_step(name: str, cmd: list[str], *, cwd: Path | None = None) -> tuple[str, bool, float]:
    print(f"\n=== [{name}] {' '.join(str(c) for c in cmd)}", flush=True)
    t0 = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=ROOT if cwd is None else cwd)
        ok = proc.returncode == 0
    except OSError as exc:
        print(f"=== [{name}] 无法启动命令: {exc}")
        ok = False
    elapsed = time.monotonic() - t0
    print(f"=== [{name}] {'✓ PASS' if ok else '✗ FAIL'} ({elapsed:.1f}s)")
    return name, ok, elapsed


def main() -> int:
    parser = argparse.ArgumentParser(description="一键验收链")
    parser.add_argument("--frontend", action="store_true",
                        help="附加前端 vitest + vue-tsc(需 Windows node, 慢)")
    parser.add_argument("--offline", "--skip-data", dest="offline", action="store_true",
                        help="仅工程验收，不检查生产数据；不代表研究/交易可运行")
    args = parser.parse_args()

    # 与用户级 site-packages 隔离，避免全局包遮蔽当前项目环境。
    py_cmd = [sys.executable, "-s"]
    results: list[tuple[str, bool, float]] = []

    results.append(run_step("dependencies", [*py_cmd, "-m", "pip", "check"]))
    results.append(run_step("ruff", [*py_cmd, "-m", "ruff", "check", "--no-cache", "src/", "tests/", "scripts/"]))
    results.append(run_step("ty", [*py_cmd, "-m", "ty", "check", "--python", sys.executable, "src/"]))
    results.append(run_step("doc-governance", [*py_cmd, "scripts/check_docs.py"]))
    try:
        # pytest 会删除并重建 basetemp，只授权本次新建父目录的子路径。
        with tempfile.TemporaryDirectory(prefix=".pytest_tmp_verify_", dir=ROOT) as temp_root:
            results.append(run_step("pytest", [
                *py_cmd, "-m", "pytest", "tests/", "-p", "no:cacheprovider",
                "--basetemp", str(Path(temp_root) / "pytest"),
            ]))
    except OSError as exc:
        print(f"\n=== [pytest-temp] FAIL 临时目录创建/清理失败: {exc}")
        results.append(("pytest-temp", False, 0.0))
    results.append(run_step("frontend-fresh", [*py_cmd, "scripts/check_frontend_fresh.py"]))

    data_result: tuple[str, bool, float] | None = None
    if args.offline:
        print("\n=== [data-quality] 未执行（离线工程验收）")
    elif not (ROOT / "data" / "market.duckdb").exists():
        print("\n=== [data-quality] FAIL data/market.duckdb 不存在；不会创建空库")
        data_result = ("data-quality", False, 0.0)
    else:
        data_result = run_step(
            "data-quality",
            [*py_cmd, "-m", "src.interfaces.cli.quant", "data", "status", "--check"])

    if args.frontend:
        if sys.platform != "win32":
            print("\n=== [frontend] FAIL 前端验收必须使用 Windows Python + Node，禁止 WSL npm")
            results.append(("frontend-platform", False, 0.0))
        else:
            ps = ["powershell.exe", "-NoProfile", "-Command"]
            results.append(run_step(
                "vitest", [*ps, "npm.cmd run test"], cwd=ROOT / "frontend"))
            results.append(run_step(
                "typecheck", [*ps, "npm.cmd run typecheck"], cwd=ROOT / "frontend"))

    print("\n" + "=" * 52)
    print("验收链汇总:")
    engineering_ok = all(ok for _, ok, _ in results)
    for name, ok, elapsed in [*results, *([data_result] if data_result is not None else [])]:
        print(f"  {'✓' if ok else '✗'} {name:<16} {elapsed:>7.1f}s")
    print("=" * 52)
    print("✓ 工程验收通过" if engineering_ok else "✗ 工程验收失败 — 修复后重跑")
    if data_result is None:
        if engineering_ok:
            print("工程验收通过；生产数据未验证，不代表研究/交易可运行。")
        else:
            print("生产数据未验证，不代表研究/交易可运行。")
    else:
        print("✓ 数据质量门禁通过" if data_result[1] else "✗ 数据质量门禁失败 — 尚未就绪")
    return 0 if engineering_ok and (data_result is None or data_result[1]) else 1


if __name__ == "__main__":
    sys.exit(main())
