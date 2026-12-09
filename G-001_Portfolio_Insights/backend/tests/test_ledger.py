"""Unit and API tests for G-001 SQLite fund ledger, analytics, and endpoints."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import app  # noqa: E402
from services.ledger_analytics import (  # noqa: E402
    get_fund_chart_data,
    get_ledger_summary,
    get_ledger_transactions,
    get_portfolio_chart_data,
)
from services.ledger_db import (  # noqa: E402
    get_connection,
    init_db,
    normalize_transaction_record,
    upsert_funds,
    upsert_nav_cache,
    upsert_transactions,
)
from services.ledger_sync import sync_ledger  # noqa: E402


class TestLedgerEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_ledger.db"
        init_db(self.db_path)
        self._old_env = os.environ.get("G001_LEDGER_DB_PATH")
        os.environ["G001_LEDGER_DB_PATH"] = str(self.db_path)

        with get_connection(self.db_path) as conn:
            upsert_funds(
                conn,
                [
                    {
                        "fund_id": "015202",
                        "fund_name": "汇添富全球移动互联混合(QDII)人民币C",
                        "latest_nav": 1.5000,
                        "latest_acc_nav": 1.5000,
                        "latest_nav_date": "2026-12-08",
                    },
                    {
                        "fund_id": "000001",
                        "fund_name": "华夏成长混合",
                        "latest_nav": 1.2000,
                        "latest_acc_nav": 1.2000,
                        "latest_nav_date": "2026-12-08",
                    },
                ],
            )
            upsert_nav_cache(
                conn,
                [
                    {"fund_id": "015202", "nav_date": "2026-10-01", "unit_nav": 1.0000, "acc_nav": 1.0000},
                    {"fund_id": "015202", "nav_date": "2026-11-01", "unit_nav": 1.2500, "acc_nav": 1.2500},
                    {"fund_id": "015202", "nav_date": "2026-12-01", "unit_nav": 1.4000, "acc_nav": 1.4000},
                    {"fund_id": "015202", "nav_date": "2026-12-08", "unit_nav": 1.5000, "acc_nav": 1.5000},
                    {"fund_id": "000001", "nav_date": "2026-12-01", "unit_nav": 1.1000, "acc_nav": 1.1000},
                    {"fund_id": "000001", "nav_date": "2026-12-08", "unit_nav": 1.2000, "acc_nav": 1.2000},
                ],
            )
            raw_rows = [
                # DCA: 100 shares @ 1.0000, fee 0 -> amount 100.00
                {
                    "交易状态": "成功",
                    "币种": "人民币",
                    "净值": "1.0000",
                    "确认份额": "100.00",
                    "确认费用": "0.00",
                    "确认日期": "2026-10-02",
                    "交易产品": "汇添富全球移动互联混合(QDII)人民币C",
                    "委托类型": "定时定额投资",
                    "交易日期": "2026-10-01",
                    "合同号": "1000000000000000000001",
                    "list_amount": "100.00元",
                },
                # Purchase: 100 shares @ 1.2500, fee 1.00 -> amount 126.00
                {
                    "交易状态": "成功",
                    "币种": "人民币",
                    "净值": "1.2500",
                    "确认份额": "100.00",
                    "确认费用": "1.00",
                    "确认日期": "2026-11-02",
                    "交易产品": "汇添富全球移动互联混合(QDII)人民币C",
                    "委托类型": "申购",
                    "交易日期": "2026-11-01",
                    "合同号": "1000000000000000000002",
                    "list_amount": "126.00元",
                },
                # Dividend reinvestment: +10 shares @ 1.4000, empty contract_no
                {
                    "交易状态": "成功",
                    "币种": "人民币",
                    "净值": "1.4000",
                    "确认份额": "10.00",
                    "确认费用": "0.00",
                    "确认日期": "2026-12-01",
                    "交易产品": "汇添富全球移动互联混合(QDII)人民币C",
                    "委托类型": "红利",
                    "交易日期": "--",
                    "合同号": "",
                    "list_amount": "10.00份",
                },
                # Redeem: -50 shares @ 1.5000, fee 0.50 -> amount 74.50
                {
                    "交易状态": "成功",
                    "币种": "人民币",
                    "净值": "1.5000",
                    "确认份额": "50.00",
                    "确认费用": "0.50",
                    "确认日期": "2026-12-08",
                    "交易产品": "汇添富全球移动互联混合(QDII)人民币C",
                    "委托类型": "赎回",
                    "交易日期": "2026-12-08",
                    "合同号": "1000000000000000000003",
                    "list_amount": "74.50元",
                },
                # Failed DCA: should not affect shares or PnL
                {
                    "交易状态": "失败",
                    "币种": "人民币",
                    "净值": "1.5000",
                    "确认份额": "0.00",
                    "确认费用": "0.00",
                    "确认日期": "2026-12-08",
                    "交易产品": "汇添富全球移动互联混合(QDII)人民币C",
                    "委托类型": "定时定额投资",
                    "交易日期": "2026-12-08",
                    "合同号": "1000000000000000000004",
                    "list_amount": "0.00元",
                },
                # Pre-period position redeem on 000001
                {
                    "交易状态": "成功",
                    "币种": "人民币",
                    "净值": "1.2000",
                    "确认份额": "20.00",
                    "确认费用": "0.00",
                    "确认日期": "2026-12-08",
                    "交易产品": "华夏成长混合",
                    "委托类型": "赎回",
                    "交易日期": "2026-12-08",
                    "合同号": "1000000000000000000005",
                    "list_amount": "24.00元",
                },
            ]
            txs = [
                normalize_transaction_record(r, fund_id="000001" if "华夏" in r["交易产品"] else "015202")
                for r in raw_rows
            ]
            upsert_transactions(conn, txs)
            # Re-upsert same rows to verify idempotency (especially empty-contract dividend)
            upsert_transactions(conn, txs)
            conn.commit()

    def tearDown(self) -> None:
        if self._old_env is None:
            os.environ.pop("G001_LEDGER_DB_PATH", None)
        else:
            os.environ["G001_LEDGER_DB_PATH"] = self._old_env
        self._tmp.cleanup()

    def test_summary_pnl_and_categories(self) -> None:
        summary = get_ledger_summary(start_date="2026-10-01", end_date="2026-12-08", db_path=self.db_path)
        self.assertEqual(summary["date_bounds"]["total_records"], 6)
        by_id = {h["fund_id"]: h for h in summary["holdings"]}

        h = by_id["015202"]
        # 100 (dca) + 100 (purchase) + 10 (div) - 50 (redeem) = 160 shares @ 1.5 = 240.00
        self.assertAlmostEqual(h["holding_shares"], 160.0)
        self.assertAlmostEqual(h["market_value"], 240.0)
        self.assertAlmostEqual(h["dca_amount"], 100.0)
        self.assertAlmostEqual(h["purchase_amount"], 126.0)
        self.assertAlmostEqual(h["redeem_amount"], 74.5)
        self.assertAlmostEqual(h["dividend_shares"], 10.0)
        # PnL = 240.0 + 74.5 - 226.0 = 88.5
        self.assertAlmostEqual(h["total_pnl"], 88.5)
        self.assertFalse(h["has_pre_period_position"])

        h2 = by_id["000001"]
        self.assertTrue(h2["has_pre_period_position"])
        self.assertAlmostEqual(h2["inferred_opening_shares"], 20.0)
        self.assertAlmostEqual(h2["start_market_value"], 22.0)
        self.assertAlmostEqual(h2["total_pnl"], 2.0)
        self.assertAlmostEqual(h2["holding_shares"], 0.0)

    def test_transactions_filter_and_chart(self) -> None:
        res = get_ledger_transactions(fund_id="015202", categories_param="purchase,redeem", status="成功", db_path=self.db_path)
        self.assertEqual(res["total"], 2)

        chart = get_fund_chart_data("015202", start_date="2026-10-01", end_date="2026-12-08", db_path=self.db_path)
        self.assertIsNotNone(chart)
        self.assertEqual(len(chart["events"]["dca"]), 1)
        self.assertEqual(len(chart["events"]["purchase"]), 1)
        self.assertEqual(len(chart["events"]["redeem"]), 1)
        self.assertEqual(len(chart["events"]["dividend"]), 1)

    def test_fastapi_endpoints_and_jsonl_sync_idempotent(self) -> None:
        client = TestClient(app)
        r1 = client.get("/api/ledger/summary")
        self.assertEqual(r1.status_code, 200)
        self.assertGreaterEqual(len(r1.json()["holdings"]), 2)

        r2 = client.get("/api/ledger/transactions?page_size=10")
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["total"], 6)

        r3 = client.get("/api/ledger/fund/015202/chart")
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(r3.json()["fund_id"], "015202")

        # Test offline JSONL sync into the same DB using cached alias
        jpath = Path(self._tmp.name) / "extra.jsonl"
        jpath.write_text(
            json.dumps(
                {
                    "交易状态": "成功",
                    "币种": "人民币",
                    "净值": "1.5000",
                    "确认份额": "10.00",
                    "确认费用": "0.00",
                    "确认日期": "2026-12-08",
                    "交易产品": "汇添富全球移动互联混合(QDII)人民币C",
                    "委托类型": "红利",
                    "交易日期": "--",
                    "合同号": "",
                    "list_amount": "10.00份",
                },
                ensure_ascii=False,
            ) + "\n",
            encoding="utf-8",
        )
        sync_res = sync_ledger(input_paths=[jpath], db_path=self.db_path, skip_pg=True)
        self.assertEqual(sync_res["raw_rows_read"], 1)

    def test_pre_period_post_redeem_dca_and_chart_series(self) -> None:
        with get_connection(self.db_path) as conn:
            upsert_funds(
                conn,
                [
                    {
                        "fund_id": "020988",
                        "fund_name": "南方恒生科技ETF发起联接(QDII)A",
                        "latest_nav": 0.85,
                        "latest_acc_nav": 0.85,
                        "latest_nav_date": "2026-12-08",
                    }
                ],
            )
            upsert_nav_cache(
                conn,
                [
                    {"fund_id": "020988", "nav_date": "2026-10-01", "unit_nav": 1.20, "acc_nav": 1.20},
                    {"fund_id": "020988", "nav_date": "2026-11-01", "unit_nav": 0.90, "acc_nav": 0.90},
                    {"fund_id": "020988", "nav_date": "2026-12-08", "unit_nav": 0.85, "acc_nav": 0.85},
                ],
            )
            rows = [
                # Redeem 100 shares @ 0.90 -> 90.00 (no prior buys in window -> 100 pre-period shares)
                {
                    "交易状态": "成功",
                    "币种": "人民币",
                    "净值": "0.9000",
                    "确认份额": "100.00",
                    "确认费用": "0.00",
                    "确认日期": "2026-11-02",
                    "交易产品": "南方恒生科技ETF发起联接(QDII)A",
                    "委托类型": "赎回",
                    "交易日期": "2026-11-01",
                    "合同号": "PRE_REDEEM_01",
                    "list_amount": "90.00元",
                },
                # Post-redemption DCA: +20 shares @ 0.85 -> 17.00
                {
                    "交易状态": "成功",
                    "币种": "人民币",
                    "净值": "0.8500",
                    "确认份额": "20.00",
                    "确认费用": "0.00",
                    "确认日期": "2026-12-08",
                    "交易产品": "南方恒生科技ETF发起联接(QDII)A",
                    "委托类型": "定时定额投资",
                    "交易日期": "2026-12-08",
                    "合同号": "POST_DCA_01",
                    "list_amount": "17.00元",
                },
            ]
            upsert_transactions(
                conn,
                [normalize_transaction_record(r, fund_id="020988") for r in rows],
            )
            conn.commit()

        summary = get_ledger_summary(
            start_date="2026-10-01",
            end_date="2026-12-08",
            fund_ids_param="020988",
            db_path=self.db_path,
        )
        h = summary["holdings"][0]
        self.assertTrue(h["has_pre_period_position"])
        self.assertAlmostEqual(h["inferred_opening_shares"], 100.0)
        self.assertAlmostEqual(h["holding_shares"], 20.0)
        self.assertAlmostEqual(h["start_market_value"], 120.0)
        self.assertAlmostEqual(h["market_value"], 17.0)
        # PnL = 17.0 + 90.0 - 120.0 - 17.0 = -30.0
        self.assertAlmostEqual(h["total_pnl"], -30.0)

        # Sub-range starting after redeem: prior_shares = 100 - 100 = 0
        sub_summary = get_ledger_summary(
            start_date="2026-11-15",
            end_date="2026-12-08",
            fund_ids_param="020988",
            db_path=self.db_path,
        )
        sub_h = sub_summary["holdings"][0]
        self.assertAlmostEqual(sub_h["prior_shares"], 0.0)
        self.assertAlmostEqual(sub_h["holding_shares"], 20.0)
        self.assertAlmostEqual(sub_h["total_pnl"], 0.0)

        chart = get_fund_chart_data("020988", start_date="2026-10-01", end_date="2026-12-08", db_path=self.db_path)
        self.assertIsNotNone(chart)
        self.assertTrue(chart["has_pre_period_position"])
        self.assertAlmostEqual(chart["cum_shares_series"][0], 100.0)
        self.assertAlmostEqual(chart["cum_shares_series"][-1], 20.0)

    def test_transfer_in_out_and_malformed_date_bounds(self) -> None:
        with get_connection(self.db_path) as conn:
            upsert_funds(
                conn,
                [
                    {
                        "fund_id": "003026",
                        "fund_name": "安信新价值混合A",
                        "latest_nav": 2.05,
                        "latest_acc_nav": 2.05,
                        "latest_nav_date": "2026-12-08",
                    }
                ],
            )
            upsert_nav_cache(
                conn,
                [
                    {"fund_id": "003026", "nav_date": "2026-10-01", "unit_nav": 2.00, "acc_nav": 2.00},
                    {"fund_id": "003026", "nav_date": "2026-12-08", "unit_nav": 2.05, "acc_nav": 2.05},
                ],
            )
            rows = [
                # 基金转换转入: 1000 shares @ 2.00 + fee 10 -> amount 2010
                {
                    "交易状态": "成功",
                    "币种": "人民币",
                    "净值": "2.0000",
                    "确认份额": "1000.00",
                    "确认费用": "10.00",
                    "确认日期": "2026-10-02",
                    "交易产品": "安信新价值混合A",
                    "委托类型": "基金转换转入",
                    "交易日期": "2026-10-01",
                    "合同号": "TRF_IN_01",
                    "list_amount": "1000.00份",
                },
                # 基金转换转出: 400 shares @ 2.05 - fee 2 -> amount 818
                {
                    "交易状态": "成功",
                    "币种": "人民币",
                    "净值": "2.0500",
                    "确认份额": "400.00",
                    "确认费用": "2.00",
                    "确认日期": "2026-12-08",
                    "交易产品": "安信新价值混合A",
                    "委托类型": "基金转换转出",
                    "交易日期": "2026-12-08",
                    "合同号": "TRF_OUT_01",
                    "list_amount": "400.00份",
                },
            ]
            upsert_transactions(
                conn,
                [normalize_transaction_record(r, fund_id="003026") for r in rows],
            )
            # Inject a legacy '--' effective_date row to verify defensive date_bounds filtering
            conn.execute(
                """
                INSERT INTO fund_transactions (
                    record_uid, contract_no, fund_id, raw_fund_name,
                    trade_date, confirm_date, effective_date,
                    raw_trade_type, trade_category, status, currency,
                    nav, shares, shares_delta, fee, amount, cash_flow,
                    list_amount_raw, source_file, imported_at
                ) VALUES (
                    'LEGACY_BAD_DATE', '', '003026', '安信新价值混合A',
                    '--', '--', '--',
                    '修改分红方式', 'other', '成功', '人民币',
                    2.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                    '', 'test', '2026-12-09T00:00:00+00:00'
                )
                """
            )
            conn.commit()

        summary = get_ledger_summary(fund_ids_param="003026", db_path=self.db_path)
        self.assertEqual(summary["date_bounds"]["min_date"], "2026-10-01")
        h = summary["holdings"][0]
        self.assertAlmostEqual(h["transfer_in_amount"], 2010.0)
        self.assertAlmostEqual(h["transfer_out_amount"], 818.0)
        self.assertAlmostEqual(h["total_invested"], 2010.0)
        self.assertAlmostEqual(h["holding_shares"], 600.0)
        self.assertAlmostEqual(h["market_value"], 1230.0)
        # PnL = 1230.0 + 818.0 - 2010.0 = 38.0
        self.assertAlmostEqual(h["total_pnl"], 38.0)

    def test_portfolio_chart_data_and_endpoint(self) -> None:
        summary = get_ledger_summary(start_date="2026-10-01", end_date="2026-12-08", db_path=self.db_path)
        chart = get_portfolio_chart_data(start_date="2026-10-01", end_date="2026-12-08", db_path=self.db_path)
        self.assertTrue(len(chart["dates"]) > 0)
        self.assertEqual(len(chart["market_value_series"]), len(chart["dates"]))
        self.assertEqual(len(chart["cum_pnl_series"]), len(chart["dates"]))
        self.assertEqual(len(chart["return_rate_series"]), len(chart["dates"]))
        self.assertAlmostEqual(chart["market_value_series"][-1], summary["overview"]["market_value"], places=2)
        self.assertAlmostEqual(chart["cum_pnl_series"][-1], summary["overview"]["total_pnl"], places=2)

        client = TestClient(app)
        resp = client.get("/api/ledger/portfolio/chart?start_date=2026-10-01&end_date=2026-12-08")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["fund_count"], summary["overview"]["fund_count"])
        self.assertAlmostEqual(data["cum_pnl_series"][-1], summary["overview"]["total_pnl"], places=2)


if __name__ == "__main__":
    unittest.main()
