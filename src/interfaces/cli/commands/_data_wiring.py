"""CLI 共用的数据服务组装 — fetcher 选择 + MarketDataStore + ResearchStore + 股票池解析。

factor-test 与 data 子命令共用，避免两份配置/分支逻辑漂移。
默认对 market.duckdb 采用只读访问（write_market=False），仅 data refresh 或
factor-test --refresh 显式申请写模式。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.domain.market.interfaces.gateways.fundamental_fetcher import IFundamentalFetcher
from src.domain.market.interfaces.gateways.history_fetcher import IHistoryDataFetcher
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.fundamental_snapshot import FundamentalSnapshot
from src.domain.market.value_objects.timeframe import Timeframe

if TYPE_CHECKING:
    from src.application.market_data_app import MarketDataAppService
    from src.infrastructure.persistence.market_data_store import MarketDataStore
    from src.infrastructure.persistence.research_store import ResearchStore

DEFAULT_DB_PATH = "data/market.duckdb"


class _OfflineNoFetch(IHistoryDataFetcher, IFundamentalFetcher):
    """只读/离线模式下的空取数替身（不发起网络或 SDK 调用）。"""

    calls = 0

    def fetch_history_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        start_date: str,
        end_date: str,
    ) -> list[Bar]:
        _OfflineNoFetch.calls += 1
        return []

    def fetch_by_range(
        self,
        start_date: str,
        end_date: str,
        symbols: list[str] | None = None,
    ) -> list[FundamentalSnapshot]:
        _OfflineNoFetch.calls += 1
        return []


def resolve_fetcher_type(configured: str, *, force_online: bool = False) -> str:
    """取数命令(data refresh / --refresh)强制在线 fetcher。"""
    if force_online and configured == "DuckDBHistoryDataFetcher":
        return "QmtHistoryDataFetcher"
    return configured


@dataclass(slots=True, kw_only=True)
class DataWiring:
    store: MarketDataStore
    market_data: MarketDataAppService
    history_fetcher: IHistoryDataFetcher
    fundamental_fetcher: IFundamentalFetcher
    source: str
    config_symbols: list[str]
    research_store: ResearchStore | None = None


def build_data_wiring(
    config_path: str,
    db_path: str = DEFAULT_DB_PATH,
    *,
    force_online: bool = False,
    write_market: bool = False,
    include_research_store: bool = False,
) -> DataWiring:
    """按配置组装 fetcher + MarketDataStore +（可选）ResearchStore。

    write_market=False（默认）: MarketDataStore 以 read_only=True 打开，且除非显式
    不使用库（--no-store），否则不初始化在线 SDK；write_market=True: 以写模式打开供补数。
    """
    from src.application.market_data_app import MarketDataAppService
    from src.infrastructure.persistence.market_data_store import MarketDataStore

    try:
        from src.infrastructure.config.settings import load_backtest_config
        settings = load_backtest_config(config_path)
        config_symbols = settings.backtest.symbols
        fetcher_type = settings.data.history_fetcher
    except FileNotFoundError:
        print(f"Config not found ({config_path}), using default symbols.")
        config_symbols = ["000021.SZ"]
        fetcher_type = "DuckDBHistoryDataFetcher"

    resolved = resolve_fetcher_type(fetcher_type, force_online=force_online)
    if resolved != fetcher_type:
        print(f"(refresh 强制在线: {fetcher_type} → {resolved})")
    fetcher_type = resolved

    history_fetcher: IHistoryDataFetcher
    fundamental_fetcher: IFundamentalFetcher
    if fetcher_type == "DuckDBHistoryDataFetcher" or not write_market:
        if fetcher_type == "DuckDBHistoryDataFetcher":
            print("(离线模式: DuckDB 只读装载, 如需补数请运行 quant data refresh)")
        history_fetcher = _OfflineNoFetch()
        fundamental_fetcher = _OfflineNoFetch()
        source = "qmt"
    else:
        from src.infrastructure.gateway.qmt_fundamental_fetcher import QmtFundamentalFetcher
        from src.infrastructure.gateway.qmt_history_data import QmtHistoryDataFetcher

        history_fetcher = QmtHistoryDataFetcher()
        fundamental_fetcher = QmtFundamentalFetcher()
        source = "qmt"

    store = MarketDataStore(db_path, read_only=not write_market)
    market_data = MarketDataAppService(
        store, history_fetcher, fundamental_fetcher, source=source
    )
    research_store = None
    if include_research_store:
        from src.infrastructure.persistence.research_store import ResearchStore

        research_store = ResearchStore()

    return DataWiring(
        store=store,
        market_data=market_data,
        history_fetcher=history_fetcher,
        fundamental_fetcher=fundamental_fetcher,
        source=source,
        config_symbols=config_symbols,
        research_store=research_store,
    )


def resolve_universe(wiring: DataWiring) -> list[str]:
    """全市场股票池：只读模式直读库内 instruments；写模式优先从 QMT sector 更新入库。"""
    if wiring.source == "qmt":
        if not getattr(wiring.store, "read_only", True):
            try:
                from src.infrastructure.gateway.xtquant_client import xtdata as _xt
                full = sorted(set(_xt.get_stock_list_in_sector("沪深A股")))
                if full:
                    wiring.store.upsert_instruments(
                        [{"symbol": s, "name": s, "list_date": None, "delist_date": None}
                         for s in full],
                        wiring.source,
                    )
                    print(f"Universe: 全 A 股 {len(full)} 只 (来自 QMT, 已入库)")
                    return full
            except Exception as e:
                print(f"Warning: 无法加载全市场列表 ({e}); 尝试库内 instruments。")
        cached = wiring.store.load_symbols(wiring.source)
        if cached:
            print(f"Universe: 全 A 股 {len(cached)} 只 (库内 instruments)")
            return cached
    return wiring.config_symbols
