"""quant backtest 子命令实现（共享 _backtest_wiring 统一装配根）。"""

from __future__ import annotations

import argparse
from datetime import datetime

from src.domain.market.value_objects.timeframe import Timeframe
from src.domain.strategy.registry import create_strategy, get_strategy
from src.interfaces.cli._backtest_wiring import (
    assemble_backtest_runtime,
    extract_config_strategy_params,
    load_backtest_settings_or_none,
    prepare_backtest_data,
    print_backtest_report,
    resolve_strategy_name,
    store_backtest_reports,
)


def run_backtest(args: argparse.Namespace) -> None:
    """执行回测。参数由 quant.py 统一解析后传入。"""
    raw_strategy_name: str = args.strategy
    config_path: str = args.config
    start_date_override: str | None = args.start_date
    end_date_override: str | None = args.end_date
    plot: bool = args.plot

    print("=== Starting Backtest Simulation ===")

    settings = load_backtest_settings_or_none(config_path)
    if settings is not None:
        symbols = settings.backtest.symbols
        start_date = start_date_override or settings.backtest.start_date
        end_date = end_date_override or settings.backtest.end_date
        initial_capital = settings.backtest.initial_capital
        history_fetcher_type = settings.data.history_fetcher
        tushare_token = settings.data.tushare.token
        print(f"Loaded configuration from {config_path}")
    else:
        symbols = ["000021.SZ"]
        start_date = start_date_override or "2016-01-01"
        end_date = end_date_override or datetime.now().strftime("%Y-%m-%d")
        initial_capital = 1_000_000.0
        history_fetcher_type = "TushareHistoryDataFetcher"
        tushare_token = None
        print(f"Config file not found ({config_path}), using defaults.")

    tf = Timeframe.DAY_1
    strategy_name = resolve_strategy_name(raw_strategy_name)
    print(f"Strategy: {strategy_name}")
    print(f"Target: {symbols}")
    print(f"Range: {start_date} to {end_date}")

    try:
        config = get_strategy(strategy_name)
    except KeyError:
        print(f"Unknown strategy: {strategy_name}, falling back to dual_ma")
        strategy_name = "dual_ma"
        config = get_strategy(strategy_name)

    strategy_params = extract_config_strategy_params(settings)
    strategy = create_strategy(strategy_name, strategy_params)
    print(f"Strategy desc: {config.description}")

    runtime = assemble_backtest_runtime(
        strategy=strategy,
        need_cross_section=(config.strategy_type == "cross_section"),
        symbols=symbols,
        start_date=start_date,
        end_date=end_date,
        initial_capital=initial_capital,
        history_fetcher_type=history_fetcher_type,
        tushare_token=tushare_token,
        settings=settings,
        single_strategy_only=True,
    )

    print(f"\n[Step 1] Preparing Data ({len(runtime.data_symbols)} symbols)...")
    try:
        prepare_backtest_data(runtime, tf, start_date, end_date)
        print("Data preparation completed.")
    except Exception as e:  # noqa: BLE001
        print(f"Error preparing data: {e}")
        return

    print(f"\n[Step 2] Running Backtest ({len(runtime.backtest_symbols)} symbols)...")
    dt_start = datetime.strptime(start_date, "%Y-%m-%d")
    dt_end = datetime.strptime(end_date, "%Y-%m-%d")

    reports = runtime.app.run_backtest(
        runtime.backtest_symbols,
        start_date=dt_start,
        end_date=dt_end,
        base_timeframe=tf,
        plot=plot,
    )
    if not reports:
        print("No backtest reports generated.")
        return

    print_backtest_report(reports[0])

    store_backtest_reports(
        reports,
        params={
            "symbols": symbols,
            "timeframe": tf.value,
            "source": "quant backtest",
            "strategy": strategy_name,
        },
    )
