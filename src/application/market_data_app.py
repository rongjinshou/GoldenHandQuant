"""市场数据应用服务 — 缺口刷新编排 + 截面装载（DB 快路径）。

职责（设计 §7）:
1. ensure_*: 对照 fetch_meta 履约区间，只拉缺口 → upsert → 更新履约
2. ensure_features: bars 有变化或特征区间有缺口的 symbol 整只重算（向量化）
3. load_cross_sections: features ⋈ fundamentals → 与旧 prepare_snapshots
   完全同构的三个 dict，FactorTestRunner 零改动

设计文档: docs/feat/0611-market-data-store/2026-06-11-market-data-store-design.md
"""

from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from src.domain.market.services.feature_engine import (
    FEATURE_VERSION,
    TECHNICAL_COLUMNS,
    WARMUP_DAYS,
    compute_features,
)
from src.domain.market.value_objects.stock_snapshot import StockSnapshot
from src.domain.market.value_objects.timeframe import Timeframe
from src.domain.strategy.factor_test.panel import FactorPanel

if TYPE_CHECKING:
    from src.domain.market.interfaces.gateways.fundamental_fetcher import IFundamentalFetcher
    from src.domain.market.interfaces.gateways.history_fetcher import IHistoryDataFetcher
    from src.infrastructure.persistence.market_data_store import MarketDataStore

logger = logging.getLogger(__name__)

_SYMBOL_CHUNK = 500  # 特征重算/批量装载的分块大小


def _warmup_start(start_date: str) -> str:
    return (
        datetime.strptime(start_date, "%Y-%m-%d") - timedelta(days=WARMUP_DAYS)
    ).strftime("%Y-%m-%d")


def _nn(value: float | None) -> float | None:
    """NaN → None（StockSnapshot 可选字段约定）。"""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return value


def _empty_gap_is_legitimate(
    gap_start: str, gap_end: str, listing: tuple[date | None, date | None] | None
) -> bool:
    """空返回是否可判为「窗口外合法无数据」: 缺口整体在上市前或退市后。

    只有合法空才允许标履约; 瞬时失败(断线/抖动)的空返回若被标履约,
    missing_ranges 从此为空 → 永不重试 → 数据洞固化(P2, 与特征 NULL
    固化事故同族)。instruments 无登记时无从判定, 保守按可疑处理。
    """
    if listing is None:
        return False
    list_date, delist_date = listing
    gs = datetime.strptime(gap_start, "%Y-%m-%d").date()
    ge = datetime.strptime(gap_end, "%Y-%m-%d").date()
    if list_date is not None and ge < list_date:
        return True
    if delist_date is not None and gs > delist_date:
        return True
    return False


def _defective_feature_symbols(
    features,
    first_bar_by_symbol: dict[str, date],
    start_date: str,
    end_date: str,
) -> set[str]:
    """请求窗口成熟区仍有 NULL ma_20 的 symbol。

    冷启动 NaN 只在数据史前 WARMUP 窗内合法(次新股); 史深足够处的 NaN
    说明重算被喂了截断的 bars —— 2025-11-25→2026-02-26 的 103,466 行
    NULL 固化事故即此模式(P1)。窗口前加载的预热行天然含 NULL, 但它们
    不属于本次履约范围，不能据此拒绝整只股票(FD-1)。
    """
    import pandas as pd

    if features.empty:
        return set()
    requested_start = pd.Timestamp(start_date)
    requested_end = pd.Timestamp(end_date)
    defective: set[str] = set()
    for symbol, group in features.groupby("symbol", sort=False):
        first = first_bar_by_symbol.get(symbol)
        if first is None:
            continue
        mature_from = pd.Timestamp(first) + pd.Timedelta(days=WARMUP_DAYS)
        dates = pd.to_datetime(group["date"])
        requested_mature = group[
            (dates >= max(requested_start, mature_from))
            & (dates <= requested_end)
        ]
        if requested_mature["ma_20"].isna().any():
            defective.add(symbol)
    return defective


class MarketDataAppService:
    """市场数据编排服务。日期参数统一 'YYYY-MM-DD' 字符串。"""

    def __init__(
        self,
        store: MarketDataStore,
        history_fetcher: IHistoryDataFetcher,
        fundamental_fetcher: IFundamentalFetcher,
        source: str = "qmt",
    ) -> None:
        self._store = store
        self._history_fetcher = history_fetcher
        self._fundamental_fetcher = fundamental_fetcher
        self._source = source
        self._feature_table = f"stock_features:v{FEATURE_VERSION}"

    # ------------------------------------------------------------------ #
    # ensure（只拉缺口）
    # ------------------------------------------------------------------ #

    def ensure_bars(self, symbols: list[str], start_date: str, end_date: str) -> set[str]:
        """补齐 [start-warmup, end] 的日线缺口。返回本次实际拉到数据的 symbol 集。

        履约诚实(B1): 空返回只有整体落在上市前/退市后才记履约(防重拉风暴);
        上市窗口内的空返回视为可疑(瞬时失败), 不履约、留待下轮重试。
        """
        ws = _warmup_start(start_date)
        refreshed: set[str] = set()
        listing_windows: dict | None = None  # 首次遇到空返回才查一次
        for symbol in symbols:
            gaps = self._store.missing_ranges(self._source, "bars", symbol, ws, end_date)
            if not gaps:
                continue
            got_data = False
            all_empty_legit = True
            for gap_start, gap_end in gaps:
                bars = self._history_fetcher.fetch_history_bars(
                    symbol, Timeframe.DAY_1, gap_start, gap_end
                )
                if bars:
                    self._store.upsert_bars(bars, self._source)
                    got_data = True
                else:
                    if listing_windows is None:
                        listing_windows = self._store.instrument_windows(symbols)
                    if not _empty_gap_is_legitimate(
                        gap_start, gap_end, listing_windows.get(symbol)
                    ):
                        all_empty_legit = False
            if got_data:
                refreshed.add(symbol)
            if all_empty_legit:
                self._store.mark_fulfilled(self._source, "bars", symbol, ws, end_date)
            else:
                logger.warning(
                    "bars 缺口空返回且不在上市窗外(%s %s~%s), 不标履约、下轮重试",
                    symbol, ws, end_date,
                )
        return refreshed

    def ensure_fundamentals(self, start_date: str, end_date: str) -> None:
        """补齐基本面缺口（QMT 为整批接口，meta 以 '*' 记一行）。

        履约诚实(B1 同款, 2026-07-15 断流复盘): 任一缺口空返回即不标履约、
        留待下轮重试——离线桩/瞬时失败的空返回若标履约, 缺口从此固化
        (本次事故: 离线空跑把 '*' 水位假标到 07-15, 在线重跑视作无缺口)。
        """
        ws = _warmup_start(start_date)
        gaps = self._store.missing_ranges(
            self._source, "fundamental_snapshots", "*", ws, end_date
        )
        if not gaps:
            return
        all_got_data = True
        for gap_start, gap_end in gaps:
            snaps = self._fundamental_fetcher.fetch_by_range(gap_start, gap_end)
            if snaps:
                self._store.upsert_fundamentals(snaps, self._source)
            else:
                all_got_data = False
        if all_got_data:
            self._store.mark_fulfilled(
                self._source, "fundamental_snapshots", "*", ws, end_date
            )
        else:
            logger.warning(
                "fundamentals 缺口空返回(%s~%s), 不标履约、下轮重试", ws, end_date
            )

    def ensure_features(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
        bars_refreshed: set[str] | None = None,
    ) -> int:
        """重算需要更新的 symbol 特征（整只重算，向量化毫秒级）。

        触发条件: 本次取过 bars（数据变了）或特征履约区间有缺口。
        返回重算的 symbol 数。
        """
        bars_refreshed = bars_refreshed or set()
        ws = _warmup_start(start_date)
        stale = [
            s for s in symbols
            if s in bars_refreshed
            or self._store.missing_ranges(self._source, self._feature_table, s, start_date, end_date)
        ]
        for i in range(0, len(stale), _SYMBOL_CHUNK):
            chunk = stale[i: i + _SYMBOL_CHUNK]
            bars_df = self._store.load_bars_df(chunk, ws, end_date, self._source)
            features = compute_features(bars_df)
            # 履约诚实(B2): 预热充足区仍有 NULL ma_20 = 重算被喂了截断 bars,
            # 该 symbol 不入库(防 NaN 覆盖好数据)也不履约(留待重试)
            defective = _defective_feature_symbols(
                features,
                self._store.first_bar_dates(chunk, self._source),
                start_date,
                end_date,
            )
            if defective:
                logger.error(
                    "特征产出校验未过 %s: 预热充足区仍有 NULL ma_20, 本轮不入库不履约",
                    sorted(defective),
                )
                features = features[~features["symbol"].isin(defective)]
            # ws~start 仅用于滚动计算的预热。若把这些行也 upsert, 它们在当前
            # 截断装载窗内天然冷启动，可能用 NULL 覆盖库中已有的成熟特征。
            if not features.empty:
                import pandas as pd

                feature_dates = pd.to_datetime(features["date"])
                features = features[
                    (feature_dates >= pd.Timestamp(start_date))
                    & (feature_dates <= pd.Timestamp(end_date))
                ]
            self._store.upsert_features_df(features, FEATURE_VERSION)
            for s in chunk:
                if s in defective:
                    continue
                self._store.mark_fulfilled(
                    self._source, self._feature_table, s, start_date, end_date
                )
        return len(stale)

    # ------------------------------------------------------------------ #
    # 装载（与旧 prepare_snapshots 同构输出）
    # ------------------------------------------------------------------ #

    def load_cross_sections(
        self, symbols: list[str], start_date: str, end_date: str
    ) -> tuple[
        dict[str, list[StockSnapshot]],
        dict[str, dict[str, float]],
        dict[str, dict[str, float]],
    ]:
        snapshots_by_date: dict[str, list[StockSnapshot]] = {}
        prices_by_date: dict[str, dict[str, float]] = {}

        for i in range(0, len(symbols), _SYMBOL_CHUNK):
            chunk = symbols[i: i + _SYMBOL_CHUNK]
            df = self._store.load_feature_join_df(
                chunk, start_date, end_date, FEATURE_VERSION, self._source
            )
            if df.empty:
                continue
            for raw_row in df.itertuples(index=False):
                row: Any = raw_row
                ts = row.date.to_pydatetime()
                date_str = ts.strftime("%Y-%m-%d")
                snapshot = StockSnapshot(
                    symbol=row.symbol,
                    date=ts,
                    open=row.open, high=row.high, low=row.low,
                    close=row.close, volume=row.volume,
                    name=row.name,
                    list_date=row.list_date.to_pydatetime(),
                    market_cap=row.market_cap,
                    roe_ttm=_nn(row.roe_ttm), ocf_ttm=_nn(row.ocf_ttm),
                    pe_ratio=_nn(row.pe_ratio), pb_ratio=_nn(row.pb_ratio),
                    earnings_growth=_nn(row.earnings_growth),
                    revenue_growth=_nn(row.revenue_growth),
                    # 旧管道约定: prev_close<=0 视为缺失
                    prev_close=(pc if (pc := _nn(row.prev_close)) and pc > 0 else None),
                    **{name: _nn(getattr(row, name)) for name in TECHNICAL_COLUMNS},
                )
                snapshots_by_date.setdefault(date_str, []).append(snapshot)
                prices_by_date.setdefault(date_str, {})[row.symbol] = row.exec_close

        from src.application.factor_test_app import _compute_forward_returns
        returns_by_date = _compute_forward_returns(prices_by_date)
        return snapshots_by_date, returns_by_date, prices_by_date

    def _warn_unfulfilled_if_readonly(
        self, symbols: list[str], start_date: str, end_date: str
    ) -> None:
        missing = sum(
            1
            for s in symbols
            if self._store.missing_ranges(self._source, self._feature_table, s, start_date, end_date)
        )
        if missing:
            logger.warning(
                "只读行情库检测到 %d/%d 只标的在 %s~%s 存在未履约特征区间；"
                "如需补数请先执行 quant data refresh 或传 --refresh",
                missing, len(symbols), start_date, end_date,
            )

    def load_panel(
        self, symbols: list[str], start_date: str, end_date: str
    ) -> FactorPanel:
        """列式装载（向量化路径入口，不物化 StockSnapshot）。

        当底层 store 为只读模式（factor-test 默认）时仅检查缺口并直接读取面板，
        全程零写操作；仅当 store 显式处于写模式（--refresh / 内存单测）时先执行 ensure 三连。
        """
        import pandas as pd

        if getattr(self._store, "read_only", False):
            self._warn_unfulfilled_if_readonly(symbols, start_date, end_date)
        else:
            refreshed = self.ensure_bars(symbols, start_date, end_date)
            self.ensure_fundamentals(start_date, end_date)
            recomputed = self.ensure_features(symbols, start_date, end_date, refreshed)
            if refreshed or recomputed:
                logger.info("bars 刷新 %d 只, 特征重算 %d 只", len(refreshed), recomputed)

        frames: list[pd.DataFrame] = []
        for i in range(0, len(symbols), _SYMBOL_CHUNK):
            chunk = symbols[i: i + _SYMBOL_CHUNK]
            df = self._store.load_feature_join_df(
                chunk, start_date, end_date, FEATURE_VERSION, self._source
            )
            if not df.empty:
                frames.append(df)
        panel_df = (
            pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        )
        return FactorPanel(panel_df)

    def prepare(
        self, symbols: list[str], start_date: str, end_date: str
    ) -> tuple[
        dict[str, list[StockSnapshot]],
        dict[str, dict[str, float]],
        dict[str, dict[str, float]],
    ]:
        """装载截面（对象路径 DB 入口；store 只读时不触发 ensure 写库）。"""
        if getattr(self._store, "read_only", False):
            self._warn_unfulfilled_if_readonly(symbols, start_date, end_date)
        else:
            refreshed = self.ensure_bars(symbols, start_date, end_date)
            self.ensure_fundamentals(start_date, end_date)
            recomputed = self.ensure_features(symbols, start_date, end_date, refreshed)
            if refreshed or recomputed:
                logger.info("bars 刷新 %d 只, 特征重算 %d 只", len(refreshed), recomputed)
        return self.load_cross_sections(symbols, start_date, end_date)
