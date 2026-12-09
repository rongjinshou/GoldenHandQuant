"""数据质量门禁测试（2026-07-10 六西格玛体检 B3）。"""

from datetime import date, datetime
from pathlib import Path

import pytest

from src.domain.market.services.feature_engine import compute_features
from src.domain.market.value_objects.bar import Bar
from src.domain.market.value_objects.timeframe import Timeframe
from src.infrastructure.persistence import data_quality
from src.infrastructure.persistence.data_quality import (
    FAIL,
    PASS,
    SKIP,
    WARN,
    has_failure,
    run_quality_checks,
)
from src.infrastructure.persistence.market_data_store import MarketDataStore


@pytest.fixture(autouse=True)
def guard_cross_source_paths(monkeypatch, tmp_path):
    """在 ATTACH 前拒绝本用例临时目录外的对照库，避免默认路径读取生产数据。"""
    attach = data_quality._attach_ts

    def guarded_attach(conn, ts_db_path: str, alias: str) -> bool:
        if not Path(ts_db_path).resolve().is_relative_to(tmp_path.resolve()):
            pytest.fail(f"对照库必须显式指向测试临时目录: {ts_db_path}")
        return attach(conn, ts_db_path, alias)

    monkeypatch.setattr(data_quality, "_attach_ts", guarded_attach)


@pytest.fixture
def absent_ts_db(tmp_path):
    return str(tmp_path / "absent_tushare.duckdb")


@pytest.fixture
def store():
    s = MarketDataStore(":memory:")
    yield s
    s.close()


def _bars(symbol: str, start: str, n: int) -> list[Bar]:
    from datetime import timedelta
    t0 = datetime.strptime(start, "%Y-%m-%d")
    out = []
    prev_close = 10.0
    for i in range(n):
        close = 10.0 + (i % 7) * 0.3 + i * 0.01  # 有方差的假行情
        out.append(Bar(
            symbol=symbol, timestamp=t0 + timedelta(days=i),
            timeframe=Timeframe.DAY_1,
            open=close - 0.1, high=close + 0.2, low=close - 0.2,
            close=close, volume=1000.0 + i, prev_close=prev_close,
        ))
        prev_close = close
    return out


def _seed_healthy(store: MarketDataStore, symbol="000001.SZ", n=400) -> date:
    """入库 n 天 bars + 对应特征, 返回最新 bar 日期。"""
    store.upsert_instruments(
        [{"symbol": symbol, "name": symbol, "list_date": None, "delist_date": None}],
        "qmt",
    )
    bars = _bars(symbol, "2024-01-01", n)
    store.upsert_bars(bars, "qmt")
    df = store.load_bars_df([symbol], "2024-01-01", "2099-01-01", "qmt")
    store.upsert_features_df(compute_features(df), 1)
    return bars[-1].timestamp.date()


def _by_name(results, name):
    return next(r for r in results if r.name == name)


class TestQualityGates:
    def test_healthy_store_all_pass(self, store, absent_ts_db):
        last = _seed_healthy(store)

        results = run_quality_checks(store, today=last, ts_db_path=absent_ts_db)

        # fundamentals 为空只 WARN, 不构成 FAIL
        assert not has_failure(results)
        assert _by_name(results, "特征成熟区 NULL(固化哨兵)").status == PASS
        assert _by_name(results, "数据新鲜度").status == PASS
        assert _by_name(results, "市值跨源偏差(C8)").status == SKIP
        assert _by_name(results, "instruments 名称新鲜度(C9)").status == SKIP

    def test_mature_null_ma20_fails(self, store, absent_ts_db):
        """固化事故哨兵: 成熟区出现 NULL ma_20 必须 FAIL(零容忍)。"""
        last = _seed_healthy(store)
        store._conn.execute(
            """UPDATE stock_features SET ma_20 = NULL
               WHERE date = (SELECT MAX(date) FROM stock_features)"""
        )

        results = run_quality_checks(store, today=last, ts_db_path=absent_ts_db)

        assert _by_name(results, "特征成熟区 NULL(固化哨兵)").status == FAIL
        assert has_failure(results)

    def test_warmup_nulls_do_not_fail(self, store, absent_ts_db):
        """预热区(次新股)NULL 合法: 只有 30 天历史的股票整窗 NULL 不触发哨兵。"""
        last = _seed_healthy(store)          # 健康主体
        _seed_new_listing(store, last)       # 次新股, ma_20 天然 NULL

        results = run_quality_checks(store, today=last, ts_db_path=absent_ts_db)

        assert _by_name(results, "特征成熟区 NULL(固化哨兵)").status == PASS

    def test_staleness_warn_then_fail(self, store, absent_ts_db):
        from datetime import timedelta
        last = _seed_healthy(store)

        warn_results = run_quality_checks(store, today=last + timedelta(days=8), ts_db_path=absent_ts_db)
        fail_results = run_quality_checks(store, today=last + timedelta(days=12), ts_db_path=absent_ts_db)

        assert _by_name(warn_results, "数据新鲜度").status == WARN
        assert _by_name(fail_results, "数据新鲜度").status == FAIL

    def test_empty_store_fails_freshness(self, store, absent_ts_db):
        results = run_quality_checks(store, today=date(2026, 7, 10), ts_db_path=absent_ts_db)

        assert _by_name(results, "数据新鲜度").status == FAIL

    def test_latest_date_feature_coverage_prevents_global_max_false_green(self, store, absent_ts_db):
        """两表 MAX(date) 相同不能代表全市场已对齐: 仅少数股票更新也必须 FAIL。"""
        last = _seed_healthy(store, "000001.SZ")
        store.upsert_instruments(
            [{"symbol": "000002.SZ", "name": "000002.SZ", "list_date": None, "delist_date": None}],
            "qmt",
        )
        store.upsert_bars(_bars("000002.SZ", "2024-01-01", 400), "qmt")

        results = run_quality_checks(store, today=last, ts_db_path=absent_ts_db)

        assert _by_name(results, "最新交易日特征覆盖率").status == FAIL
        assert has_failure(results)

    def test_latest_date_feature_coverage_excludes_index_not_in_instruments(self, store, absent_ts_db):
        """趋势闸指数只有 bars、没有基本面/特征，不属于可投资股票覆盖分母。"""
        last = _seed_healthy(store, "000001.SZ")
        store.upsert_bars(_bars("000852.SH", "2024-01-01", 400), "qmt")

        results = run_quality_checks(store, today=last, ts_db_path=absent_ts_db)

        assert _by_name(results, "最新交易日特征覆盖率").status == PASS
        assert not has_failure(results)


def _seed_new_listing(store: MarketDataStore, last: date, symbol="301999.SZ"):
    from datetime import timedelta
    start = (last - timedelta(days=29)).strftime("%Y-%m-%d")
    store.upsert_instruments(
        [{"symbol": symbol, "name": symbol, "list_date": None, "delist_date": None}],
        "qmt",
    )
    bars = _bars(symbol, start, 30)
    store.upsert_bars(bars, "qmt")
    df = store.load_bars_df([symbol], start, "2099-01-01", "qmt")
    store.upsert_features_df(compute_features(df), 1)


class TestCrossSourceChecks:
    """C8 市值跨源偏差 / C9 名称新鲜度(0712-mc1 DD-4)。"""

    def _mk_ts(self, path, mv_factor=1.0, fresh_names=True):
        import duckdb
        ts = duckdb.connect(str(path))
        ts.execute("CREATE TABLE ts_daily_basic (ts_code VARCHAR, trade_date VARCHAR, total_mv DOUBLE)")
        ts.execute("CREATE TABLE ts_stock_basic (ts_code VARCHAR, name VARCHAR, list_status VARCHAR)")
        for i in range(20):
            sym = f"6001{i:02d}.SH"
            ts.execute("INSERT INTO ts_daily_basic VALUES (?, '20260710', ?)",
                       [sym, 100.0 * mv_factor])  # 万元
            ts.execute("INSERT INTO ts_stock_basic VALUES (?, ?, 'L')",
                       [sym, f"新名{i}" if not fresh_names else f"名{i}"])
        ts.close()

    def _mk_market(self, con):
        con.execute("""CREATE TABLE IF NOT EXISTS _t AS SELECT 1""")  # noop 防空库
        for i in range(20):
            sym = f"6001{i:02d}.SH"
            con.execute(
                "INSERT INTO fundamental_snapshots VALUES (?, DATE '2026-07-10', 'qmt', ?, "
                "DATE '2000-01-01', ?, NULL,NULL,NULL,NULL,NULL,NULL)",
                [sym, f"名{i}", 100.0 * 1e4])
            con.execute("INSERT INTO instruments VALUES (?, 'qmt', ?, DATE '2000-01-01', NULL, now())",
                        [sym, f"名{i}"])

    def test_cap_check_pass_fail_skip(self, tmp_path):
        from src.infrastructure.persistence.data_quality import check_cap_cross_source
        from src.infrastructure.persistence.market_data_store import MarketDataStore
        store = MarketDataStore(str(tmp_path / "m.duckdb"), read_only=False)
        self._mk_market(store._conn)

        ts_ok = tmp_path / "ts_ok.duckdb"
        self._mk_ts(ts_ok)
        r = check_cap_cross_source(store._conn, str(ts_ok), sample=20)
        assert r.status == "PASS"

        ts_bad = tmp_path / "ts_bad.duckdb"
        self._mk_ts(ts_bad, mv_factor=2.0)   # 全部偏差 50% → FAIL
        r2 = check_cap_cross_source(store._conn, str(ts_bad), sample=20)
        assert r2.status == "FAIL"

        r3 = check_cap_cross_source(store._conn, str(tmp_path / "absent.duckdb"), sample=20)
        assert r3.status == "SKIP"
        store.close()

    def test_name_freshness_warn_and_pass(self, tmp_path):
        from src.infrastructure.persistence.data_quality import check_name_freshness
        from src.infrastructure.persistence.market_data_store import MarketDataStore
        store = MarketDataStore(str(tmp_path / "m2.duckdb"), read_only=False)
        self._mk_market(store._conn)

        ts_stale = tmp_path / "ts_stale.duckdb"
        self._mk_ts(ts_stale, fresh_names=False)   # 20 只名称全不一致
        r = check_name_freshness(store._conn, str(ts_stale), warn_threshold=5)
        assert r.status == "WARN" and "20" in r.detail

        ts_fresh = tmp_path / "ts_fresh.duckdb"
        self._mk_ts(ts_fresh, fresh_names=True)
        r2 = check_name_freshness(store._conn, str(ts_fresh), warn_threshold=5)
        assert r2.status == "PASS"
        store.close()

    def test_trade_calendar_horizon_skip_warn_fail_pass(self, store):
        from src.infrastructure.persistence.data_quality import check_trade_calendar_horizon

        # 空表 SKIP（不干扰纯内存回测/单测 fixture）
        assert check_trade_calendar_horizon(store._conn, today=date(2026, 12, 9)).status == SKIP

        store.save_trade_calendar(
            [(date(2026, 12, 30), True), (date(2026, 12, 31), True)],
            source="test",
        )
        # 距年末仅剩 22 天 < 25 天 -> WARN
        assert check_trade_calendar_horizon(store._conn, today=date(2026, 12, 9)).status == WARN
        # 已跨入 2027-01-04 而日历仍停在 2026-12-31 -> FAIL
        assert check_trade_calendar_horizon(store._conn, today=date(2027, 1, 4)).status == FAIL
        # 前瞻充足 -> PASS
        assert check_trade_calendar_horizon(store._conn, today=date(2026, 11, 1)).status == PASS
