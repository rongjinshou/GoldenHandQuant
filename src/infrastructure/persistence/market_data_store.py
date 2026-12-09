"""DuckDB 市场数据仓储 — instruments/bars/基本面/截面特征/履约元数据/日历/ST。

与实验结果库（SQLite WAL, research_store.py）及交易事务库（SQLite WAL, trading_store.py）
物理分离：本库专职列存分析负载（全表扫描 + 零拷贝进 pandas），文件库默认以 read_only=True
打开，仅显式数据维护 ETL 传 read_only=False。
设计文档:
- docs/feat/0611-market-data-store/2026-06-11-market-data-store-design.md
- docs/feat/1130-storage-split/2026-11-30-storage-split-design.md
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import pandas as pd

from src.domain.market.services.feature_engine import FEATURE_COLUMNS
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.fundamental_snapshot import FundamentalSnapshot

_DDL_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS instruments (
        symbol      VARCHAR NOT NULL,
        source      VARCHAR NOT NULL,
        name        VARCHAR NOT NULL,
        list_date   DATE,
        delist_date DATE,
        updated_at  TIMESTAMP NOT NULL,
        PRIMARY KEY (symbol, source)
    )""",
    """CREATE TABLE IF NOT EXISTS bars (
        symbol     VARCHAR NOT NULL,
        date       DATE NOT NULL,
        source     VARCHAR NOT NULL,
        open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
        volume     DOUBLE,
        prev_close DOUBLE,
        PRIMARY KEY (symbol, date, source)
    )""",
    """CREATE TABLE IF NOT EXISTS fundamental_snapshots (
        symbol VARCHAR NOT NULL,
        date   DATE NOT NULL,
        source VARCHAR NOT NULL,
        name VARCHAR, list_date DATE,
        market_cap DOUBLE,
        roe_ttm DOUBLE, ocf_ttm DOUBLE,
        pe_ratio DOUBLE, pb_ratio DOUBLE,
        earnings_growth DOUBLE, revenue_growth DOUBLE,
        PRIMARY KEY (symbol, date, source)
    )""",
    f"""CREATE TABLE IF NOT EXISTS stock_features (
        symbol VARCHAR NOT NULL,
        date   DATE NOT NULL,
        feature_version INTEGER NOT NULL,
        {", ".join(f"{c} DOUBLE" for c in FEATURE_COLUMNS if c not in ("symbol", "date"))},
        PRIMARY KEY (symbol, date, feature_version)
    )""",
    """CREATE TABLE IF NOT EXISTS fetch_meta (
        source     VARCHAR NOT NULL,
        table_name VARCHAR NOT NULL,
        symbol     VARCHAR NOT NULL,
        fulfilled_start DATE NOT NULL,
        fulfilled_end   DATE NOT NULL,
        updated_at TIMESTAMP NOT NULL,
        PRIMARY KEY (source, table_name, symbol)
    )""",
    """CREATE TABLE IF NOT EXISTS trade_calendar (
        cal_date    DATE    NOT NULL PRIMARY KEY,
        is_open     BOOLEAN NOT NULL,
        source      VARCHAR NOT NULL,
        fetched_at  TIMESTAMP NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS st_status_periods (
        symbol      VARCHAR NOT NULL,
        start_date  DATE    NOT NULL,
        end_date    DATE,
        label       VARCHAR NOT NULL,
        source      VARCHAR NOT NULL,
        evidence    VARCHAR,
        fetched_at  TIMESTAMP NOT NULL,
        PRIMARY KEY (symbol, start_date, source)
    )""",
)

_FUND_COLS = (
    "name", "list_date", "market_cap", "roe_ttm", "ocf_ttm",
    "pe_ratio", "pb_ratio", "earnings_growth", "revenue_growth",
)
# stock_features 中除主键外的数值列（与 FEATURE_COLUMNS 对齐）
_FEATURE_VALUE_COLS = tuple(c for c in FEATURE_COLUMNS if c not in ("symbol", "date"))


def _day_shift(date_str: str, days: int) -> str:
    return (datetime.strptime(date_str, "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")


class MarketDataStore:
    """市场数据 DuckDB 仓储。日期参数/返回值统一 'YYYY-MM-DD' 字符串。

    文件库默认 read_only=True（防研究/脚本误拿排他写锁）；仅数据维护 ETL 显式传
    read_only=False。内存库 ':memory:' 自动使用可写模式。
    """

    def __init__(
        self,
        db_path: str = "data/market.duckdb",
        read_only: bool | None = None,
    ) -> None:
        if db_path == ":memory:":
            effective_ro = False
        elif read_only is None:
            effective_ro = True
        else:
            effective_ro = bool(read_only)

        self._read_only = effective_ro
        if db_path != ":memory:" and not effective_ro:
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = duckdb.connect(db_path, read_only=effective_ro)
        if not effective_ro:
            for stmt in _DDL_STATEMENTS:
                self._conn.execute(stmt)

    @property
    def read_only(self) -> bool:
        return self._read_only

    def __enter__(self) -> MarketDataStore:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        self._conn.close()

    # ------------------------------------------------------------------ #
    # instruments
    # ------------------------------------------------------------------ #

    def upsert_instruments(self, instruments: list[dict], source: str) -> None:
        if not instruments:
            return
        df = pd.DataFrame(instruments)
        df["source"] = source
        df["updated_at"] = datetime.now()
        self._conn.register("_inst_in", df)
        # 防降级覆写(MC-1 连环, 2026-07-12): 宇宙解析路径以代码占位 name upsert,
        # 曾把 5203 只真名冲成代码——占位名(=symbol)不得覆盖库内已有真名
        self._conn.execute(
            """INSERT OR REPLACE INTO instruments
               (symbol, source, name, list_date, delist_date, updated_at)
               SELECT i.symbol, i.source,
                      CASE WHEN i.name IS NULL OR i.name = i.symbol
                           THEN COALESCE(old.name, i.symbol)
                           ELSE i.name END,
                      CAST(i.list_date AS DATE), CAST(i.delist_date AS DATE), i.updated_at
               FROM _inst_in i
               LEFT JOIN instruments old
                 ON old.symbol = i.symbol AND old.source = i.source"""
        )
        self._conn.unregister("_inst_in")

    def load_symbols(self, sources: str | tuple[str, ...]) -> list[str]:
        """按 source(单个或多源并集)取宇宙; 多源用于 B1 含退市股宇宙(qmt+akshare)。"""
        if isinstance(sources, str):
            sources = (sources,)
        placeholders = ", ".join("?" for _ in sources)
        rows = self._conn.execute(
            f"SELECT DISTINCT symbol FROM instruments WHERE source IN ({placeholders}) "
            "ORDER BY symbol",
            list(sources),
        ).fetchall()
        return [r[0] for r in rows]

    def instrument_windows(
        self, symbols: list[str]
    ) -> dict[str, tuple[date | None, date | None]]:
        """每标的 (list_date, delist_date)。多 source 并存取最宽窗口:
        list 取最早; 任一 source 认为未退市(delist NULL)则视为未退市。"""
        if not symbols:
            return {}
        placeholders = ", ".join("?" for _ in symbols)
        rows = self._conn.execute(
            f"""SELECT symbol,
                       MIN(list_date),
                       CASE WHEN COUNT(*) - COUNT(delist_date) > 0
                            THEN NULL ELSE MAX(delist_date) END
                FROM instruments WHERE symbol IN ({placeholders})
                GROUP BY symbol""",
            list(symbols),
        ).fetchall()
        return {r[0]: (r[1], r[2]) for r in rows}

    def search_instruments(self, query: str, limit: int = 50) -> list[dict]:
        """按 symbol 前缀或名称模糊搜索（dashboard 选股框/回测 chips 联想用）。

        instruments.name 历史上只存代码本身（QMT 股票列表接口无中文名），
        中文名用 fundamental_snapshots 最新快照回填；无快照的标的回落原值。
        """
        rows = self._conn.execute(
            """WITH latest_names AS (
                   SELECT symbol, arg_max(name, date) AS name
                   FROM fundamental_snapshots
                   WHERE name IS NOT NULL
                   GROUP BY symbol
               )
               SELECT DISTINCT i.symbol, COALESCE(n.name, i.name) AS name
               FROM instruments i
               LEFT JOIN latest_names n ON n.symbol = i.symbol
               WHERE i.symbol LIKE ? OR COALESCE(n.name, i.name) LIKE ?
               ORDER BY i.symbol LIMIT ?""",
            [f"{query}%", f"%{query}%", limit],
        ).fetchall()
        return [{"symbol": r[0], "name": r[1]} for r in rows]

    # ------------------------------------------------------------------ #
    # bars
    # ------------------------------------------------------------------ #

    def upsert_bars(self, bars: list[Bar], source: str) -> None:
        if not bars:
            return
        df = pd.DataFrame({
            "symbol": [b.symbol for b in bars],
            "date": [b.timestamp for b in bars],
            "open": [b.open for b in bars],
            "high": [b.high for b in bars],
            "low": [b.low for b in bars],
            "close": [b.close for b in bars],
            "volume": [b.volume for b in bars],
            "prev_close": [b.prev_close for b in bars],
        })
        df["source"] = source
        self._conn.register("_bars_in", df)
        self._conn.execute(
            """INSERT OR REPLACE INTO bars
               (symbol, date, source, open, high, low, close, volume, prev_close)
               SELECT symbol, CAST(date AS DATE), source,
                      open, high, low, close, volume, prev_close
               FROM _bars_in"""
        )
        self._conn.unregister("_bars_in")

    def load_bars_df(
        self,
        symbols: list[str] | None,
        start_date: str,
        end_date: str,
        source: str,
    ) -> pd.DataFrame:
        """前复权日线长表，列: symbol/date/open/high/low/close/volume/prev_close。"""
        sql = """SELECT symbol, date, open, high, low, close, volume, prev_close
                 FROM bars
                 WHERE source = ?
                   AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)"""
        params: list = [source, start_date, end_date]
        sql, params = self._with_symbol_filter(sql, params, symbols, "symbol")
        df = self._conn.execute(sql + " ORDER BY symbol, date", params).df()
        df["date"] = pd.to_datetime(df["date"])
        return df

    def trading_dates(self, source: str = "qmt") -> list[date]:
        """全市场 bars 的 distinct 交易日（M7 交易日历推导用, 列存扫描毫秒级）。"""
        rows = self._conn.execute(
            "SELECT DISTINCT date FROM bars WHERE source = ? ORDER BY date",
            [source],
        ).fetchall()
        return [r[0] for r in rows]

    def first_bar_dates(self, symbols: list[str], source: str) -> dict[str, date]:
        """每标的在库内的最早 bar 日期（特征预热充足性校验用）。"""
        if not symbols:
            return {}
        placeholders = ", ".join("?" for _ in symbols)
        rows = self._conn.execute(
            f"""SELECT symbol, MIN(date) FROM bars
                WHERE source = ? AND symbol IN ({placeholders})
                GROUP BY symbol""",
            [source, *symbols],
        ).fetchall()
        return {r[0]: r[1] for r in rows}

    # ------------------------------------------------------------------ #
    # fundamentals
    # ------------------------------------------------------------------ #

    def upsert_fundamentals(self, snaps: list[FundamentalSnapshot], source: str) -> None:
        if not snaps:
            return
        df = pd.DataFrame({
            "symbol": [s.symbol for s in snaps],
            "date": [s.date for s in snaps],
            "name": [s.name for s in snaps],
            "list_date": [s.list_date for s in snaps],
            "market_cap": [s.market_cap for s in snaps],
            "roe_ttm": [s.roe_ttm for s in snaps],
            "ocf_ttm": [s.ocf_ttm for s in snaps],
            "pe_ratio": [s.pe_ratio for s in snaps],
            "pb_ratio": [s.pb_ratio for s in snaps],
            "earnings_growth": [s.earnings_growth for s in snaps],
            "revenue_growth": [s.revenue_growth for s in snaps],
        })
        df["source"] = source
        self._conn.register("_fund_in", df)
        self._conn.execute(
            f"""INSERT OR REPLACE INTO fundamental_snapshots
                (symbol, date, source, {", ".join(_FUND_COLS)})
                SELECT symbol, CAST(date AS DATE), source,
                       name, CAST(list_date AS DATE), market_cap, roe_ttm, ocf_ttm,
                       pe_ratio, pb_ratio, earnings_growth, revenue_growth
                FROM _fund_in"""
        )
        self._conn.unregister("_fund_in")

    # ------------------------------------------------------------------ #
    # features
    # ------------------------------------------------------------------ #

    def upsert_features_df(self, df: pd.DataFrame, feature_version: int) -> None:
        """df 列须含 FEATURE_COLUMNS（feature_engine 输出）。"""
        if df.empty:
            return
        ins = df[list(FEATURE_COLUMNS)].copy()
        ins["feature_version"] = feature_version
        self._conn.register("_feat_in", ins)
        self._conn.execute(
            f"""INSERT OR REPLACE INTO stock_features
                (symbol, date, feature_version, {", ".join(_FEATURE_VALUE_COLS)})
                SELECT symbol, CAST(date AS DATE), feature_version,
                       {", ".join(_FEATURE_VALUE_COLS)}
                FROM _feat_in"""
        )
        self._conn.unregister("_feat_in")

    def load_feature_join_df(
        self,
        symbols: list[str] | None,
        start_date: str,
        end_date: str,
        feature_version: int,
        source: str,
    ) -> pd.DataFrame:
        """特征 ⋉ 最近严格历史基本面（无历史快照时不产截面行）。"""
        sql = f"""SELECT f.symbol, f.date, {", ".join(f"f.{c}" for c in _FEATURE_VALUE_COLS)},
                         fs.date AS fundamental_date,
                         fs.name, fs.list_date, fs.market_cap, fs.roe_ttm, fs.ocf_ttm,
                         fs.pe_ratio, fs.pb_ratio, fs.earnings_growth, fs.revenue_growth
                  FROM stock_features f
                  ASOF JOIN fundamental_snapshots fs
                    ON fs.symbol = f.symbol AND f.date > fs.date AND fs.source = ?
                  WHERE f.feature_version = ?
                    AND f.date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)"""
        params: list = [source, feature_version, start_date, end_date]
        sql, params = self._with_symbol_filter(sql, params, symbols, "f.symbol")
        df = self._conn.execute(sql + " ORDER BY f.date, f.symbol", params).df()
        df["date"] = pd.to_datetime(df["date"])
        df["fundamental_date"] = pd.to_datetime(df["fundamental_date"])
        return df

    def load_features_df(
        self,
        symbols: list[str] | None,
        start_date: str,
        end_date: str,
        feature_version: int,
    ) -> pd.DataFrame:
        """纯特征序列（不 join 基本面，dashboard 特征曲线用）。"""
        sql = f"""SELECT symbol, date, {", ".join(_FEATURE_VALUE_COLS)}
                  FROM stock_features
                  WHERE feature_version = ?
                    AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)"""
        params: list = [feature_version, start_date, end_date]
        sql, params = self._with_symbol_filter(sql, params, symbols, "symbol")
        df = self._conn.execute(sql + " ORDER BY symbol, date", params).df()
        df["date"] = pd.to_datetime(df["date"])
        return df

    def feature_symbols_at(self, feature_version: int) -> set[str]:
        rows = self._conn.execute(
            "SELECT DISTINCT symbol FROM stock_features WHERE feature_version = ?",
            [feature_version],
        ).fetchall()
        return {r[0] for r in rows}

    # ------------------------------------------------------------------ #
    # fetch_meta（履约区间）
    # ------------------------------------------------------------------ #

    def get_fulfilled(self, source: str, table_name: str, symbol: str) -> tuple[str, str] | None:
        row = self._conn.execute(
            """SELECT fulfilled_start, fulfilled_end FROM fetch_meta
               WHERE source = ? AND table_name = ? AND symbol = ?""",
            [source, table_name, symbol],
        ).fetchone()
        if row is None:
            return None
        return row[0].strftime("%Y-%m-%d"), row[1].strftime("%Y-%m-%d")

    def missing_ranges(
        self, source: str, table_name: str, symbol: str, start_date: str, end_date: str
    ) -> list[tuple[str, str]]:
        """请求 [start, end] 相对已履约区间的缺口（0/1/2 段）。

        区间并集语义假设请求相邻或重叠（T2 后本表为唯一履约真相源），
        跳跃式请求会产生虚假覆盖，明示不支持。
        """
        fulfilled = self.get_fulfilled(source, table_name, symbol)
        if fulfilled is None:
            return [(start_date, end_date)]
        fs, fe = fulfilled
        gaps: list[tuple[str, str]] = []
        if start_date < fs:
            gaps.append((start_date, _day_shift(fs, -1)))
        if end_date > fe:
            gaps.append((_day_shift(fe, 1), end_date))
        return gaps

    def mark_fulfilled(
        self, source: str, table_name: str, symbol: str, start_date: str, end_date: str
    ) -> None:
        existing = self.get_fulfilled(source, table_name, symbol)
        if existing is not None:
            start_date = min(start_date, existing[0])
            end_date = max(end_date, existing[1])
        self._conn.execute(
            """INSERT OR REPLACE INTO fetch_meta
               (source, table_name, symbol, fulfilled_start, fulfilled_end, updated_at)
               VALUES (?, ?, ?, CAST(? AS DATE), CAST(? AS DATE), ?)""",
            [source, table_name, symbol, start_date, end_date, datetime.now()],
        )

    # ------------------------------------------------------------------ #
    # 概览
    # ------------------------------------------------------------------ #

    def table_stats(self) -> dict[str, dict]:
        """各表行数/标的数/日期范围（quant data status 用）。"""
        stats: dict[str, dict] = {}
        for table in ("instruments", "bars", "fundamental_snapshots", "stock_features"):
            date_col = "list_date" if table == "instruments" else "date"
            row = self._conn.execute(
                f"""SELECT COUNT(*), COUNT(DISTINCT symbol),
                           MIN({date_col}), MAX({date_col})
                    FROM {table}"""
            ).fetchone()
            assert row is not None
            stats[table] = {
                "rows": row[0],
                "symbols": row[1],
                "min_date": str(row[2]) if row[2] else None,
                "max_date": str(row[3]) if row[3] else None,
            }
        return stats

    # ------------------------------------------------------------------ #

    def _with_symbol_filter(
        self, sql: str, params: list, symbols: list[str] | None, column: str
    ) -> tuple[str, list]:
        if symbols is None:
            return sql, params
        placeholders = ", ".join("?" for _ in symbols)
        return f"{sql} AND {column} IN ({placeholders})", params + list(symbols)
    # 注: symbols 走 SQL 占位符 (全市场 ~5200 只在 DuckDB 参数上限内);
    # 若未来超限可改为 register 临时表 JOIN。

    # ---- 交易所日历(0711 tushare 沉淀·兑现①: 未来已知) ----------------- #

    def save_trade_calendar(self, rows, source: str) -> int:
        """事务全删全建; rows 支持 (cal_date, is_open) 或 (cal_date, is_open, row_source)。"""
        params = [
            (r[0], bool(r[1]), str(r[2]) if len(r) >= 3 else source)
            for r in rows
        ]
        self._conn.execute("BEGIN")
        try:
            self._conn.execute("DELETE FROM trade_calendar")
            if params:
                self._conn.executemany(
                    "INSERT INTO trade_calendar VALUES (?, ?, ?, now())",
                    params,
                )
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise
        return len(params)

    def load_trade_calendar(self):
        """-> (开市日 frozenset, 已知边界=表末端 date) | None(表空)。

        known_until 取表 max(含闭市日): 交易所已公布的日历边界, 而非最后开市日。"""
        rows = self._conn.execute(
            "SELECT cal_date, is_open FROM trade_calendar").fetchall()
        if not rows:
            return None
        open_days = frozenset(r[0] for r in rows if r[1])
        return open_days, max(r[0] for r in rows)

    # ---- ST 状态区间(0711-st-honesty §3.1) ---------------------------- #

    def save_st_periods(self, periods) -> int:
        """全删全建(千行级, 幂等), 区间全史入库不裁剪; periods: list[StPeriod]。"""
        self._conn.execute("DELETE FROM st_status_periods")
        for p in periods:
            self._conn.execute(
                """INSERT INTO st_status_periods
                   (symbol, start_date, end_date, label, source, evidence, fetched_at)
                   VALUES (?, ?, ?, ?, ?, ?, now())""",
                [p.symbol, p.start, p.end, p.label, p.source, p.evidence],
            )
        return len(periods)

    def load_st_periods(self):
        """-> list[StPeriod]; 消费方: status_registry_loader / 回填脚本抽查。"""
        from src.infrastructure.gateway.st_status_source import StPeriod

        rows = self._conn.execute(
            """SELECT symbol, start_date, end_date, label, source, COALESCE(evidence, '')
               FROM st_status_periods ORDER BY symbol, start_date"""
        ).fetchall()
        return [StPeriod(symbol=r[0], start=r[1], end=r[2], label=r[3],
                         source=r[4], evidence=r[5]) for r in rows]
