"""日增量总市值脚本：新浪响应映射、量纲与完整性防线。"""

import builtins
import json
import runpy
import sys

import pytest

from scripts import sync_market_cap


class _Response:
    def __init__(self, text: str) -> None:
        self.text = text

    def raise_for_status(self) -> None:
        return None


class _Session:
    def __init__(self, count: int, rows: list[dict], *, raw_text: str | None = None) -> None:
        self._count = count
        self._rows = rows
        self._raw_text = raw_text
        self.calls: list[tuple[str, dict | None]] = []

    def __enter__(self) -> "_Session":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def get(self, url: str, params: dict | None = None, timeout: int = 0) -> _Response:
        self.calls.append((url, params))
        if "StockCount" in url:
            return _Response(str(self._count))
        return _Response(self._raw_text if self._raw_text is not None else json.dumps(self._rows))


def test_fetch_sina_maps_exchange_prefix_and_converts_wanyuan_to_yuan(monkeypatch):
    rows = [
        {"symbol": "sh600000", "mktcap": "30141783.6615"},
        {"symbol": "sz000001", "mktcap": 21579381.036176},
        {"symbol": "bj920000", "mktcap": 125143.2},
    ]
    session = _Session(count=3, rows=rows)
    monkeypatch.setattr(sync_market_cap.requests, "Session", lambda: session)

    caps = sync_market_cap._fetch_sina(min_count=1)

    assert caps == {
        "600000.SH": pytest.approx(301417836615.0),
        "000001.SZ": pytest.approx(215793810361.76),
        "920000.BJ": pytest.approx(1251432000.0),
    }
    assert len(session.calls) == 2


def test_fetch_sina_rejects_partial_market_even_when_rows_are_valid(monkeypatch):
    rows = [
        {"symbol": "sh600000", "mktcap": "100"},
        {"symbol": "sz000001", "mktcap": "200"},
    ]
    session = _Session(count=3, rows=rows)
    monkeypatch.setattr(sync_market_cap.requests, "Session", lambda: session)

    caps = sync_market_cap._fetch_sina(min_count=1, min_ratio=0.95)

    assert caps is None


def test_fetch_sina_rejects_unknown_exchange_and_nonpositive_cap(monkeypatch):
    rows = [
        {"symbol": "xx123456", "mktcap": "100"},
        {"symbol": "sh600000", "mktcap": "0"},
    ]
    session = _Session(count=2, rows=rows)
    monkeypatch.setattr(sync_market_cap.requests, "Session", lambda: session)

    caps = sync_market_cap._fetch_sina(min_count=1, min_ratio=0.5)

    assert caps is None


def test_module_import_does_not_initialize_optional_akshare(monkeypatch):
    real_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == "akshare" or name.startswith("akshare."):
            raise AssertionError("新浪脚本不应在导入时初始化 AkShare")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    monkeypatch.setattr(sys, "path", sys.path.copy())

    namespace = runpy.run_path(sync_market_cap.__file__, run_name="_sync_cap_import_test")

    assert callable(namespace["_fetch_sina"])


def test_fetch_sina_preserves_permissive_json_format(monkeypatch):
    raw = "/* snapshot */ [{symbol:'sh600000',mktcap:'30141783.6615'}, {symbol:'sz000001',mktcap:2e7,},]"
    session = _Session(count=2, rows=[], raw_text=raw)
    monkeypatch.setattr(sync_market_cap.requests, "Session", lambda: session)

    caps = sync_market_cap._fetch_sina(min_count=1)

    assert caps == {"600000.SH": pytest.approx(301417836615.0), "000001.SZ": 200_000_000_000.0}


@pytest.mark.parametrize("raw", ["not json", "{error:'rate limited'}", "[42]"])
def test_fetch_sina_malformed_response_fails_whole_source(monkeypatch, raw):
    session = _Session(count=1, rows=[], raw_text=raw)
    monkeypatch.setattr(sync_market_cap.requests, "Session", lambda: session)

    assert sync_market_cap._fetch_sina(min_count=1) is None


def test_fetch_sina_keeps_pagination_and_minimum_market_size(monkeypatch):
    class PagedSession(_Session):
        def get(self, url, params=None, timeout=0):
            if params is not None:
                offset = (int(params["page"]) - 1) * 80
                self._rows = [{"symbol": f"sh{600000 + i}", "mktcap": "10"}
                              for i in range(offset, min(offset + 80, self._count))]
            return super().get(url, params=params, timeout=timeout)

    session = PagedSession(count=81, rows=[])
    monkeypatch.setattr(sync_market_cap.requests, "Session", lambda: session)

    caps = sync_market_cap._fetch_sina(min_count=81)

    assert len(caps) == 81
    assert [params["page"] for _, params in session.calls if params is not None] == ["1", "2"]
    assert all(value == 100_000.0 for value in caps.values())
    # 仅为了小样本降低 min_count 的测试不能削弱生产默认最低 4000 条。
    assert sync_market_cap._fetch_sina() is None


def test_sync_market_cap_file_releases_db_lock_during_http_fetch(tmp_path):
    """HTTP 抓取期间不得持有 DuckDB 写锁，允许只读连接并存。"""
    import duckdb

    db = str(tmp_path / "m.duckdb")
    con = duckdb.connect(db)
    con.execute("CREATE TABLE bars (symbol VARCHAR, date DATE)")
    con.execute("INSERT INTO bars VALUES ('600000.SH', '2026-07-24')")
    con.execute(
        "CREATE TABLE fundamental_snapshots (symbol VARCHAR, date DATE, market_cap DOUBLE)"
    )
    con.execute("INSERT INTO fundamental_snapshots VALUES ('600000.SH', '2026-07-24', 1.0)")
    con.close()

    ro_succeeded_during_fetch = False

    def fake_primary(day_yyyymmdd: str) -> dict[str, float]:
        nonlocal ro_succeeded_during_fetch
        ro = duckdb.connect(db, read_only=True)
        try:
            assert ro.execute("SELECT COUNT(*) FROM bars").fetchone()[0] == 1
            ro_succeeded_during_fetch = True
        finally:
            ro.close()
        return {"600000.SH": 123_456.0}

    result = sync_market_cap.sync_market_cap_file(
        db,
        fetch_primary=fake_primary,
        fetch_fallback=lambda: None,
        fetch_tertiary=lambda: None,
    )

    assert ro_succeeded_during_fetch is True
    assert result == {"day": "2026-07-24", "updated": 1, "source": "tushare"}
