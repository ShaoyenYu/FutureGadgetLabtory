import argparse
import asyncio
import datetime
import json
import logging
import os
from typing import Any, Dict, List, Optional, Tuple

import psycopg2
import yaml
from psycopg2.extras import execute_values

from util.assets import fetch_stock_meta, new_quote_client, resolve_stock_secid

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


def fetch_target_stock_assets(
    conn,
    start_date: datetime.date,
    end_date: datetime.date,
    all_assets: bool = False,
    missing_only: bool = False,
    asset_ids: Optional[List[str]] = None,
) -> List[Tuple[str, Optional[str], Optional[str], Dict[str, Any]]]:
    with conn.cursor() as cur:
        if asset_ids:
            cur.execute(
                """
                SELECT asset_id, asset_code, market, external_ids
                FROM public.asset_info
                WHERE asset_type = 'STOCK' AND asset_id = ANY(%s)
                ORDER BY asset_id
                """,
                (asset_ids,),
            )
        elif all_assets:
            cur.execute(
                """
                SELECT asset_id, asset_code, market, external_ids
                FROM public.asset_info
                WHERE asset_type = 'STOCK'
                ORDER BY asset_id
                """
            )
        elif missing_only:
            cur.execute(
                """
                SELECT asset_id, asset_code, market, external_ids
                FROM public.asset_info
                WHERE asset_type = 'STOCK' AND industry IS NULL
                ORDER BY asset_id
                """
            )
        else:
            end_exclusive = end_date + datetime.timedelta(days=1)
            cur.execute(
                """
                SELECT asset_id, asset_code, market, external_ids
                FROM public.asset_info
                WHERE asset_type = 'STOCK'
                  AND (
                    (_update_timestamp >= %s::date AND _update_timestamp < %s::date)
                    OR industry IS NULL
                  )
                ORDER BY asset_id
                """,
                (start_date, end_exclusive),
            )
        return cur.fetchall()


def sync_cn_fund_assets_from_fund_info(conn) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE public.asset_info AS a
            SET
              asset_name = f.fund_name,
              extra = a.extra || CASE
                WHEN f.fund_type IS NOT NULL AND f.fund_type <> ''
                  THEN jsonb_build_object('fund_type', f.fund_type)
                ELSE '{}'::jsonb
              END
            FROM public.fund_info AS f
            WHERE a.asset_type = 'FUND'
              AND a.market = 'CN'
              AND a.asset_code = f.fund_id
            """
        )
        updated = cur.rowcount
    conn.commit()
    return updated


async def enrich_stock_batch(
    targets: List[Tuple[str, Optional[str], Optional[str], Dict[str, Any]]],
    concurrency: int,
) -> Tuple[List[Tuple[str, Optional[str], Optional[str], str, str]], int, int]:
    semaphore = asyncio.Semaphore(concurrency)
    resolved: List[Tuple[str, str]] = []
    skipped = 0
    for asset_id, asset_code, market, external_ids in targets:
        secid = resolve_stock_secid(asset_code, market, external_ids)
        if not secid:
            skipped += 1
            continue
        resolved.append((asset_id, secid))

    async def _one(client, asset_id: str, secid: str):
        async with semaphore:
            try:
                meta = await fetch_stock_meta(client, secid)
                return asset_id, meta, None
            except Exception as exc:
                return asset_id, None, str(exc)

    updates: List[Tuple[str, Optional[str], Optional[str], str, str]] = []
    errors = 0
    if not resolved:
        return updates, skipped, errors

    async with new_quote_client(max_connections=max(concurrency, 10)) as client:
        results = await asyncio.gather(*[_one(client, aid, secid) for aid, secid in resolved])

    for asset_id, meta, err in results:
        if err:
            errors += 1
            logging.warning(f"asset_id={asset_id} 抓取失败: {err}")
            continue
        if not meta:
            continue
        updates.append(
            (
                asset_id,
                meta.get("asset_name"),
                meta.get("industry"),
                json.dumps(meta.get("external_ids") or {}, ensure_ascii=False),
                json.dumps(meta.get("extra") or {}, ensure_ascii=False),
            )
        )
    return updates, skipped, errors


def update_stock_assets(conn, updates: List[Tuple[str, Optional[str], Optional[str], str, str]]) -> int:
    if not updates:
        return 0
    dedup = {row[0]: row for row in updates}
    values = list(dedup.values())
    sql = """
    UPDATE public.asset_info AS a
    SET
      asset_name = COALESCE(v.asset_name, a.asset_name),
      industry = COALESCE(v.industry, a.industry),
      external_ids = a.external_ids || v.external_ids::jsonb,
      extra = a.extra || v.extra::jsonb
    FROM (VALUES %s) AS v(asset_id, asset_name, industry, external_ids, extra)
    WHERE a.asset_id = v.asset_id
    """
    with conn.cursor() as cur:
        execute_values(cur, sql, values, page_size=1000)
    conn.commit()
    return len(values)


def parse_args():
    today = datetime.date.today()
    p = argparse.ArgumentParser(description="补全 public.asset_info 标的元数据（默认近 3 天冗余采集）")
    p.add_argument("--config", default=None, help="YAML 配置文件路径，默认 eastmoney/config.yaml")
    p.add_argument("--start-date", default=str(today - datetime.timedelta(days=3)), help="更新窗口起始日期 YYYY-MM-DD（默认近 3 天）")
    p.add_argument("--end-date", default=str(today), help="更新窗口结束日期 YYYY-MM-DD（默认今天）")
    p.add_argument("--all-assets", action="store_true", help="全量补全 public.asset_info 中的 STOCK 标的")
    p.add_argument("--missing-only", action="store_true", help="仅补全 industry IS NULL 的 STOCK 标的")
    p.add_argument("--asset-ids", default=None, help="逗号分隔的 asset_id 列表，用于定向测试")
    p.add_argument("--concurrency", type=int, default=10, help="并发数，默认 10")
    p.add_argument("--batch-size", type=int, default=200, help="分批抓取与入库大小，默认 200")
    p.add_argument("--dry-run", action="store_true", help="仅抓取和校验，不写入数据库")
    return p.parse_args()


def main():
    args = parse_args()
    start_date = datetime.date.fromisoformat(args.start_date)
    end_date = datetime.date.fromisoformat(args.end_date)
    if start_date > end_date:
        raise SystemExit(f"start-date ({start_date}) 不能晚于 end-date ({end_date})")

    asset_ids = [x.strip() for x in args.asset_ids.split(",") if x.strip()] if args.asset_ids else None
    cfg = load_yaml_config(args.config)
    tz = cfg.get("timezone") or "UTC"
    conn = get_conn(cfg)
    try:
        ensure_schema(conn, tz=tz)
        targets = fetch_target_stock_assets(
            conn,
            start_date=start_date,
            end_date=end_date,
            all_assets=args.all_assets,
            missing_only=args.missing_only,
            asset_ids=asset_ids,
        )
        logging.info(f"待补全 STOCK 标的数: {len(targets)} (window={start_date}~{end_date})")

        total_updated = 0
        total_skipped = 0
        total_errors = 0
        for i in range(0, len(targets), args.batch_size):
            batch = targets[i:i + args.batch_size]
            updates, skipped, errors = asyncio.run(enrich_stock_batch(batch, args.concurrency))
            total_skipped += skipped
            total_errors += errors
            if args.dry_run:
                logging.info(f"[dry-run] batch {i // args.batch_size + 1}: fetched={len(updates)}, skipped={skipped}, errors={errors}")
            else:
                cnt = update_stock_assets(conn, updates)
                total_updated += cnt
                logging.info(f"batch {i // args.batch_size + 1} 更新完成: updated={cnt}, skipped={skipped}, errors={errors}")

        if not args.dry_run:
            fund_updated = sync_cn_fund_assets_from_fund_info(conn)
            logging.info(
                f"全部完成: stock_updated={total_updated}, fund_synced={fund_updated}, skipped={total_skipped}, errors={total_errors}"
            )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
