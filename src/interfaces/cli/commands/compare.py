"""quant compare 子命令实现 — 委托 compare_strategies 统一入口。"""

from __future__ import annotations

import argparse

from src.interfaces.cli.compare_strategies import run_comparison_cli


def run_compare(args: argparse.Namespace) -> None:
    """执行多策略对比回测。"""
    run_comparison_cli(args)
