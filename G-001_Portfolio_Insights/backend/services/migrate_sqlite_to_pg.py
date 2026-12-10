"""One-shot migration and verification from local SQLite ledger DB to G-002 PostgreSQL (`ledger` schema)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.ledger_analytics import get_ledger_summary  # noqa: E402
from services.ledger_db import (  # noqa: E402
    DEFAULT_DB_PATH,
    close_ledger_pg_pool,
    get_connection,
    init_db,
    set_sync_meta,
    upsert_aliases,
    upsert_funds,
    upsert_nav_cache,
    upsert_transactions,
)

TABLES = ("funds", "fund_name_aliases", "fund_nav_cache", "fund_transactions", "sync_metadata")


def _read_sqlite_snapshot(sqlite_path: Path) -> Dict[str, List[Dict[str, Any]]]:
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"SQLite ledger DB not found: {sqlite_path}")
    data: Dict[str, List[Dict[str, Any]]] = {}
    with get_connection(db_path=sqlite_path) as sconn:
        for tbl in TABLES:
            rows = sconn.execute(f"SELECT * FROM {tbl}").fetchall()
            data[tbl] = [dict(r) for r in rows]
    return data


def _count_pg_tables(pg_config_path: str | None = None) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    with get_connection(db_path=None, pg_config_path=pg_config_path) as pconn:
        for tbl in TABLES:
            row = pconn.execute(f"SELECT COUNT(*) FROM ledger.{tbl}").fetchone()
            counts[tbl] = int(row[0] or 0)
    return counts


def migrate_and_verify(
    sqlite_path: Path,
    pg_config_path: str | None = None,
    verify_only: bool = False,
) -> Dict[str, Any]:
    # Ensure PG mode is not overridden by environment during migration/verification
    old_env = os.environ.pop("G001_LEDGER_DB_PATH", None)
    try:
        snapshot = _read_sqlite_snapshot(sqlite_path)
        sqlite_counts = {tbl: len(rows) for tbl, rows in snapshot.items()}

        pg_target = init_db(db_path=None, pg_config_path=pg_config_path)

        if not verify_only:
            with get_connection(db_path=None, pg_config_path=pg_config_path) as pconn:
                upsert_funds(pconn, snapshot["funds"])
                upsert_aliases(pconn, snapshot["fund_name_aliases"])
                upsert_nav_cache(pconn, snapshot["fund_nav_cache"])
                upsert_transactions(pconn, snapshot["fund_transactions"])
                for meta in snapshot["sync_metadata"]:
                    set_sync_meta(
                        pconn,
                        key=meta["key"],
                        value=meta["value"],
                        updated_at=meta.get("updated_at"),
                    )
                pconn.commit()

        pg_counts = _count_pg_tables(pg_config_path=pg_config_path)
        count_mismatches = {
            tbl: {"sqlite": sqlite_counts[tbl], "postgres": pg_counts[tbl]}
            for tbl in TABLES
            if sqlite_counts[tbl] != pg_counts[tbl]
        }
        if count_mismatches:
            raise RuntimeError(f"Row count mismatch: {json.dumps(count_mismatches, ensure_ascii=False)}")

        sqlite_summary = get_ledger_summary(db_path=sqlite_path)
        pg_summary = get_ledger_summary(db_path=None)

        s_bounds = sqlite_summary["date_bounds"]
        p_bounds = pg_summary["date_bounds"]
        s_over = sqlite_summary["overview"]
        p_over = pg_summary["overview"]

        checks = {
            "total_records": (s_bounds["total_records"], p_bounds["total_records"]),
            "unmatched_count": (s_bounds["unmatched_count"], p_bounds["unmatched_count"]),
            "holdings_count": (len(sqlite_summary["holdings"]), len(pg_summary["holdings"])),
            "market_value": (s_over["market_value"], p_over["market_value"]),
            "total_pnl": (s_over["total_pnl"], p_over["total_pnl"]),
        }
        summary_diffs: Dict[str, Any] = {}
        for k, (sv, pv) in checks.items():
            if isinstance(sv, float) or isinstance(pv, float):
                if abs(float(sv) - float(pv)) > 0.01:
                    summary_diffs[k] = {"sqlite": sv, "postgres": pv}
            elif sv != pv:
                summary_diffs[k] = {"sqlite": sv, "postgres": pv}

        if summary_diffs:
            raise RuntimeError(f"Summary mismatch: {json.dumps(summary_diffs, ensure_ascii=False)}")

        return {
            "status": "OK",
            "verify_only": verify_only,
            "sqlite_path": str(sqlite_path),
            "pg_target": str(pg_target),
            "row_counts": pg_counts,
            "summary_check": {
                "total_records": p_bounds["total_records"],
                "unmatched_count": p_bounds["unmatched_count"],
                "holdings_count": len(pg_summary["holdings"]),
                "market_value": p_over["market_value"],
                "total_pnl": p_over["total_pnl"],
            },
        }
    finally:
        if old_env is not None:
            os.environ["G001_LEDGER_DB_PATH"] = old_env
        close_ledger_pg_pool()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite-path", default=str(DEFAULT_DB_PATH), help="Source SQLite DB path")
    parser.add_argument("--pg-config", help="Override G-002 PG config.yaml path")
    parser.add_argument("--verify-only", action="store_true", help="Verify counts and summary without writing")
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    result = migrate_and_verify(
        sqlite_path=Path(args.sqlite_path),
        pg_config_path=args.pg_config,
        verify_only=args.verify_only,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
