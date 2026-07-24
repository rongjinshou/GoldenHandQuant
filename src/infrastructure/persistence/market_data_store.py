"""DuckDB 市场数据仓储 — instruments/bars/基本面/截面特征/履约元数据。

与交易事务库（SQLite, database.py）分离：本库为列存分析负载（全表扫描 +
零拷贝进 pandas）。设计文档:
docs/feat/0611-market-data-store/2026-06-11-market-data-store-design.md
"""

from __future__ import annotations

import json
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
    """CREATE TABLE IF NOT EXISTS factor_verdicts (
        run_id     VARCHAR NOT NULL,
        created_at TIMESTAMP NOT NULL,
        factor_id  VARCHAR NOT NULL,
        factor_name VARCHAR, expression VARCHAR,
        ic_mean DOUBLE, ir DOUBLE, ic_positive_rate DOUBLE,
        monotonicity_score DOUBLE, long_short_return DOUBLE,
        score DOUBLE, grade VARCHAR,
        oos_ic_mean DOUBLE, oos_ir DOUBLE, oos_long_short_return DOUBLE,
        top_excess_return DOUBLE, oos_top_excess_return DOUBLE,
        excess_ir DOUBLE, excess_positive_rate DOUBLE, objective VARCHAR,
        passed BOOLEAN,
        reasons VARCHAR,
        params  VARCHAR,
        PRIMARY KEY (run_id, factor_id)
    )""",
    """CREATE TABLE IF NOT EXISTS backtest_runs (
        run_id VARCHAR NOT NULL, created_at TIMESTAMP NOT NULL,
        strategy VARCHAR NOT NULL,
        start_date DATE, end_date DATE, initial_capital DOUBLE,
        params VARCHAR,
        total_return DOUBLE, annualized_return DOUBLE, max_drawdown DOUBLE,
        sharpe_ratio DOUBLE, sortino_ratio DOUBLE, calmar_ratio DOUBLE,
        win_rate DOUBLE, trade_count INTEGER, turnover_rate DOUBLE,
        equity_curve VARCHAR, trades VARCHAR,
        PRIMARY KEY (run_id, strategy)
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

_BACKTEST_COLS = (
    "strategy", "start_date", "end_date", "initial_capital", "params",
    "total_return", "annualized_return", "max_drawdown", "sharpe_ratio",
    "sortino_ratio", "calmar_ratio", "win_rate", "trade_count",
    "turnover_rate", "equity_curve", "trades",
)

_VERDICT_NUMERIC_COLS = (
    "ic_mean", "ir", "ic_positive_rate", "monotonicity_score", "long_short_return",
    "score", "oos_ic_mean", "oos_ir", "oos_long_short_return",
    "top_excess_return", "oos_top_excess_return", "excess_ir", "excess_positive_rate",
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

    read_only=True 用于 dashboard 等只读消费方: 不执行 DDL、可与写进程
    （factor-test / data refresh）并存而不抢写锁。
    """

    def __init__(self, db_path: str = "data/market.duckdb", read_only: bool = False) -> None:
        if db_path != ":memory:" and not read_only:
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = duckdb.connect(db_path, read_only=read_only)
        if not read_only:
            for stmt in _DDL_STATEMENTS:
                self._conn.execute(stmt)
            self._migrate_verdict_columns()
            self._migrate_backtest_columns()

    def _migrate_verdict_columns(self) -> None:
        """存量 factor_verdicts 表幂等加 long-only 记分牌列 (CREATE IF NOT EXISTS 不会加列)。"""
        cols = {
            "top_excess_return": "DOUBLE", "oos_top_excess_return": "DOUBLE",
            "excess_ir": "DOUBLE", "excess_positive_rate": "DOUBLE",
            "objective": "VARCHAR",
        }
        for col, typ in cols.items():
            self._conn.execute(
                f"ALTER TABLE factor_verdicts ADD COLUMN IF NOT EXISTS {col} {typ}"
            )
        # 存量 run 回填 objective=long_short (历史判决均为多空记分牌)
        self._conn.execute(
            "UPDATE factor_verdicts SET objective='long_short' WHERE objective IS NULL"
        )

    def _migrate_backtest_columns(self) -> None:
        """存量 backtest_runs 幂等加 trades 列 (v3 回测可视: 买卖事件留痕)。"""
        self._conn.execute(
            "ALTER TABLE backtest_runs ADD COLUMN IF NOT EXISTS trades VARCHAR"
        )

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
    # factor_verdicts（判决留痕）
    # ------------------------------------------------------------------ #

    def insert_verdicts(self, run_id: str, params: dict, rows: list[dict]) -> None:
        """一次 factor-test run 的判决批量入库（同 run 重写幂等）。"""
        if not rows:
            return
        created_at = datetime.now()
        params_json = json.dumps(params, ensure_ascii=False)
        for r in rows:
            self._conn.execute(
                f"""INSERT OR REPLACE INTO factor_verdicts
                    (run_id, created_at, factor_id, factor_name, expression,
                     {", ".join(_VERDICT_NUMERIC_COLS)}, grade, passed, reasons,
                     objective, params)
                    VALUES (?, ?, ?, ?, ?, {", ".join("?" for _ in _VERDICT_NUMERIC_COLS)},
                            ?, ?, ?, ?, ?)""",
                [
                    run_id, created_at, r["factor_id"],
                    r.get("factor_name"), r.get("expression"),
                    *[r.get(c) for c in _VERDICT_NUMERIC_COLS],
                    r.get("grade"), r.get("passed"),
                    json.dumps(r.get("reasons", []), ensure_ascii=False),
                    r.get("objective", "long_short"),
                    params_json,
                ],
            )

    def delete_verdict_run(self, run_id: str) -> int:
        """删除整轮判决(该 run_id 下全部因子行)。返回删除行数。"""
        count = self._conn.execute(
            "SELECT COUNT(*) FROM factor_verdicts WHERE run_id = ?", [run_id]
        ).fetchone()[0]
        if count:
            self._conn.execute("DELETE FROM factor_verdicts WHERE run_id = ?", [run_id])
        return count

    def load_verdict_runs(self) -> list[dict]:
        """全部判决按 run 分组，created_at 倒序。"""
        rows = self._conn.execute(
            f"""SELECT run_id, created_at, factor_id, factor_name, expression,
                       {", ".join(_VERDICT_NUMERIC_COLS)}, grade, passed, reasons,
                       objective, params
                FROM factor_verdicts
                ORDER BY created_at DESC, factor_id"""
        ).fetchall()
        runs: dict[str, dict] = {}
        for row in rows:
            run_id = row[0]
            if run_id not in runs:
                runs[run_id] = {
                    "run_id": run_id,
                    "created_at": str(row[1]),
                    "params": json.loads(row[-1]) if row[-1] else {},
                    "factors": [],
                }
            n = len(_VERDICT_NUMERIC_COLS)
            factor = {
                "factor_id": row[2], "factor_name": row[3], "expression": row[4],
                **dict(zip(_VERDICT_NUMERIC_COLS, row[5:5 + n], strict=True)),
                "grade": row[5 + n],
                "passed": row[6 + n],
                "reasons": json.loads(row[7 + n] or "[]"),
                "objective": row[8 + n],
            }
            runs[run_id]["factors"].append(factor)
        return list(runs.values())

    # ------------------------------------------------------------------ #
    # backtest_runs（回测结果留痕, 闭环 v1 DD-5）
    # ------------------------------------------------------------------ #

    def insert_backtest_runs(self, rows: list[dict]) -> None:
        """一次回测(可多策略)的结果入库, 同 (run_id, strategy) 重写幂等。"""
        if not rows:
            return
        created_at = datetime.now()
        for r in rows:
            self._conn.execute(
                f"""INSERT OR REPLACE INTO backtest_runs
                    (run_id, created_at, {", ".join(_BACKTEST_COLS)})
                    VALUES (?, ?, {", ".join("?" for _ in _BACKTEST_COLS)})""",
                [r["run_id"], created_at, *[r.get(c) for c in _BACKTEST_COLS]],
            )

    def delete_backtest_run(self, run_id: str) -> int:
        """删除整轮回测(该 run_id 下全部策略行)。返回删除行数。"""
        count = self._conn.execute(
            "SELECT COUNT(*) FROM backtest_runs WHERE run_id = ?", [run_id]
        ).fetchone()[0]
        if count:
            self._conn.execute("DELETE FROM backtest_runs WHERE run_id = ?", [run_id])
        return count

    def load_backtest_runs(self, limit: int = 100) -> list[dict]:
        """按 run 分组, created_at 倒序。equity_curve/params 保持 JSON 字符串。

        read_only 打开的旧库可能尚无 backtest_runs 表(DDL 只在写模式执行),
        缺表按空结果处理而非报错; 后加的列(trades)按实际列集查询, 旧库缺列
        时该字段回填 None (read_only 不能跑迁移, 不许因此 500)。
        """
        try:
            present = {r[0] for r in self._conn.execute(
                """SELECT column_name FROM information_schema.columns
                   WHERE table_name = 'backtest_runs'""").fetchall()}
            if not present:
                return []
            cols = [c for c in _BACKTEST_COLS if c in present]
            rows = self._conn.execute(
                f"""SELECT run_id, created_at, {", ".join(cols)}
                    FROM backtest_runs ORDER BY created_at DESC, strategy LIMIT ?""",
                [limit],
            ).fetchall()
        except duckdb.CatalogException:
            return []
        runs: dict[str, dict] = {}
        for row in rows:
            run_id = row[0]
            if run_id not in runs:
                runs[run_id] = {"run_id": run_id, "created_at": str(row[1]),
                                "strategies": []}
            strategy = dict(zip(cols, row[2:], strict=True))
            for missing in set(_BACKTEST_COLS) - set(cols):
                strategy[missing] = None
            for col in ("start_date", "end_date"):
                if strategy[col] is not None:
                    strategy[col] = str(strategy[col])
            runs[run_id]["strategies"].append(strategy)
        return list(runs.values())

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
        """全删全建; rows: list[(cal_date, is_open)]。含未来节假日安排。"""
        self._conn.execute("DELETE FROM trade_calendar")
        for cal_date, is_open in rows:
            self._conn.execute(
                "INSERT INTO trade_calendar VALUES (?, ?, ?, now())",
                [cal_date, bool(is_open), source],
            )
        return len(rows)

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
