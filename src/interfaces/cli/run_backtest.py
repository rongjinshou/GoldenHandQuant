"""回测运行入口脚本。

使用方式:
    python -m src.interfaces.cli.run_backtest
"""

from __future__ import annotations

import os
import sys
from datetime import datetime

# 确保项目根目录在 sys.path 中
sys.path.append(os.getcwd())

from src.domain.market.value_objects.timeframe import Timeframe
from src.domain.strategy.registry import create_strategy, get_strategy
from src.interfaces.cli._backtest_wiring import (
    assemble_backtest_runtime,
    build_history_fetcher,
    extract_config_strategy_params,
    load_backtest_settings_or_none,
    prepare_backtest_data,
    print_backtest_report,
    resolve_strategy_name,
    store_backtest_reports,
)

__all__ = ["build_history_fetcher", "main", "store_backtest_reports"]


def main() -> None:
    print("=== Starting Backtest Simulation (with QMT History Data) ===")

    settings = load_backtest_settings_or_none("resources/backtest.yaml")
    if settings is not None:
        symbols = settings.backtest.symbols
        start_date = settings.backtest.start_date
        end_date = settings.backtest.end_date
        initial_capital = settings.backtest.initial_capital
        plot = settings.backtest.plot
        history_fetcher_type = settings.data.history_fetcher
        tushare_token = settings.data.tushare.token
        strategy_name = settings.strategy.name
        print("Loaded configuration from resources/backtest.yaml")
    else:
        symbols = ["000021.SZ"]
        start_date = "2016-01-01"
        end_date = datetime.now().strftime("%Y-%m-%d")
        initial_capital = 1_000_000.0
        plot = True
        history_fetcher_type = "TushareHistoryDataFetcher"
        tushare_token = None
        strategy_name = "DualMaStrategy"
        print("Config file not found, using default parameters.")

    tf = Timeframe.DAY_1
    print(f"Target: {symbols}")
    print(f"Timeframe: {tf.value}")
    print(f"Range: {start_date} to {end_date}")
    print(f"History Fetcher: {history_fetcher_type}")

    registry_name = resolve_strategy_name(strategy_name)
    try:
        config = get_strategy(registry_name)
    except KeyError:
        print(f"Unknown strategy: {strategy_name}, falling back to dual_ma")
        registry_name = "dual_ma"
        config = get_strategy(registry_name)

    strategy_params = extract_config_strategy_params(settings)
    strategy = create_strategy(registry_name, strategy_params)
    print(f"Strategy: {config.description}")

    print("\nInitializing infrastructure...")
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

    if settings is not None and settings.risk.system_gate.index_symbol:
        print(f"Index symbol for SystemRiskGate: {settings.risk.system_gate.index_symbol}")

    print(f"\n[Step 1] Preparing Data ({len(runtime.data_symbols)} symbols)...")
    try:
        prepare_backtest_data(runtime, tf, start_date, end_date)
        print("Data preparation completed.")
    except Exception as e:  # noqa: BLE001
        print(f"Error preparing data: {e}")
        print("Please ensure 'xtquant' is installed or data is cached in 'data/' directory.")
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
            "source": "run_backtest",
            "strategy": registry_name,
        },
    )


if __name__ == "__main__":
    main()
