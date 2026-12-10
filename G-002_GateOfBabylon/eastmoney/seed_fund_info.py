import argparse
import asyncio
import os
from typing import List, Tuple

import psycopg2
import yaml
from psycopg2.extras import execute_values

from util.eastmoney import fetch_all_funds

SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "..", "schema", "fund_info.sql")

def ensure_schema(conn, tz: str = "UTC") -> None:
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        ddl = f.read()
    with conn.cursor() as cur:
        cur.execute("SET TIME ZONE %s;", (tz,))
        cur.execute("SET CLIENT_ENCODING TO 'UTF8';")
        cur.execute(ddl)
    conn.commit()

def upsert_funds(conn, funds: List[Tuple[str, str, str]]) -> int:
    sql = """
    INSERT INTO public.fund_info (fund_id, fund_name, fund_type)
    VALUES %s
    ON CONFLICT (fund_id) DO UPDATE SET
      fund_name = EXCLUDED.fund_name,
      fund_type = EXCLUDED.fund_type
    """
    with conn.cursor() as cur:
        execute_values(cur, sql, funds, page_size=2000)
    conn.commit()
    return len(funds)

def load_yaml_config(path: str | None) -> dict:
    cfg_path = path or os.path.join(os.path.dirname(__file__), "config.yaml")
    if os.path.exists(cfg_path):
        with open(cfg_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return {}

def get_conn(args) -> psycopg2.extensions.connection:
    ycfg = load_yaml_config(args.config)
    host = ycfg.get("host") or "pgm-bp1z198qck54m3k0yo.pg.rds.aliyuncs.com"
    port = int(ycfg.get("port") or "5432")
    user = ycfg.get("user")
    password = ycfg.get("password")
    dbname = ycfg.get("database")
    if not (user and password and dbname):
        raise SystemExit("需要在配置文件中提供 host/port/user/password/database")
    return psycopg2.connect(host=host, port=port, user=user, password=password, dbname=dbname)

def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--config", default=None, help="YAML 配置文件路径，默认 eastmoney/config.yaml")
    return p.parse_args()

async def async_main():
    funds = sorted(await fetch_all_funds(), key=lambda x: x[0])
    args = parse_args()
    ycfg = load_yaml_config(args.config)
    tz = ycfg.get("timezone") or "UTC"
    conn = get_conn(args)
    try:
        ensure_schema(conn, tz=tz)
        n = upsert_funds(conn, funds)
        print(f"upsert {n} rows into public.fund_info")
    finally:
        conn.close()

if __name__ == "__main__":
    asyncio.run(async_main())
