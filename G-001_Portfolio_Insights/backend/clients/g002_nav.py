"""Read-only PostgreSQL client for G-002 fund NAV history with connection pooling."""

from __future__ import annotations

import asyncio
import datetime
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import psycopg2
from psycopg2.pool import ThreadedConnectionPool

from services.ledger_sync import load_pg_config


class G002NavDatabaseError(RuntimeError):
    """Raised when G-002 PostgreSQL config, connection, or query fails."""


_POOL_LOCK = threading.Lock()
_PG_POOL: Optional[ThreadedConnectionPool] = None
_STATEMENT_TIMEOUT_MS = 15000


def _get_pg_pool() -> ThreadedConnectionPool:
    global _PG_POOL
    if _PG_POOL is not None and not _PG_POOL.closed:
        return _PG_POOL

    with _POOL_LOCK:
        if _PG_POOL is not None and not _PG_POOL.closed:
            return _PG_POOL
        try:
            cfg = load_pg_config()
            _PG_POOL = ThreadedConnectionPool(
                minconn=1,
                maxconn=8,
                host=cfg["host"],
                port=cfg["port"],
                user=cfg["user"],
                password=cfg["password"],
                dbname=cfg["database"],
                connect_timeout=10,
            )
            return _PG_POOL
        except FileNotFoundError as exc:
            raise G002NavDatabaseError("G-002 数据库配置缺失") from exc
        except KeyError as exc:
            raise G002NavDatabaseError(f"G-002 数据库配置缺少必要字段: {exc.args[0]}") from exc
        except Exception as exc:  # noqa: BLE001
            raise G002NavDatabaseError(f"G-002 数据库连接池初始化失败: {type(exc).__name__}") from exc


def close_pg_pool() -> None:
    """Close the shared PostgreSQL connection pool if initialized."""
    global _PG_POOL
    with _POOL_LOCK:
        if _PG_POOL is not None and not _PG_POOL.closed:
            _PG_POOL.closeall()
        _PG_POOL = None


def _execute_readonly_query(sql: str, params: Tuple[Any, ...]) -> List[Tuple[Any, ...]]:
    """Execute a read-only SQL query using the pool, retrying once on a stale connection."""
    last_exc: Optional[Exception] = None
    for attempt in range(2):
        pool = _get_pg_pool()
        conn = None
        discard = False
        try:
            conn = pool.getconn()
            if conn.closed:
                discard = True
                raise psycopg2.InterfaceError("closed connection from pool")
            if not conn.autocommit:
                conn.rollback()
            with conn.cursor() as cur:
                cur.execute("BEGIN READ ONLY")
                cur.execute(f"SET LOCAL statement_timeout = {_STATEMENT_TIMEOUT_MS}")
                cur.execute(sql, params)
                rows = cur.fetchall()
            conn.rollback()
            return rows
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as exc:
            discard = True
            last_exc = exc
            if attempt == 0:
                continue
            raise G002NavDatabaseError(f"G-002 数据库查询失败: {type(exc).__name__}") from exc
        except G002NavDatabaseError:
            raise
        except Exception as exc:  # noqa: BLE001
            if conn is not None and not conn.closed:
                try:
                    conn.rollback()
                except Exception:  # noqa: BLE001
                    discard = True
            raise G002NavDatabaseError(f"G-002 数据库查询失败: {type(exc).__name__}") from exc
        finally:
            if conn is not None:
                try:
                    pool.putconn(conn, close=discard or bool(conn.closed))
                except Exception:  # noqa: BLE001
                    pass

    raise G002NavDatabaseError(f"G-002 数据库查询失败: {type(last_exc).__name__ if last_exc else 'UnknownError'}")


def _row_to_record(nav_date: datetime.date, unit_nav: Any, acc_nav: Any) -> Dict[str, Any]:
    return {
        "FSRQ": nav_date.isoformat(),
        "DWJZ": str(unit_nav) if unit_nav is not None else None,
        "LJJZ": str(acc_nav) if acc_nav is not None else None,
    }


def fetch_fund_nav_from_db(
    code: str,
    start_date: datetime.date,
    end_date: datetime.date,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Fetch single-fund NAV rows from G-002 public.fund_nav."""
    started = time.perf_counter()
    sql = (
        "SELECT date, net_asset_value, accumulated_asset_value "
        "FROM public.fund_nav "
        "WHERE fund_id = %s AND date BETWEEN %s AND %s "
        "ORDER BY date ASC"
    )
    rows = _execute_readonly_query(sql, (code, start_date, end_date))
    query_ms = round((time.perf_counter() - started) * 1000, 2)

    records = [_row_to_record(nav_date, unit_nav, acc_nav) for nav_date, unit_nav, acc_nav in rows]
    missing_cumulative_count = sum(1 for r in records if r["LJJZ"] is None)
    meta = {
        "source": "g002_pg",
        "query_ms": query_ms,
        "count": len(records),
        "missing_cumulative_count": missing_cumulative_count,
        "start_date": records[0]["FSRQ"] if records else None,
        "end_date": records[-1]["FSRQ"] if records else None,
        "latest_date": records[-1]["FSRQ"] if records else None,
    }
    return records, meta


def fetch_funds_nav_batch_from_db(
    codes: Sequence[str],
    start_date: datetime.date,
    end_date: datetime.date,
) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, Any]]:
    """Batch-fetch NAV rows for multiple funds in a single SQL query."""
    unique_codes = list(dict.fromkeys(str(c) for c in codes if c))
    records_by_code: Dict[str, List[Dict[str, Any]]] = {code: [] for code in unique_codes}
    if not unique_codes:
        return records_by_code, {
            "source": "g002_pg",
            "query_ms": 0.0,
            "fund_count": 0,
            "row_count": 0,
            "missing_cumulative_count": 0,
        }

    started = time.perf_counter()
    sql = (
        "SELECT fund_id, date, net_asset_value, accumulated_asset_value "
        "FROM public.fund_nav "
        "WHERE fund_id = ANY(%s) AND date BETWEEN %s AND %s "
        "ORDER BY fund_id, date ASC"
    )
    rows = _execute_readonly_query(sql, (unique_codes, start_date, end_date))
    query_ms = round((time.perf_counter() - started) * 1000, 2)

    missing_cumulative_count = 0
    for fund_id, nav_date, unit_nav, acc_nav in rows:
        record = _row_to_record(nav_date, unit_nav, acc_nav)
        if record["LJJZ"] is None:
            missing_cumulative_count += 1
        records_by_code.setdefault(fund_id, []).append(record)

    meta = {
        "source": "g002_pg",
        "query_ms": query_ms,
        "fund_count": len(unique_codes),
        "row_count": len(rows),
        "missing_cumulative_count": missing_cumulative_count,
    }
    return records_by_code, meta


async def get_fund_nav_from_db(
    code: str,
    start_date: datetime.date,
    end_date: datetime.date,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    return await asyncio.to_thread(fetch_fund_nav_from_db, code, start_date, end_date)


async def get_funds_nav_batch_from_db(
    codes: Sequence[str],
    start_date: datetime.date,
    end_date: datetime.date,
) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, Any]]:
    return await asyncio.to_thread(fetch_funds_nav_batch_from_db, codes, start_date, end_date)
