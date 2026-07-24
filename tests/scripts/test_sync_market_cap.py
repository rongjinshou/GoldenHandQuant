"""日增量总市值脚本：新浪响应映射、量纲与完整性防线。"""

import json

import pytest

from scripts import sync_market_cap


class _Response:
    def __init__(self, text: str) -> None:
        self.text = text

    def raise_for_status(self) -> None:
        return None


class _Session:
    def __init__(self, count: int, rows: list[dict]) -> None:
        self._count = count
        self._rows = rows
        self.calls: list[tuple[str, dict | None]] = []

    def __enter__(self) -> "_Session":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def get(self, url: str, params: dict | None = None, timeout: int = 0) -> _Response:
        self.calls.append((url, params))
        if "StockCount" in url:
            return _Response(str(self._count))
        return _Response(json.dumps(self._rows))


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
