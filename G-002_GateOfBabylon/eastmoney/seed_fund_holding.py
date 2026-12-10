import argparse
import asyncio
import json
import logging
import os
from typing import Dict, List, Tuple

import psycopg2
import yaml
from psycopg2.extras import execute_values

from util.holdings import (
    AssetInfoRow,
    FundHoldingDetailRow,
    FundHoldingReportRow,
    FundHoldingsBundle,
    fetch_fund_holdings_bundle,
    new_f10_client,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "..", "schema", "fund_holding.sql")


def load_yaml_config(path: str | None) -> dict:
    cfg_path = path or os.path.join(os.path.dirname(__file__), "config.yaml")
    if os.path.exists(cfg_path):
        with open(cfg_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return {}


def get_conn(cfg: dict) -> psycopg2.extensions.connection:
    host = cfg.get("host")
    port = int(cfg.get("port") or 5432)
    user = cfg.get("user")
    password = cfg.get("password")
    dbname = cfg.get("database")
    if not (host and user and password and dbname):
        raise SystemExit("需要在配置文件中提供 host/port/user/password/database")
    return psycopg2.connect(host=host, port=port, user=user, password=password, dbname=dbname)


def ensure_schema(conn, tz: str = "UTC") -> None:
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        ddl = f.read()
    with conn.cursor() as cur:
        cur.execute("SET TIME ZONE %s;", (tz,))
        cur.execute("SET CLIENT_ENCODING TO 'UTF8';")
        cur.execute(ddl)
    conn.commit()


def fetch_all_fund_ids(conn) -> List[str]:
    with conn.cursor() as cur:
        cur.execute("SELECT fund_id FROM public.fund_info ORDER BY fund_id")
        return [r[0] for r in cur.fetchall()]


def upsert_bundles(conn, bundles: List[FundHoldingsBundle]) -> Tuple[int, int, int]:
    assets_dedup: Dict[str, AssetInfoRow] = {}
    reports_dedup: Dict[Tuple[str, object], FundHoldingReportRow] = {}
    details_dedup: Dict[Tuple[str, object, str], FundHoldingDetailRow] = {}

    for b in bundles:
        for a in b.assets:
            assets_dedup[a.asset_id] = a
        for r in b.reports:
            reports_dedup[(r.fund_id, r.report_date)] = r
        for d in b.details:
            details_dedup[(d.fund_id, d.report_date, d.asset_id)] = d

    asset_values = [
        (
            a.asset_id,
            a.asset_type,
            a.asset_code,
            a.asset_name,
            a.market,
            a.currency,
            json.dumps(a.external_ids, ensure_ascii=False),
            json.dumps(a.extra, ensure_ascii=False),
        )
        for a in assets_dedup.values()
    ]
    report_values = [
        (
            r.fund_id,
            r.report_date,
            r.report_type,
            r.publish_date,
            r.disclosure_scope,
            r.net_asset_value_total,
            r.stock_ratio,
            r.bond_ratio,
            r.cash_ratio,
            r.fund_ratio,
            r.other_ratio,
            r.source,
            json.dumps(r.extra, ensure_ascii=False),
        )
        for r in reports_dedup.values()
    ]
    detail_values = [
        (
            d.fund_id,
            d.report_date,
            d.asset_id,
            d.asset_type,
            d.asset_code,
            d.asset_name,
            d.market,
            d.holding_ratio,
            d.holding_quantity,
            d.quantity_unit,
            d.market_value,
            d.currency,
            d.holding_rank,
            d.is_top_holding,
            json.dumps(d.extra, ensure_ascii=False),
        )
        for d in details_dedup.values()
    ]

    with conn.cursor() as cur:
        if asset_values:
            execute_values(
                cur,
                """
                INSERT INTO public.asset_info (
                  asset_id, asset_type, asset_code, asset_name, market, currency, external_ids, extra
                )
                VALUES %s
                ON CONFLICT (asset_id) DO UPDATE SET
                  asset_name = EXCLUDED.asset_name,
                  market = COALESCE(EXCLUDED.market, public.asset_info.market),
                  external_ids = public.asset_info.external_ids || EXCLUDED.external_ids
                """,
                asset_values,
                template="(%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)",
                page_size=1000,
            )

        if report_values:
            execute_values(
                cur,
                """
                INSERT INTO public.fund_holding_report (
                  fund_id, report_date, report_type, publish_date, disclosure_scope,
                  net_asset_value_total, stock_ratio, bond_ratio, cash_ratio, fund_ratio, other_ratio,
                  source, extra
                )
                VALUES %s
                ON CONFLICT (fund_id, report_date) DO UPDATE SET
                  report_type = EXCLUDED.report_type,
                  net_asset_value_total = COALESCE(EXCLUDED.net_asset_value_total, public.fund_holding_report.net_asset_value_total),
                  stock_ratio = COALESCE(EXCLUDED.stock_ratio, public.fund_holding_report.stock_ratio),
                  bond_ratio = COALESCE(EXCLUDED.bond_ratio, public.fund_holding_report.bond_ratio),
                  cash_ratio = COALESCE(EXCLUDED.cash_ratio, public.fund_holding_report.cash_ratio),
                  fund_ratio = COALESCE(EXCLUDED.fund_ratio, public.fund_holding_report.fund_ratio),
                  other_ratio = COALESCE(EXCLUDED.other_ratio, public.fund_holding_report.other_ratio),
                  extra = public.fund_holding_report.extra || EXCLUDED.extra
                """,
                report_values,
                template="(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)",
                page_size=1000,
            )

        if detail_values:
            execute_values(
                cur,
                """
                INSERT INTO public.fund_holding_detail (
                  fund_id, report_date, asset_id, asset_type, asset_code, asset_name, market,
                  holding_ratio, holding_quantity, quantity_unit, market_value, currency,
                  holding_rank, is_top_holding, extra
                )
                VALUES %s
                ON CONFLICT (fund_id, report_date, asset_id) DO UPDATE SET
                  asset_name = EXCLUDED.asset_name,
                  holding_ratio = EXCLUDED.holding_ratio,
                  holding_quantity = EXCLUDED.holding_quantity,
                  quantity_unit = EXCLUDED.quantity_unit,
                  market_value = EXCLUDED.market_value,
                  holding_rank = EXCLUDED.holding_rank,
                  is_top_holding = EXCLUDED.is_top_holding,
                  extra = public.fund_holding_detail.extra || EXCLUDED.extra
                """,
                detail_values,
                template="(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)",
                page_size=1000,
            )
    conn.commit()
    return len(asset_values), len(report_values), len(detail_values)


async def fetch_all_bundles(
    fund_ids: List[str],
    year: str,
    max_reports: int,
    concurrency: int,
) -> List[FundHoldingsBundle]:
    semaphore = asyncio.Semaphore(concurrency)

    async def _one(client, fid: str) -> FundHoldingsBundle:
        async with semaphore:
            return await fetch_fund_holdings_bundle(client, fid, year=year, max_reports=max_reports)

    async with new_f10_client(max_connections=max(concurrency, 10)) as client:
        return await asyncio.gather(*[_one(client, fid) for fid in fund_ids])


def parse_args():
    p = argparse.ArgumentParser(description="抓取基金披露持仓并写入 PostgreSQL")
    p.add_argument("--config", default=None, help="YAML 配置文件路径，默认 eastmoney/config.yaml")
    p.add_argument("--fund-ids", default=None, help="逗号分隔的基金代码列表，如 110011,005827")
    p.add_argument("--all-funds", action="store_true", help="从 public.fund_info 读取全部基金")
    p.add_argument("--year", default="", help="指定披露年份（默认空，拉取最近年份）")
    p.add_argument("--max-reports", type=int, default=4, help="每只基金最多保留最近 N 期报告，默认 4")
    p.add_argument("--concurrency", type=int, default=10, help="并发数，默认 10")
    p.add_argument("--batch-size", type=int, default=100, help="分批抓取与入库大小，默认 100")
    p.add_argument("--dry-run", action="store_true", help="仅抓取和校验，不写入数据库")
    return p.parse_args()


def main():
    args = parse_args()
    if not args.fund_ids and not args.all_funds:
        raise SystemExit("请指定 --fund-ids 或 --all-funds")

    cfg = load_yaml_config(args.config)
    tz = cfg.get("timezone") or "UTC"
    conn = get_conn(cfg)
    try:
        ensure_schema(conn, tz=tz)
        if args.fund_ids:
            fund_ids = [x.strip() for x in args.fund_ids.split(",") if x.strip()]
        else:
            fund_ids = fetch_all_fund_ids(conn)

        logging.info(f"开始抓取基金持仓: funds={len(fund_ids)}, year={args.year or 'latest'}, max_reports={args.max_reports}")
        total_assets = 0
        total_reports = 0
        total_details = 0

        for i in range(0, len(fund_ids), args.batch_size):
            batch = fund_ids[i:i + args.batch_size]
            bundles = asyncio.run(fetch_all_bundles(batch, args.year, args.max_reports, args.concurrency))
            for b in bundles:
                if b.errors:
                    logging.warning(f"fund={b.fund_id} 部分接口异常: {b.errors}")
            if args.dry_run:
                logging.info(
                    f"[dry-run] batch {i // args.batch_size + 1}: "
                    f"reports={sum(len(b.reports) for b in bundles)}, details={sum(len(b.details) for b in bundles)}"
                )
            else:
                a_cnt, r_cnt, d_cnt = upsert_bundles(conn, bundles)
                total_assets += a_cnt
                total_reports += r_cnt
                total_details += d_cnt
                logging.info(
                    f"batch {i // args.batch_size + 1} 写入完成: "
                    f"assets={a_cnt}, reports={r_cnt}, details={d_cnt}"
                )

        if not args.dry_run:
            logging.info(f"全部完成: cumulative assets={total_assets}, reports={total_reports}, details={total_details}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
