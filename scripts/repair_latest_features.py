"""修复最新 QMT 交易日的可投资股票逐标特征覆盖缺口。

适用于 bars 已补齐、但增量特征重算被校验拒绝或中断的场景。默认只报告，
显式传入 ``--apply`` 才会基于本地 bars 离线重算；不连接 QMT、不拉取外部数据。

用法:
  python scripts/repair_latest_features.py
  python scripts/repair_latest_features.py --apply
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date

sys.path.insert(0, os.getcwd())

from src.application.market_data_app import MarketDataAppService  # noqa: E402
from src.domain.market.services.feature_engine import FEATURE_VERSION  # noqa: E402
from src.infrastructure.persistence.data_quality import (  # noqa: E402
    has_failure,
    run_quality_checks,
)
from src.infrastructure.persistence.market_data_store import (  # noqa: E402
    MarketDataStore,
)

DEFAULT_DB = "data/market.duckdb"
SOURCE = "qmt"


def _latest_date_and_missing(conn) -> tuple[date | None, list[str], int]:
    latest = conn.execute(
        "SELECT MAX(date) FROM bars WHERE source = ?",
        [SOURCE],
    ).fetchone()[0]
    if latest is None:
        return None, [], 0

    rows = conn.execute(
        """WITH eligible AS (
               SELECT b.symbol
               FROM bars b
               JOIN instruments i
                 ON i.symbol = b.symbol AND i.source = b.source
               WHERE b.source = ?
               GROUP BY b.symbol
               HAVING MAX(b.date) = ? AND COUNT(*) >= 2
           ),
           covered AS (
               SELECT DISTINCT symbol
               FROM stock_features
               WHERE feature_version = ? AND date = ?
           )
           SELECT e.symbol
           FROM eligible e
           LEFT JOIN covered c USING (symbol)
           WHERE c.symbol IS NULL
           ORDER BY e.symbol""",
        [SOURCE, latest, FEATURE_VERSION, latest],
    ).fetchall()
    eligible = conn.execute(
        """SELECT COUNT(*) FROM (
               SELECT b.symbol
               FROM bars b
               JOIN instruments i
                 ON i.symbol = b.symbol AND i.source = b.source
               WHERE b.source = ?
               GROUP BY b.symbol
               HAVING MAX(b.date) = ? AND COUNT(*) >= 2
           )""",
        [SOURCE, latest],
    ).fetchone()[0]
    return latest, [row[0] for row in rows], int(eligible)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="写库重算；不传时仅报告覆盖缺口",
    )
    args = parser.parse_args()

    store = MarketDataStore(args.db, read_only=not args.apply)
    try:
        latest, missing, eligible = _latest_date_and_missing(store._conn)
        if latest is None:
            raise SystemExit("无 QMT bars，无法修复")

        covered = eligible - len(missing)
        print(
            f"最新 QMT 交易日 {latest}: {covered}/{eligible} 已覆盖，"
            f"缺 {len(missing)} 只"
        )
        if not missing:
            print("✓ 无需修复")
            return
        if not args.apply:
            print("[干跑] 未写库；加 --apply 离线重算缺失股票。")
            return

        service = MarketDataAppService(
            store,
            history_fetcher=None,  # type: ignore[arg-type]
            fundamental_fetcher=None,  # type: ignore[arg-type]
            source=SOURCE,
        )
        target = latest.isoformat()
        recomputed = service.ensure_features(
            missing,
            target,
            target,
            bars_refreshed=set(missing),
        )
        _, remaining, _ = _latest_date_and_missing(store._conn)
        print(f"重算 {recomputed} 只；剩余缺口 {len(remaining)} 只")
        if remaining:
            raise SystemExit(1)

        results = run_quality_checks(store, today=date.today())
        for result in results:
            print(f"[{result.status}] {result.name}: {result.detail}")
        if has_failure(results):
            raise SystemExit(1)
        print("✓ 最新交易日特征覆盖已修复，数据质量门禁通过")
    finally:
        store.close()


if __name__ == "__main__":
    main()
