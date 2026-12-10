"""Offline regression checks for NAV endpoints and their upstream contract."""

import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import app
from clients.fund_nav import get_fund_data_from_api
from clients.g002_nav import G002NavDatabaseError
from services.portfolio import parse_fund_records, parse_holding_records


RECORDS = [
    {"FSRQ": "2026-02-11", "DWJZ": "1.2500", "LJJZ": "1.5000"},
    {"FSRQ": "2026-02-10", "DWJZ": "1.0000", "LJJZ": "1.2000"},
]
RANGE = {"start_date": "2026-02-10", "end_date": "2026-02-11"}


class TestNavEndpoints(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)
        self.fetch_patch = patch("api.fund_data.get_fund_data_from_api", new_callable=AsyncMock)
        self.fetch = self.fetch_patch.start()
        self.addCleanup(self.fetch_patch.stop)
        self.fetch.return_value = (RECORDS, None, {"source": "fixture"})

    def portfolio(self, items=None, **dates):
        return self.client.post("/api/portfolio", json={
            "items": items if items is not None else [{"code": "000001", "shares": 100}],
            **RANGE, **dates,
        })

    def test_single_nav_schema_sorting_and_leading_zero(self):
        response = self.client.get("/api/fund/000001", params=RANGE)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["fund_code"], "000001")
        self.assertEqual(payload["data"], [
            {"date": "2026-02-10", "value": 1.0, "cumulative_value": 1.2},
            {"date": "2026-02-11", "value": 1.25, "cumulative_value": 1.5},
        ])
        self.fetch.assert_awaited_once_with("000001", dt.date(2026, 2, 10), dt.date(2026, 2, 11))

    def test_invalid_date_and_reversed_range_do_not_fetch(self):
        for params in ({**RANGE, "start_date": "invalid"},
                       {**RANGE, "start_date": "2026-02-12"}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get("/api/fund/000001", params=params).status_code, 400)
        self.fetch.assert_not_awaited()

    def test_future_end_is_capped_at_today(self):
        response = self.client.get("/api/fund/000001", params={
            "start_date": "2026-02-10", "end_date": "2099-01-01",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.fetch.await_args.args[2], dt.date.today())

    def test_single_no_data_and_upstream_error(self):
        for result, status in (([], 404), (None, 500)):
            with self.subTest(status=status):
                self.fetch.return_value = (result, "upstream failure" if result is None else None, {})
                self.assertEqual(self.client.get("/api/fund/000001", params=RANGE).status_code, status)

    def test_portfolio_amounts_and_normalization(self):
        response = self.portfolio([
            {"code": "000001", "shares": 100}, {"code": "110011", "shares": 200},
        ])
        self.assertEqual(response.status_code, 200)
        portfolio = response.json()["portfolio"]
        self.assertEqual(portfolio["base_total_value"], 300)
        self.assertEqual(portfolio["base_value"], 360)
        self.assertEqual(portfolio["data"][1]["total_value"], 375)
        self.assertEqual(portfolio["data"][1]["normalized_total_value"], 1.25)
        self.assertEqual(portfolio["data"][1]["normalized_value"], 1.25)

    def test_portfolio_empty_and_nonpositive_shares(self):
        for items in ([], [{"code": "000001", "shares": 0}],
                      [{"code": "000001", "shares": -1}]):
            with self.subTest(items=items):
                self.assertEqual(self.portfolio(items).status_code, 400)
        self.fetch.assert_not_awaited()

    def test_portfolio_invalid_range(self):
        self.assertEqual(self.portfolio(start_date="bad").status_code, 400)
        self.fetch.assert_not_awaited()

    def test_portfolio_no_data_and_upstream_failure(self):
        for result, status in ((([], None, {}), 404), ((None, "upstream failure", {}), 502)):
            with self.subTest(status=status):
                self.fetch.return_value = result
                self.assertEqual(self.portfolio().status_code, status)

    def test_partial_portfolio_has_warning(self):
        self.fetch.side_effect = [(RECORDS, None, {}), ([], None, {})]
        response = self.portfolio([
            {"code": "000001", "shares": 100}, {"code": "110011", "shares": 200},
        ])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["warnings"], [{"code": "110011", "error": "No data found"}])

    def test_nullable_accumulated_nav_is_supported(self):
        # G-002 permits NULL accumulated_asset_value; it must not crash the API.
        self.fetch.return_value = ([{"FSRQ": "2026-02-10", "DWJZ": "1.0", "LJJZ": None}], None, {})
        response = self.client.get("/api/fund/000001", params=RANGE)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["data"][0]["cumulative_value"])


class TestNavClient(unittest.IsolatedAsyncioTestCase):
    async def fetch(self, handler):
        # Preserve the real AsyncClient class while replacing its transport.
        client_class = httpx.AsyncClient
        with patch("clients.fund_nav.httpx.AsyncClient", side_effect=lambda **kw: client_class(
            transport=httpx.MockTransport(handler), **kw,
        )):
            return await get_fund_data_from_api("000001", dt.date(2026, 2, 10), dt.date(2026, 2, 11))

    async def test_pagination_and_inclusive_date_parameters(self):
        pages = []

        def handler(request):
            self.assertEqual(request.url.params["startDate"], "2026-02-10")
            self.assertEqual(request.url.params["endDate"], "2026-02-11")
            page = int(request.url.params["pageIndex"])
            pages.append(page)
            return httpx.Response(200, json={"ErrCode": 0, "TotalCount": 21, "Data": {
                "LSJZList": [RECORDS[page - 1]],
            }})

        records, error, _ = await self.fetch(handler)
        self.assertIsNone(error)
        self.assertEqual(sorted(pages), [1, 2])
        self.assertEqual(records, RECORDS)

    async def test_empty_history(self):
        records, error, _ = await self.fetch(lambda request: httpx.Response(
            200, json={"ErrCode": 0, "TotalCount": 0},
        ))
        self.assertEqual(records, [])
        self.assertIsNone(error)

    async def test_upstream_http_failure(self):
        records, error, _ = await self.fetch(lambda request: httpx.Response(503))
        self.assertIsNone(records)
        self.assertIsNotNone(error)

    async def test_upstream_business_failure(self):
        records, error, _ = await self.fetch(lambda request: httpx.Response(
            200, json={"ErrCode": 1, "ErrMsg": "unavailable"},
        ))
        self.assertIsNone(records)
        self.assertIn("unavailable", error)

    async def test_failed_page_must_not_be_successful_partial_history(self):
        def handler(request):
            if request.url.params["pageIndex"] == "2":
                return httpx.Response(503)
            return httpx.Response(200, json={"ErrCode": 0, "TotalCount": 21,
                                           "Data": {"LSJZList": [RECORDS[0]]}})

        _, error, _ = await self.fetch(handler)
        self.assertIsNotNone(error, "Incomplete NAV history must be surfaced as a fetch error")


class TestG002MappingContract(unittest.TestCase):
    def test_database_numeric_fields_can_reuse_existing_parsers(self):
        from decimal import Decimal

        # Proposed adapter contract, not a live database integration test.
        row = (dt.date(2026, 2, 10), Decimal("1234.5678"), Decimal("1500.1234"))
        records = [{"FSRQ": row[0].isoformat(), "DWJZ": str(row[1]), "LJJZ": str(row[2])}]
        self.assertEqual(parse_fund_records(records)[0]["value"], 1234.5678)
        self.assertAlmostEqual(parse_holding_records(records, 10)[0]["amount"], 12345.678)


class TestNavV2Endpoints(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)
        self.single_patch = patch("api.fund_data.get_fund_nav_from_db", new_callable=AsyncMock)
        self.batch_patch = patch("api.fund_data.get_funds_nav_batch_from_db", new_callable=AsyncMock)
        self.single_fetch = self.single_patch.start()
        self.batch_fetch = self.batch_patch.start()
        self.addCleanup(self.single_patch.stop)
        self.addCleanup(self.batch_patch.stop)

        self.single_fetch.return_value = (
            [
                {"FSRQ": "2026-02-10", "DWJZ": "1.0000", "LJJZ": "1.2000"},
                {"FSRQ": "2026-02-11", "DWJZ": "1.2500", "LJJZ": None},
            ],
            {
                "source": "g002_pg",
                "query_ms": 12.5,
                "count": 2,
                "missing_cumulative_count": 1,
                "start_date": "2026-02-10",
                "end_date": "2026-02-11",
                "latest_date": "2026-02-11",
            },
        )
        self.batch_fetch.return_value = (
            {
                "000001": [
                    {"FSRQ": "2026-02-10", "DWJZ": "1.0000", "LJJZ": "1.2000"},
                    {"FSRQ": "2026-02-11", "DWJZ": "1.1000", "LJJZ": "1.3000"},
                ],
                "015202": [
                    {"FSRQ": "2026-02-10", "DWJZ": "2.0000", "LJJZ": "2.0000"},
                ],
            },
            {
                "source": "g002_pg",
                "query_ms": 18.0,
                "fund_count": 2,
                "row_count": 3,
                "missing_cumulative_count": 0,
            },
        )

    def portfolio_v2(self, items=None, **kwargs):
        return self.client.post("/api/v2/portfolio", json={
            "items": items if items is not None else [
                {"code": "000001", "shares": 100},
                {"code": "015202", "shares": 100},
            ],
            **RANGE,
            **kwargs,
        })

    def test_v2_single_nav_schema_leading_zero_and_nullable_cumulative(self):
        response = self.client.get("/api/v2/fund/000001", params=RANGE)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["fund_code"], "000001")
        self.assertEqual(payload["source"], "g002_pg")
        self.assertEqual(payload["data"], [
            {"date": "2026-02-10", "value": 1.0, "cumulative_value": 1.2},
            {"date": "2026-02-11", "value": 1.25, "cumulative_value": None},
        ])
        self.single_fetch.assert_awaited_once_with("000001", dt.date(2026, 2, 10), dt.date(2026, 2, 11))

    def test_v2_single_invalid_range_empty_and_db_error(self):
        for params in ({**RANGE, "start_date": "bad"}, {**RANGE, "start_date": "2026-02-12"}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get("/api/v2/fund/000001", params=params).status_code, 400)
        self.single_fetch.assert_not_awaited()

        self.single_fetch.return_value = ([], {"source": "g002_pg", "count": 0})
        self.assertEqual(self.client.get("/api/v2/fund/000001", params=RANGE).status_code, 404)

        self.single_fetch.side_effect = G002NavDatabaseError("G-002 数据库查询失败: OperationalError")
        resp = self.client.get("/api/v2/fund/000001", params=RANGE)
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json()["source"], "g002_pg")

    def test_v2_portfolio_forward_fill_prevents_false_drawdown(self):
        response = self.portfolio_v2()
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["source"], "g002_pg")
        self.batch_fetch.assert_awaited_once_with(["000001", "015202"], dt.date(2026, 2, 10), dt.date(2026, 2, 11))
        portfolio = payload["portfolio"]
        self.assertEqual(portfolio["align_mode"], "forward_fill")
        self.assertTrue(portfolio["cumulative_complete"])
        self.assertEqual(portfolio["latest_disclosed_dates"], {"000001": "2026-02-11", "015202": "2026-02-10"})
        # 2026-02-11 carries forward 015202 (2.0 * 100 = 200) + 000001 (1.1 * 100 = 110) = 310
        self.assertEqual(portfolio["data"][1]["total_value"], 310.0)
        self.assertEqual(portfolio["data"][1]["carried_forward_codes"], ["015202"])
        self.assertEqual(payload["meta"]["carried_forward_points"], 1)

    def test_v2_portfolio_common_dates_and_nullable_cumulative(self):
        resp_common = self.portfolio_v2(align_mode="common_dates")
        self.assertEqual(resp_common.status_code, 200)
        common_data = resp_common.json()["portfolio"]["data"]
        self.assertEqual([d["date"] for d in common_data], ["2026-02-10"])

        self.batch_fetch.return_value = (
            {
                "000001": [
                    {"FSRQ": "2026-02-10", "DWJZ": "1.0000", "LJJZ": "1.2000"},
                    {"FSRQ": "2026-02-11", "DWJZ": "1.1000", "LJJZ": None},
                ],
                "015202": [
                    {"FSRQ": "2026-02-10", "DWJZ": "2.0000", "LJJZ": "2.0000"},
                    {"FSRQ": "2026-02-11", "DWJZ": "2.1000", "LJJZ": "2.1000"},
                ],
            },
            {"source": "g002_pg", "query_ms": 10.0, "fund_count": 2, "row_count": 4, "missing_cumulative_count": 1},
        )
        resp_null = self.portfolio_v2()
        self.assertEqual(resp_null.status_code, 200)
        p_null = resp_null.json()["portfolio"]
        self.assertFalse(p_null["cumulative_complete"])
        self.assertEqual(p_null["data"][1]["total_value"], 320.0)
        self.assertIsNone(p_null["data"][1]["performance_value"])
        self.assertIsNone(p_null["data"][1]["normalized_value"])

    def test_v2_portfolio_warnings_404_400_and_503(self):
        self.batch_fetch.return_value = (
            {"000001": [{"FSRQ": "2026-02-10", "DWJZ": "1.0000", "LJJZ": "1.2000"}], "999999": []},
            {"source": "g002_pg", "query_ms": 5.0, "fund_count": 2, "row_count": 1, "missing_cumulative_count": 0},
        )
        resp_partial = self.portfolio_v2([
            {"code": "000001", "shares": 100},
            {"code": "999999", "shares": 100},
        ])
        self.assertEqual(resp_partial.status_code, 200)
        self.assertEqual(resp_partial.json()["warnings"], [{"code": "999999", "error": "No data found"}])

        self.batch_fetch.return_value = ({"000001": []}, {"source": "g002_pg", "query_ms": 4.0, "fund_count": 1, "row_count": 0, "missing_cumulative_count": 0})
        self.assertEqual(self.portfolio_v2([{"code": "000001", "shares": 100}]).status_code, 404)

        self.batch_fetch.side_effect = G002NavDatabaseError("G-002 数据库查询失败: OperationalError")
        self.assertEqual(self.portfolio_v2([{"code": "000001", "shares": 100}]).status_code, 503)

        self.batch_fetch.reset_mock()
        self.assertEqual(self.portfolio_v2([]).status_code, 400)
        self.assertEqual(self.portfolio_v2(start_date="bad").status_code, 400)
        self.batch_fetch.assert_not_awaited()

    def test_v2_portfolio_include_funds_false_and_gzip(self):
        resp_full = self.portfolio_v2()
        self.assertEqual(resp_full.status_code, 200)
        resp_compact = self.portfolio_v2(include_funds=False)
        self.assertEqual(resp_compact.status_code, 200)
        compact_payload = resp_compact.json()
        self.assertEqual(compact_payload["funds"], [])
        self.assertEqual(compact_payload["portfolio"], resp_full.json()["portfolio"])

        # Large payload (>1024 bytes) should be gzipped when Accept-Encoding: gzip is sent
        long_records = [
            {"FSRQ": f"2026-01-{day:02d}", "DWJZ": 1.0 + day * 0.01, "LJJZ": 1.1 + day * 0.01}
            for day in range(1, 31)
        ]
        self.batch_fetch.return_value = (
            {"000001": long_records, "015202": long_records},
            {"source": "g002_pg", "query_ms": 5.0, "fund_count": 2, "row_count": 60, "missing_cumulative_count": 0},
        )
        resp_gz = self.client.post(
            "/api/v2/portfolio",
            json={
                "items": [{"code": "000001", "shares": 100}, {"code": "015202", "shares": 100}],
                "start_date": "2026-01-01",
                "end_date": "2026-01-30",
            },
            headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(resp_gz.status_code, 200)
        self.assertEqual(resp_gz.headers.get("content-encoding"), "gzip")
        self.assertEqual(len(resp_gz.json()["portfolio"]["data"]), 30)

    def test_v2_portfolio_late_starting_fund_does_not_truncate_or_spike(self):
        self.batch_fetch.return_value = (
            {
                "000001": [
                    {"FSRQ": "2026-02-09", "DWJZ": 1.0, "LJJZ": 1.0},
                    {"FSRQ": "2026-02-10", "DWJZ": 1.1, "LJJZ": 1.1},
                    {"FSRQ": "2026-02-11", "DWJZ": 1.1, "LJJZ": 1.1},
                    {"FSRQ": "2026-02-12", "DWJZ": 1.21, "LJJZ": 1.21},
                ],
                "015202": [
                    {"FSRQ": "2026-02-11", "DWJZ": 2.0, "LJJZ": 2.0},
                    {"FSRQ": "2026-02-12", "DWJZ": 2.0, "LJJZ": 2.0},
                ],
            },
            {"source": "g002_pg", "query_ms": 5.0, "fund_count": 2, "row_count": 6, "missing_cumulative_count": 0},
        )
        resp = self.portfolio_v2(
            items=[{"code": "000001", "shares": 100}, {"code": "015202", "shares": 1000}],
            start_date="2026-02-09",
            end_date="2026-02-12",
        )
        self.assertEqual(resp.status_code, 200)
        portfolio = resp.json()["portfolio"]
        self.assertEqual(portfolio["actual_start_date"], "2026-02-09")
        self.assertEqual(portfolio["actual_end_date"], "2026-02-12")
        series = portfolio["data"]
        self.assertEqual([d["date"] for d in series], ["2026-02-09", "2026-02-10", "2026-02-11", "2026-02-12"])
        self.assertAlmostEqual(series[1]["normalized_total_value"], 1.1, places=9)
        self.assertAlmostEqual(series[1]["normalized_value"], 1.1, places=9)
        # 2026-02-11: 015202 enters while 000001 is flat at 1.1 -> no artificial spike
        self.assertAlmostEqual(series[2]["normalized_total_value"], 1.1, places=9)
        self.assertAlmostEqual(series[2]["normalized_value"], 1.1, places=9)
        # 2026-02-12: 000001 +10% (110->121), 015202 flat (2000->2000) -> 1.1 * (2121 / 2110)
        expected_tail = 1.1 * (2121.0 / 2110.0)
        self.assertAlmostEqual(series[3]["normalized_total_value"], expected_tail, places=9)
        self.assertAlmostEqual(series[3]["normalized_value"], expected_tail, places=9)


if __name__ == "__main__":
    unittest.main()
