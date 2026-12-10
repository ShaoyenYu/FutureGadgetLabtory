"""Opt-in, read-only G-002/ live Eastmoney parity checks.

Run with G001_TEST_LIVE_NAV=1; never creates tables or updates data.
"""

import asyncio
import datetime as dt
import os
import sys
import time
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient

from main import app
from clients.fund_nav import get_fund_data_from_api
from clients.g002_nav import close_pg_pool
from services.ledger_sync import connect_pg, load_pg_config
from services.portfolio import parse_fund_records


@unittest.skipUnless(os.environ.get("G001_TEST_LIVE_NAV") == "1", "Opt-in live database/network test")
class TestG002NavIntegration(unittest.TestCase):
    def setUp(self):
        self.conn = connect_pg(load_pg_config())
        self.addCleanup(self.conn.close)
        self.conn.set_session(readonly=True)
        with self.conn.cursor() as cursor:
            cursor.execute("SET statement_timeout = 15000")

    def test_sample_history_matches_eastmoney(self):
        start, end = dt.date(2026, 2, 9), dt.date(2026, 2, 13)
        for code in ("000001", "015202", "110011"):
            with self.subTest(code=code):
                started = time.perf_counter()
                with self.conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT date, net_asset_value, accumulated_asset_value "
                        "FROM public.fund_nav WHERE fund_id = %s AND date BETWEEN %s AND %s ORDER BY date",
                        (code, start, end),
                    )
                    rows = cursor.fetchall()
                db_seconds = time.perf_counter() - started
                self.assertTrue(rows, f"No database sample for {code}")
                database_records = [
                    {"FSRQ": date.isoformat(), "DWJZ": str(unit), "LJJZ": str(acc)}
                    for date, unit, acc in rows
                ]
                started = time.perf_counter()
                remote_records, error, debug = asyncio.run(get_fund_data_from_api(code, start, end))
                api_seconds = time.perf_counter() - started
                self.assertIsNone(error)
                self.assertFalse(debug.get("page_errors"), "Remote sample history is incomplete")
                self.assertEqual(parse_fund_records(database_records), parse_fund_records(remote_records))
                print(f"PARITY {code}: rows={len(rows)} db={db_seconds:.3f}s api={api_seconds:.3f}s")

    def test_fund_date_query_uses_index(self):
        with self.conn.cursor() as cursor:
            cursor.execute(
                "EXPLAIN (FORMAT JSON) SELECT date, net_asset_value, accumulated_asset_value "
                "FROM public.fund_nav WHERE fund_id = %s AND date BETWEEN %s AND %s ORDER BY date",
                ("000001", dt.date(2026, 2, 9), dt.date(2026, 2, 13)),
            )
            plan = cursor.fetchone()[0][0]["Plan"]

        def index_names(node):
            names = [node["Index Name"]] if "Index Name" in node else []
            return names + [name for child in node.get("Plans", []) for name in index_names(child)]

        indexes = index_names(plan)
        self.assertTrue(indexes, "Expected existing (fund_id, date) primary key index")
        print(f"QUERY INDEX: {indexes}")

    def test_v2_fastapi_endpoints_live_db(self):
        self.addCleanup(close_pg_pool)
        with TestClient(app) as client:
            single_resp = client.get(
                "/api/v2/fund/000001",
                params={"start_date": "2026-02-09", "end_date": "2026-02-13"},
            )
            self.assertEqual(single_resp.status_code, 200)
            single_payload = single_resp.json()
            self.assertEqual(single_payload["source"], "g002_pg")
            self.assertEqual(len(single_payload["data"]), 5)

            portfolio_resp = client.post(
                "/api/v2/portfolio",
                json={
                    "items": [
                        {"code": "000001", "shares": 100},
                        {"code": "015202", "shares": 200},
                        {"code": "110011", "shares": 150},
                    ],
                    "start_date": "2026-02-09",
                    "end_date": "2026-02-13",
                    "align_mode": "forward_fill",
                },
            )
            self.assertEqual(portfolio_resp.status_code, 200)
            portfolio_payload = portfolio_resp.json()
            self.assertEqual(portfolio_payload["source"], "g002_pg")
            self.assertEqual(len(portfolio_payload["funds"]), 3)
            self.assertEqual(portfolio_payload["portfolio"]["actual_start_date"], "2026-02-09")
            self.assertEqual(portfolio_payload["portfolio"]["actual_end_date"], "2026-02-13")


if __name__ == "__main__":
    unittest.main()
