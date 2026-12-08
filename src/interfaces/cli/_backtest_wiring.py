"""回测统一装配工厂 — 所有回测 CLI/任务入口的单一组装根（1130-config-and-wiring）。

职责收口：
1. 截面基本面与全市场宇宙装载（build_backtest_cross_section，无随机 500 截断）。
2. 历史行情数据源构造（build_history_fetcher，支持 DuckDB 离线默认 / QMT 客户端）。
3. 策略注册名归一、配置策略参数提取与 CLI `--params` 强类型解析。
4. 按 `PositionSizingSettings` 构建单标的/截面双轨仓位器（修复截面回测漏接 EqualWeightSizer）。
5. 统一组装 MockMarketGateway、StockStatusRegistry、MockTradeGateway、BacktestAppService、
   含风控指数的 `data_symbols`、带连接释放保证的数据准备（prepare_backtest_data）及结果入库（store_backtest_reports）。
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from src.application.backtest_app import BacktestAppService
from src.domain.backtest.entities.backtest_report import BacktestReport
from src.domain.backtest.services.performance_evaluator import PerformanceEvaluator
from src.domain.market.services.fundamental_registry import FundamentalRegistry
from src.domain.market.value_objects.suspension import StockStatusRegistry
from src.domain.market.value_objects.timeframe import Timeframe
from src.domain.portfolio.interfaces.position_sizer import IPositionSizer
from src.domain.portfolio.services.equal_weight_sizer import EqualWeightSizer
from src.domain.portfolio.services.sizers.fixed_ratio_sizer import FixedRatioSizer
from src.domain.strategy.registry import get_strategy
from src.domain.strategy.services.base_strategy import BaseStrategy
from src.infrastructure.config.settings import AppSettings, load_backtest_config
from src.infrastructure.mock.mock_market import MockMarketGateway
from src.infrastructure.mock.mock_trade import MockTradeGateway
from src.infrastructure.persistence.status_registry_loader import (
    build_status_registry_from_db,
)

DEFAULT_DB_PATH = "data/market.duckdb"

_STRATEGY_NAME_MAP: dict[str, str] = {
    "DualMaStrategy": "dual_ma",
    "MicroValueStrategy": "micro_value",
    "MultiFactorStrategy": "multi_factor",
    "MLReturnPredictionStrategy": "ml_return_prediction",
}

_INT_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_RE = re.compile(r"^[+-]?(?:(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)$")


@dataclass(slots=True, kw_only=True)
class BacktestRuntime:
    """回测运行期完整装配产物。"""

    app: BacktestAppService
    fetcher: Any
    market_gateway: MockMarketGateway
    trade_gateway: MockTradeGateway
    status_registry: StockStatusRegistry | None
    fundamental_registry: FundamentalRegistry | None
    stock_universe: list[str]
    data_symbols: list[str]
    backtest_symbols: list[str]


def resolve_strategy_name(name: str) -> str:
    """将配置类名或用户输入策略名归一为策略注册表名称。"""
    if name in _STRATEGY_NAME_MAP:
        return _STRATEGY_NAME_MAP[name]
    try:
        get_strategy(name)
        return name
    except KeyError:
        return name.lower()


def extract_config_strategy_params(settings: AppSettings | None) -> dict[str, Any]:
    """从 AppSettings.strategy 提取策略构造参数。"""
    if settings is None:
        return {}
    params: dict[str, Any] = {"top_n": settings.strategy.top_n}
    if settings.strategy.weights:
        params["weights"] = dict(settings.strategy.weights)
    return params


def coerce_param_value(raw: str) -> int | float | bool | str:
    """将 CLI key=value 字符串值推断为 int / float / bool / str。"""
    s = raw.strip()
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if _INT_RE.fullmatch(s):
        return int(s)
    if _FLOAT_RE.fullmatch(s):
        return float(s)
    return s


def parse_strategy_params(raw_params: str | None) -> dict[str, dict[str, Any]]:
    """解析逗号分隔的 `strategy.param=value` 覆盖参数并做数值类型转换。"""
    parsed: dict[str, dict[str, Any]] = {}
    if not raw_params:
        return parsed
    for pair in raw_params.split(","):
        if "=" not in pair:
            continue
        key, value = pair.split("=", 1)
        if "." in key:
            sname, param = key.split(".", 1)
            parsed.setdefault(sname.strip(), {})[param.strip()] = coerce_param_value(value)
    return parsed


def build_sizers_from_settings(
    settings: AppSettings | None,
    *,
    default_top_n: int = 9,
) -> tuple[IPositionSizer, IPositionSizer]:
    """按配置返回 `(single_sizer, cross_section_sizer)`。

    - 时序单标的策略（SingleStrategyRunner）使用 `FixedRatioSizer(ratio=...)`。
    - 截面策略（CrossSectionalStrategyRunner）在配置为 `EqualWeightSizer` 时使用等权再平衡器，
      确保同场多策略对比时时序与截面策略各得其所。
    """
    if settings is None:
        default_fixed = FixedRatioSizer(ratio=0.2)
        return default_fixed, default_fixed

    ps = settings.position_sizing
    single_sizer = FixedRatioSizer(ratio=ps.ratio)
    if ps.type == "EqualWeightSizer":
        n_symbols = ps.n_symbols or settings.strategy.top_n or default_top_n
        cs_sizer: IPositionSizer = EqualWeightSizer(
            n_symbols=n_symbols,
            rebalance_threshold=ps.rebalance_threshold,
            cash_buffer=ps.cash_buffer,
        )
        return single_sizer, cs_sizer
    return single_sizer, single_sizer


def load_backtest_settings_or_none(config_path: str = "resources/backtest.yaml") -> AppSettings | None:
    """加载回测配置；文件不存在时返回 None 以允许调用方回退默认值。"""
    try:
        return load_backtest_config(config_path)
    except FileNotFoundError:
        return None


def build_history_fetcher(fetcher_type: str = "DuckDBHistoryDataFetcher") -> Any:
    """按配置构建历史数据源（run_backtest / quant backtest / compare_strategies 共用）。

    DuckDBHistoryDataFetcher: 与研究共库，QMT 不在线也能离线运行；
    缺失标的（如指数）优先回退 QMT，QMT 不可用则无回退。
    """
    if fetcher_type == "DuckDBHistoryDataFetcher":
        from src.infrastructure.gateway.duckdb_history_data import DuckDBHistoryDataFetcher

        fallback = None
        try:
            from src.infrastructure.gateway.qmt_history_data import QmtHistoryDataFetcher

            fallback = QmtHistoryDataFetcher()
        except Exception as e:
            print(f"QMT 回退不可用 (库内缺失标的将跳过): {e}")
        return DuckDBHistoryDataFetcher(
            os.environ.get("GHQ_MARKET_DB", DEFAULT_DB_PATH),
            fallback=fallback,
        )
    from src.infrastructure.gateway.qmt_history_data import QmtHistoryDataFetcher

    return QmtHistoryDataFetcher()


def build_backtest_cross_section(
    history_fetcher_type: str,
    start_date: str,
    end_date: str,
    *,
    config_symbols: list[str] | None = None,
    db_path: str = DEFAULT_DB_PATH,
    max_universe: int | None = None,
    include_sources: tuple[str, ...] = ("qmt",),
) -> tuple[FundamentalRegistry, list[str]]:
    """返回 (fundamental_registry, stock_universe)。

    - DuckDBHistoryDataFetcher: 基本面 + 宇宙全部来自 market.duckdb(离线全市场, 无截断)。
    - QmtHistoryDataFetcher: QMT 基本面 + 沪深A股 sector 为宇宙(去随机500截断; max_universe 显式限速)。
    """
    registry = FundamentalRegistry()

    if history_fetcher_type == "DuckDBHistoryDataFetcher":
        from src.infrastructure.gateway.duckdb_fundamental_fetcher import DuckDBFundamentalFetcher
        from src.infrastructure.persistence.market_data_store import MarketDataStore

        store = MarketDataStore(db_path, read_only=True)
        try:
            universe = store.load_symbols(include_sources)
        finally:
            store.close()
        if max_universe is not None and len(universe) > max_universe:
            universe = sorted(universe)[:max_universe]

        fetcher = DuckDBFundamentalFetcher(db_path)
        try:
            snapshots = fetcher.fetch_by_range(start_date, end_date, symbols=universe)
        finally:
            fetcher.close()
        registry.load_snapshots(snapshots)
        universe = sorted({s.symbol for s in snapshots})
        print(f"Universe(DuckDB 离线): {len(universe)} 只, 基本面 {len(snapshots)} 条")
        return registry, universe

    # QMT 在线
    from src.infrastructure.gateway.qmt_fundamental_fetcher import QmtFundamentalFetcher

    universe: list[str] = []
    try:
        from src.infrastructure.gateway.xtquant_client import xtdata as _xt

        for sector in ["沪深A股"]:
            universe.extend(_xt.get_stock_list_in_sector(sector))
    except Exception as e:
        print(f"Warning: 无法加载全市场列表 ({e})")
    universe = sorted(set(universe))
    if max_universe is not None and len(universe) > max_universe:
        universe = universe[:max_universe]
    snapshots = QmtFundamentalFetcher().fetch_by_range(start_date, end_date, symbols=universe or None)
    registry.load_snapshots(snapshots)
    return registry, sorted({s.symbol for s in snapshots})


def build_stored_feature_source(
    db_path: str,
    start_date: str,
    end_date: str,
    symbols: list[str] | None = None,
) -> Any | None:
    """从 market.duckdb 只读预载 stock_features 构建 StoredFeatureSource（缺失标的自动回退实时计算）。"""
    if not Path(db_path).exists():
        return None
    try:
        from src.domain.market.services.feature_engine import FEATURE_VERSION
        from src.domain.market.services.snapshot_feature_source import StoredFeatureSource
        from src.infrastructure.persistence.market_data_store import MarketDataStore

        with MarketDataStore(db_path, read_only=True) as store:
            df = store.load_features_df(symbols or None, start_date, end_date, FEATURE_VERSION)
        if df.empty:
            return None
        return StoredFeatureSource(df, fallback_to_engine=True)
    except Exception as e:
        print(f"Warning: 无法加载预计算 stock_features，回退实时计算 ({e})")
        return None


def assemble_backtest_runtime(
    *,
    strategy: BaseStrategy,
    need_cross_section: bool,
    symbols: list[str],
    start_date: str,
    end_date: str,
    initial_capital: float,
    history_fetcher_type: str = "DuckDBHistoryDataFetcher",
    settings: AppSettings | None = None,
    single_strategy_only: bool = True,
    need_bar_history: bool | None = None,
    fetcher_builder: Callable[..., Any] = build_history_fetcher,
    cross_section_builder: Callable[..., tuple[FundamentalRegistry, list[str]]] = build_backtest_cross_section,
    status_loader: Callable[..., StockStatusRegistry] | None = None,
    feature_source_builder: Callable[..., Any | None] = build_stored_feature_source,
) -> BacktestRuntime:
    """统一组装回测基础设施与应用服务。"""
    fetcher = fetcher_builder(history_fetcher_type)
    market_gateway = MockMarketGateway()

    loader = status_loader or build_status_registry_from_db
    status_registry = loader(start=start_date, end=end_date)
    trade_gateway = MockTradeGateway(
        market_gateway=market_gateway,
        initial_capital=initial_capital,
        stock_status_registry=status_registry,
    )

    fundamental_registry: FundamentalRegistry | None = None
    stock_universe: list[str] = []
    feature_source: Any | None = None
    if need_cross_section:
        fundamental_registry, stock_universe = cross_section_builder(
            history_fetcher_type,
            start_date,
            end_date,
            config_symbols=symbols,
        )
        uses_hist = (
            need_bar_history
            if need_bar_history is not None
            else bool(getattr(strategy, "uses_bar_history", False))
        )
        if uses_hist and history_fetcher_type == "DuckDBHistoryDataFetcher":
            db_path = os.environ.get("GHQ_MARKET_DB", DEFAULT_DB_PATH)
            feature_source = feature_source_builder(
                db_path, start_date, end_date, stock_universe or symbols
            )

    single_sizer, cs_sizer = build_sizers_from_settings(settings)
    primary_sizer = cs_sizer if (single_strategy_only and need_cross_section) else single_sizer
    risk_settings = settings.risk if settings is not None else None

    app = BacktestAppService(
        market_gateway=market_gateway,
        trade_gateway=trade_gateway,
        strategy=strategy,
        evaluator=PerformanceEvaluator(),
        history_fetcher=fetcher,
        sizer=primary_sizer,
        cross_section_sizer=cs_sizer,
        status_registry=status_registry,
        fundamental_registry=fundamental_registry,
        risk_settings=risk_settings,
        feature_source=feature_source,
    )

    index_symbols: list[str] = []
    if risk_settings is not None and risk_settings.system_gate.index_symbol:
        idx = risk_settings.system_gate.index_symbol
        index_symbols.append(idx)

    combined = (stock_universe + symbols + index_symbols) if stock_universe else (symbols + index_symbols)
    data_symbols = sorted(set(combined))
    backtest_symbols = stock_universe if stock_universe else symbols

    return BacktestRuntime(
        app=app,
        fetcher=fetcher,
        market_gateway=market_gateway,
        trade_gateway=trade_gateway,
        status_registry=status_registry,
        fundamental_registry=fundamental_registry,
        stock_universe=stock_universe,
        data_symbols=data_symbols,
        backtest_symbols=backtest_symbols,
    )


def prepare_backtest_data(
    runtime: BacktestRuntime,
    timeframe: Timeframe,
    start_date: str,
    end_date: str,
) -> None:
    """拉取/装载回测区间行情并确保在 finally 中释放数据源连接。"""
    try:
        runtime.app.prepare_data(runtime.data_symbols, timeframe, start_date, end_date)
    finally:
        if hasattr(runtime.fetcher, "close"):
            runtime.fetcher.close()


def print_backtest_report(report: BacktestReport) -> None:
    """输出标准单策略回测报告摘要。"""
    print("\n" + "=" * 40)
    print("       BACKTEST PERFORMANCE REPORT       ")
    print("=" * 40)
    print(f"Date Range: {report.start_date.strftime('%Y-%m-%d')} to {report.end_date.strftime('%Y-%m-%d')}")
    print(f"Initial Capital:   {report.initial_capital:,.2f}")
    print(f"Final Capital:     {report.final_capital:,.2f}")
    print(f"Total Return:      {report.total_return:.2%}")
    print(f"Annualized Return: {report.annualized_return:.2%}")
    print(f"Max Drawdown:      {report.max_drawdown:.2%}")
    print(f"Win Rate:          {report.win_rate:.2%}")
    print(f"Total Trades:      {report.trade_count}")
    print("-" * 40)
    if report.trades:
        for trade in report.trades:
            dt_str = trade.execute_at.strftime("%Y-%m-%d")
            d = trade.direction.value
            print(f"[{dt_str}] {d} {trade.volume} @ {trade.price:.2f} (PnL: {trade.realized_pnl:.2f})")
    else:
        print("No trades executed.")
    print("=" * 40)


def _reproducibility_metadata() -> dict[str, Any]:
    """代码版本指纹（C2 可复现审计）: 取不到 git 时降级为 unknown, 不阻断入库。"""
    from src.domain.market.services.feature_engine import FEATURE_VERSION

    meta: dict[str, Any] = {
        "feature_version": FEATURE_VERSION,
        "git_sha": "unknown",
        "git_dirty": None,
    }
    repo_root = Path(__file__).resolve().parents[3]
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=repo_root,
        )
        if sha.returncode == 0:
            meta["git_sha"] = sha.stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=repo_root,
        )
        if dirty.returncode == 0:
            meta["git_dirty"] = bool(dirty.stdout.strip())
    except Exception:
        pass
    return meta


def _data_fingerprint(market_db_path: str) -> dict[str, Any]:
    """数据版本指纹: 只读探测 bars 行数+最新日, 缺失或锁占用时降级为 None。"""
    if not Path(market_db_path).exists():
        return {"bars_rows": None, "bars_max_date": None}
    try:
        from src.infrastructure.persistence.market_data_store import MarketDataStore

        with MarketDataStore(market_db_path, read_only=True) as store:
            row = store._conn.execute(
                "SELECT COUNT(*), MAX(date) FROM bars"
            ).fetchone()
        if row is None:
            return {"bars_rows": None, "bars_max_date": None}
        rows, max_date = row
        return {"bars_rows": rows, "bars_max_date": str(max_date)}
    except Exception:
        return {"bars_rows": None, "bars_max_date": None}


def store_backtest_reports(reports: list[BacktestReport], *, params: dict[str, Any]) -> None:
    """回测结果写入 data/research.db backtest_runs (1130-storage-split)。失败不影响回测。"""
    if os.environ.get("GHQ_NO_STORE") == "1":
        return
    try:
        from src.infrastructure.persistence.backtest_run_mapper import build_backtest_run_row
        from src.infrastructure.persistence.research_store import ResearchStore

        run_id = f"{datetime.now():%Y%m%d-%H%M%S}"
        market_db = os.environ.get("GHQ_MARKET_DB", DEFAULT_DB_PATH)
        full_params = {
            "survivorship": "unspecified",
            **params,
            "repro": {**_reproducibility_metadata(), **_data_fingerprint(market_db)},
        }
        rows = [build_backtest_run_row(r, run_id=run_id, params=full_params) for r in reports]
        with ResearchStore() as research_store:
            research_store.insert_backtest_runs(rows)
        print(f"结果已入库: backtest_runs run_id={run_id} ({len(rows)} 策略)")
    except Exception as e:
        print(f"⚠ 回测结果入库失败 (不影响回测本身): {e}")
