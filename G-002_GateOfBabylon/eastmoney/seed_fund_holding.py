import argparse
import asyncio
import datetime
import json
import logging
import os
from typing import Dict, List, Optional, Tuple

import psycopg2
import yaml
from psycopg2.extras import execute_values

from util.holdings import (
    AssetInfoRow,
    FundHoldingDetailRow,
    FundHoldingReportRow,
    FundHoldingsBundle,
    fetch_fund_holdings_bundle,
    fetch_recent_disclosed_funds,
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
                  publish_date = COALESCE(EXCLUDED.publish_date, public.fund_holding_report.publish_date),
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


async def discover_recent_funds(
    start_date: datetime.date,
    end_date: datetime.date,
    max_pages: int,
) -> Dict[str, Dict[datetime.date, datetime.date]]:
    async with new_f10_client(max_connections=5) as client:
        return await fetch_recent_disclosed_funds(client, start_date, end_date, max_pages=max_pages)


async def fetch_all_bundles(
    fund_ids: List[str],
    year: str,
    max_reports: int,
    concurrency: int,
    publish_dates_by_fund: Optional[Dict[str, Dict[datetime.date, datetime.date]]] = None,
) -> List[FundHoldingsBundle]:
    semaphore = asyncio.Semaphore(concurrency)

    async def _one(client, fid: str) -> FundHoldingsBundle:
        async with semaphore:
            pub_map = (publish_dates_by_fund or {}).get(fid)
            try:
                return await fetch_fund_holdings_bundle(
                    client,
                    fid,
                    year=year,
                    max_reports=max_reports,
                    publish_dates=pub_map,
                )
            except Exception as exc:
                logging.error(f"fund={fid} 抓取/解析失败: {exc}")
                return FundHoldingsBundle(fund_id=fid, errors=[f"fatal: {exc}"])

    async with new_f10_client(max_connections=max(concurrency, 10)) as client:
        return await asyncio.gather(*[_one(client, fid) for fid in fund_ids])


def parse_args():
    today = datetime.date.today()
    p = argparse.ArgumentParser(description="抓取基金披露持仓并写入 PostgreSQL（默认近 3 天冗余采集）")
    p.add_argument("--config", default=None, help="YAML 配置文件路径，默认 eastmoney/config.yaml")
    p.add_argument("--fund-ids", default=None, help="逗号分隔的基金代码列表，如 110011,005827")
    p.add_argument("--all-funds", action="store_true", help="从 public.fund_info 读取全部基金")
    p.add_argument("--start-date", default=str(today - datetime.timedelta(days=3)), help="公告披露起始日期 YYYY-MM-DD（默认近 3 天）")
    p.add_argument("--end-date", default=str(today), help="公告披露结束日期 YYYY-MM-DD（默认今天）")
    p.add_argument("--max-notice-pages", type=int, default=200, help="近 N 天模式最多扫描 JJGG 公告页数，默认 200")
    p.add_argument("--year", default="", help="指定披露年份（默认空，拉取最近年份）")
    p.add_argument("--max-reports", type=int, default=4, help="每只基金最多保留最近 N 期报告，默认 4")
    p.add_argument("--concurrency", type=int, default=10, help="并发数，默认 10")
    p.add_argument("--batch-size", type=int, default=100, help="分批抓取与入库大小，默认 100")
    p.add_argument("--dry-run", action="store_true", help="仅抓取和校验，不写入数据库")
    return p.parse_args()


def main():
    args = parse_args()
    cfg = load_yaml_config(args.config)
    tz = cfg.get("timezone") or "UTC"
    conn = get_conn(cfg)
    try:
        ensure_schema(conn, tz=tz)
        publish_dates_by_fund: Optional[Dict[str, Dict[datetime.date, datetime.date]]] = None
        if args.fund_ids:
            fund_ids = [x.strip() for x in args.fund_ids.split(",") if x.strip()]
        elif args.all_funds:
            fund_ids = fetch_all_fund_ids(conn)
        else:
            start_date = datetime.date.fromisoformat(args.start_date)
            end_date = datetime.date.fromisoformat(args.end_date)
            if start_date > end_date:
                raise SystemExit(f"start-date ({start_date}) 不能晚于 end-date ({end_date})")
            discovered = asyncio.run(discover_recent_funds(start_date, end_date, args.max_notice_pages))
            known_fund_ids = set(fetch_all_fund_ids(conn))
            fund_ids = sorted(fid for fid in discovered if fid in known_fund_ids)
            skipped = len(discovered) - len(fund_ids)
            if skipped > 0:
                logging.info(f"跳过未在 public.fund_info 中的基金数: {skipped}")
            if not fund_ids:
                logging.info(f"no periodic report disclosures in {start_date} ~ {end_date}")
                return
            publish_dates_by_fund = discovered

        logging.info(f"开始抓取基金持仓: funds={len(fund_ids)}, year={args.year or 'latest'}, max_reports={args.max_reports}")
        total_assets = 0
        total_reports = 0
        total_details = 0
        total_partial_errors = 0
        total_fatal_errors = 0
        total_batches = (len(fund_ids) + args.batch_size - 1) // args.batch_size

        for batch_idx, i in enumerate(range(0, len(fund_ids), args.batch_size), start=1):
            batch = fund_ids[i:i + args.batch_size]
            bundles = asyncio.run(
                fetch_all_bundles(
                    batch,
                    args.year,
                    args.max_reports,
                    args.concurrency,
                    publish_dates_by_fund=publish_dates_by_fund,
                )
            )
            batch_partial_errors = 0
            batch_fatal_errors = 0
            for b in bundles:
                if b.errors:
                    has_fatal = any(e.startswith("fatal:") for e in b.errors)
                    if has_fatal:
                        batch_fatal_errors += 1
                    else:
                        batch_partial_errors += 1
                    if len(fund_ids) <= 50 or has_fatal:
                        logging.warning(f"fund={b.fund_id} 接口异常: {b.errors}")
            total_partial_errors += batch_partial_errors
            total_fatal_errors += batch_fatal_errors
            done_funds = min(i + len(batch), len(fund_ids))

            if args.dry_run:
                logging.info(
                    f"[dry-run] batch {batch_idx}/{total_batches} (funds {done_funds}/{len(fund_ids)}): "
                    f"reports={sum(len(b.reports) for b in bundles)}, details={sum(len(b.details) for b in bundles)}, "
                    f"partial_errors={batch_partial_errors}, fatal_errors={batch_fatal_errors}"
                )
            else:
                a_cnt, r_cnt, d_cnt = upsert_bundles(conn, bundles)
                total_assets += a_cnt
                total_reports += r_cnt
                total_details += d_cnt
                logging.info(
                    f"batch {batch_idx}/{total_batches} (funds {done_funds}/{len(fund_ids)}) 写入完成: "
                    f"assets={a_cnt}, reports={r_cnt}, details={d_cnt}, "
                    f"partial_errors={batch_partial_errors}, fatal_errors={batch_fatal_errors}"
                )

        if not args.dry_run:
            logging.info(
                f"全部完成: cumulative assets={total_assets}, reports={total_reports}, details={total_details}, "
                f"partial_errors={total_partial_errors}, fatal_errors={total_fatal_errors}"
            )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
