"""quant config 子命令实现 — YAML 配置强类型 Schema 与边界门禁校验。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError

from src.infrastructure.config.settings import AppSettings, load_app_settings

DEFAULT_BACKTEST_PATHS = ("resources/backtest.yaml", "resources/backtest.yaml.example")
DEFAULT_TRADING_PATH = "resources/trading.yaml"


def _resolve_targets(args: argparse.Namespace) -> tuple[list[Path], list[Path]]:
    """返回 (待校验文件列表, 显式指定但缺失的文件列表)。"""
    explicit_files: list[str] = list(getattr(args, "file", None) or [])
    backtest_arg: str | None = getattr(args, "backtest", None)
    trading_arg: str | None = getattr(args, "trading", None)

    targets: list[Path] = []
    missing_explicit: list[Path] = []

    if explicit_files or backtest_arg or trading_arg:
        for raw in explicit_files:
            p = Path(raw)
            if p.exists():
                targets.append(p)
            else:
                missing_explicit.append(p)
        if backtest_arg:
            p = Path(backtest_arg)
            if p.exists():
                targets.append(p)
            else:
                missing_explicit.append(p)
        if trading_arg:
            p = Path(trading_arg)
            if p.exists():
                targets.append(p)
            else:
                missing_explicit.append(p)
        return targets, missing_explicit

    # 默认巡检本机存在的标准配置文件
    for candidate in DEFAULT_BACKTEST_PATHS:
        p = Path(candidate)
        if p.exists():
            targets.append(p)
            break
    extra_bt = Path("resources/backtest_multi_factor.yaml")
    if extra_bt.exists():
        targets.append(extra_bt)
    trading_p = Path(DEFAULT_TRADING_PATH)
    if trading_p.exists():
        targets.append(trading_p)
    return targets, missing_explicit


def _format_summary(settings: AppSettings, path: Path) -> str:
    name = path.name.lower()
    if "trading" in name:
        return (
            f"auto_trade.mode={settings.auto_trade.mode}, "
            f"enabled={settings.auto_trade.enabled}, "
            f"strategy={settings.auto_trade.strategy}"
        )
    return (
        f"strategy={settings.strategy.name}(top_n={settings.strategy.top_n}), "
        f"sizer={settings.position_sizing.type}, "
        f"capital={settings.backtest.initial_capital:,.0f}, "
        f"fetcher={settings.data.history_fetcher}"
    )


def run_config(args: argparse.Namespace) -> None:
    """执行配置校验并在任一文件失败时以退出码 1 终止。"""
    action = getattr(args, "config_action", "check")
    if action != "check":
        sys.exit(f"未知 config 子动作: {action}")

    targets, missing = _resolve_targets(args)
    failures = 0

    for p in missing:
        failures += 1
        print(f"✗ [FAIL] {p}: 配置文件不存在")

    if not targets and not missing:
        print("✗ [FAIL] 未找到任何可校验的配置文件")
        sys.exit(1)

    for p in targets:
        try:
            settings = load_app_settings(str(p))
            print(f"✓ [PASS] {p} ({_format_summary(settings, p)})")
        except ValidationError as exc:
            failures += 1
            print(f"✗ [FAIL] {p}: 配置 Schema 校验失败 ({exc.error_count()} 处错误)")
            for err in exc.errors():
                loc = ".".join(str(part) for part in err["loc"])
                print(f"    - {loc}: {err['msg']}")
        except yaml.YAMLError as exc:
            failures += 1
            print(f"✗ [FAIL] {p}: YAML 语法解析失败: {exc}")
        except OSError as exc:
            failures += 1
            print(f"✗ [FAIL] {p}: 读取失败: {exc}")

    if failures > 0:
        sys.exit(1)
