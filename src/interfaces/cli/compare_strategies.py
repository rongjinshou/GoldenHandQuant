"""策略对比面板 CLI 入口（同时承载驾驶舱回测任务与 quant compare）。

使用方式:
    python -m src.interfaces.cli.compare_strategies \
        --strategies dual_ma,micro_value \
        --start-date 2020-01-01 \
        --end-date 2025-12-31 \
        --symbols 000021.SZ \
        --plot
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from typing import Any

sys.path.append(os.getcwd())

from src.application.strategy_comparison_app import StrategyComparisonAppService
from src.domain.backtest.services.comparison_report_service import ComparisonReportService
from src.domain.market.value_objects.timeframe import Timeframe
from src.domain.strategy.registry import create_strategy, get_strategy
from src.infrastructure.visualization.comparison_plotter import ComparisonPlotter
from src.infrastructure.visualization.comparison_printer import ComparisonRichPrinter
from src.interfaces.cli._backtest_wiring import (
    assemble_backtest_runtime,
    extract_config_strategy_params,
    load_backtest_settings_or_none,
    parse_strategy_params,
    prepare_backtest_data,
    resolve_strategy_name,
    store_backtest_reports,
)


def _positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"必须为正数: {value}")
    return parsed


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Strategy Comparison Tool")
    parser.add_argument("--strategies", type=str, required=True, help="Comma-separated strategy names")
    parser.add_argument("--start-date", type=str, default=None, help="Backtest start date (YYYY-MM-DD)")
    parser.add_argument("--end-date", type=str, default=None, help="Backtest end date (YYYY-MM-DD)")
    parser.add_argument("--symbols", type=str, default=None, help="Comma-separated symbols")
    parser.add_argument("--plot", action="store_true", help="Show matplotlib comparison charts")
    parser.add_argument("--config", type=str, default=None, help="YAML config file path")
    parser.add_argument("--params", type=str, default=None, help="Strategy params override (key=value format)")
    parser.add_argument(
        "--initial-capital",
        type=_positive_float,
        default=None,
        help="初始资金覆盖（正数; 默认用配置文件值）",
    )
    return parser.parse_args(argv)


def run_comparison_cli(args: argparse.Namespace) -> None:
    """执行多策略对比并打印/入库报告（compare_strategies 与 quant compare 共用）。"""
    config_arg: str | None = getattr(args, "config", None)
    if config_arg and not os.path.exists(config_arg):
        sys.exit(f"配置文件不存在: {config_arg}")

    settings = load_backtest_settings_or_none(config_arg or "resources/backtest.yaml")
    if settings is not None:
        default_symbols = settings.backtest.symbols
        default_start = settings.backtest.start_date
        default_end = settings.backtest.end_date
        initial_capital = settings.backtest.initial_capital
        history_fetcher_type = settings.data.history_fetcher
    else:
        default_symbols = ["000021.SZ"]
        default_start = "2020-01-01"
        default_end = datetime.now().strftime("%Y-%m-%d")
        initial_capital = 1_000_000.0
        history_fetcher_type = "DuckDBHistoryDataFetcher"

    cap_override = getattr(args, "initial_capital", None)
    if cap_override is not None:
        initial_capital = cap_override

    strategy_names = [resolve_strategy_name(s.strip()) for s in args.strategies.split(",") if s.strip()]
    raw_symbols = getattr(args, "symbols", None)
    symbols = [s.strip() for s in raw_symbols.split(",") if s.strip()] if raw_symbols else default_symbols
    start_date = args.start_date or default_start
    end_date = args.end_date or default_end
    tf = Timeframe.DAY_1

    # 合并配置文件对应策略默认参数与 CLI --params 显式覆盖
    strategy_params: dict[str, dict[str, Any]] = {}
    if settings is not None:
        configured_sname = resolve_strategy_name(settings.strategy.name)
        if configured_sname in strategy_names:
            strategy_params[configured_sname] = extract_config_strategy_params(settings)
    cli_overrides = parse_strategy_params(getattr(args, "params", None))
    for sname, kv in cli_overrides.items():
        strategy_params.setdefault(sname, {}).update(kv)

    print("=== Strategy Comparison ===")
    print(f"Strategies: {strategy_names}")
    print(f"Symbols: {symbols}")
    print(f"Range: {start_date} to {end_date}")

    need_cross_section = False
    need_bar_history = False
    for name in strategy_names:
        try:
            cfg = get_strategy(name)
            if cfg.strategy_type == "cross_section":
                need_cross_section = True
                strat_instance = create_strategy(name, strategy_params.get(name))
                if getattr(strat_instance, "uses_bar_history", False):
                    need_bar_history = True
        except KeyError:
            pass

    default_strategy = create_strategy(strategy_names[0], strategy_params.get(strategy_names[0]))
    runtime = assemble_backtest_runtime(
        strategy=default_strategy,
        need_cross_section=need_cross_section,
        need_bar_history=need_bar_history,
        symbols=symbols,
        start_date=start_date,
        end_date=end_date,
        initial_capital=initial_capital,
        history_fetcher_type=history_fetcher_type,
        settings=settings,
        single_strategy_only=(len(strategy_names) == 1),
    )

    print(f"\nPreparing data ({len(runtime.data_symbols)} symbols)...")
    try:
        prepare_backtest_data(runtime, tf, start_date, end_date)
    except Exception as e:
        print(f"Error preparing data: {e}")
        return

    dt_start = datetime.strptime(start_date, "%Y-%m-%d")
    dt_end = datetime.strptime(end_date, "%Y-%m-%d")

    comparison_service = ComparisonReportService()
    comparison_app = StrategyComparisonAppService(runtime.app, comparison_service)

    print("\nRunning comparison...")
    report = comparison_app.run_comparison(
        strategy_names=strategy_names,
        symbols=runtime.backtest_symbols,
        start_date=dt_start,
        end_date=dt_end,
        base_timeframe=tf,
        strategy_params=strategy_params if strategy_params else None,
    )

    ComparisonRichPrinter().print(report)

    store_backtest_reports(
        report.reports,
        params={
            "symbols": symbols,
            "timeframe": tf.value,
            "source": "compare_strategies",
            "strategies": strategy_names,
        },
    )

    if getattr(args, "plot", False):
        ComparisonPlotter().plot(report, show=True)


def main() -> None:
    run_comparison_cli(parse_args())


if __name__ == "__main__":
    main()
