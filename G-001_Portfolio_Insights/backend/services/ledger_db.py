"""Storage schema and persistence helpers for G-001 fund transaction ledger (PostgreSQL default + SQLite fallback)."""

from __future__ import annotations

import datetime
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

import yaml

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "fund_ledger.db"
REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PG_CONFIG = REPO_ROOT / "G-002_GateOfBabylon" / "eastmoney" / "config.yaml"
LEDGER_DDL_PATH = REPO_ROOT / "G-002_GateOfBabylon" / "schema" / "fund_ledger.sql"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS funds (
    fund_id TEXT PRIMARY KEY,
    fund_name TEXT NOT NULL,
    latest_nav REAL,
    latest_acc_nav REAL,
    latest_nav_date TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fund_name_aliases (
    raw_name TEXT PRIMARY KEY,
    fund_id TEXT NOT NULL REFERENCES funds(fund_id),
    match_method TEXT NOT NULL,
    match_confidence REAL NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fund_nav_cache (
    fund_id TEXT NOT NULL REFERENCES funds(fund_id),
    nav_date TEXT NOT NULL,
    unit_nav REAL NOT NULL,
    acc_nav REAL,
    PRIMARY KEY (fund_id, nav_date)
);

CREATE TABLE IF NOT EXISTS fund_transactions (
    record_uid TEXT PRIMARY KEY,
    contract_no TEXT NOT NULL DEFAULT '',
    fund_id TEXT REFERENCES funds(fund_id),
    raw_fund_name TEXT NOT NULL,
    trade_date TEXT,
    confirm_date TEXT NOT NULL,
    effective_date TEXT NOT NULL,
    raw_trade_type TEXT NOT NULL,
    trade_category TEXT NOT NULL,
    status TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT '人民币',
    nav REAL,
    shares REAL NOT NULL DEFAULT 0,
    shares_delta REAL NOT NULL DEFAULT 0,
    fee REAL NOT NULL DEFAULT 0,
    amount REAL NOT NULL DEFAULT 0,
    cash_flow REAL NOT NULL DEFAULT 0,
    list_amount_raw TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL DEFAULT '',
    imported_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tx_fund_date ON fund_transactions (fund_id, effective_date);
CREATE INDEX IF NOT EXISTS idx_tx_confirm_date ON fund_transactions (confirm_date);
CREATE INDEX IF NOT EXISTS idx_tx_category ON fund_transactions (trade_category);
CREATE INDEX IF NOT EXISTS idx_tx_status ON fund_transactions (status);
"""

_DATE_RE = re.compile(r"^20\d{2}-\d{2}-\d{2}$")
_AMOUNT_YUAN_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*元")

_PG_POOL_LOCK = threading.Lock()
_PG_POOLS: Dict[Tuple[str, int, str, str], Any] = {}
_PG_STATEMENT_TIMEOUT_MS = 30000


def utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def is_sqlite_mode(db_path: Optional[str | Path] = None) -> bool:
    if db_path is not None and str(db_path).strip():
        return True
    return bool(os.environ.get("G001_LEDGER_DB_PATH", "").strip())


def get_db_path(db_path: Optional[str | Path] = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    env_path = os.environ.get("G001_LEDGER_DB_PATH", "").strip()
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def load_pg_config(config_path: Optional[str | Path] = None) -> Dict[str, Any]:
    path = Path(
        config_path
        or os.environ.get("G002_PG_CONFIG_PATH", "").strip()
        or DEFAULT_PG_CONFIG
    )
    if not path.is_file():
        raise FileNotFoundError(f"G-002 PG config not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _get_pg_pool(pg_config_path: Optional[str | Path] = None):
    from psycopg2.pool import ThreadedConnectionPool  # noqa: PLC0415

    cfg = load_pg_config(pg_config_path)
    key = (str(cfg["host"]), int(cfg["port"]), str(cfg["database"]), str(cfg["user"]))
    pool = _PG_POOLS.get(key)
    if pool is not None and not pool.closed:
        return pool, cfg

    with _PG_POOL_LOCK:
        pool = _PG_POOLS.get(key)
        if pool is not None and not pool.closed:
            return pool, cfg
        pool = ThreadedConnectionPool(
            minconn=1,
            maxconn=8,
            host=cfg["host"],
            port=int(cfg["port"]),
            user=cfg["user"],
            password=cfg["password"],
            dbname=cfg["database"],
            connect_timeout=10,
            options=f"-c search_path=ledger,public -c statement_timeout={_PG_STATEMENT_TIMEOUT_MS}",
        )
        _PG_POOLS[key] = pool
        return pool, cfg


def close_ledger_pg_pool() -> None:
    """Close all cached PostgreSQL connection pools for the ledger."""
    with _PG_POOL_LOCK:
        for pool in _PG_POOLS.values():
            if pool is not None and not pool.closed:
                pool.closeall()
        _PG_POOLS.clear()


def _translate_qmark_to_pg(sql: str) -> str:
    """Replace SQLite `?` parameter placeholders with `%s` outside single-quoted literals."""
    if "?" not in sql:
        return sql
    out: List[str] = []
    in_single_quote = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single_quote and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single_quote = not in_single_quote
        elif ch == "?" and not in_single_quote:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class LedgerConnection:
    """Unified connection wrapper supporting both SQLite and PostgreSQL (`ledger` schema)."""

    def __init__(self, backend: str, raw_conn: Any) -> None:
        self.backend = backend
        self.raw_conn = raw_conn
        self._cursors: List[Any] = []

    def execute(self, sql: str, params: Any = None):
        if self.backend == "sqlite":
            if params is None:
                return self.raw_conn.execute(sql)
            return self.raw_conn.execute(sql, params)

        import psycopg2.extras  # noqa: PLC0415

        pg_sql = _translate_qmark_to_pg(sql)
        cur = self.raw_conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        self._cursors.append(cur)
        if params is None:
            cur.execute(pg_sql)
        else:
            cur.execute(pg_sql, tuple(params) if not isinstance(params, dict) else params)
        return cur

    def commit(self) -> None:
        self.raw_conn.commit()

    def rollback(self) -> None:
        self.raw_conn.rollback()

    def close_cursors(self) -> None:
        for cur in self._cursors:
            try:
                cur.close()
            except Exception:  # noqa: BLE001
                pass
        self._cursors.clear()


@contextmanager
def get_connection(
    db_path: Optional[str | Path] = None,
    pg_config_path: Optional[str | Path] = None,
) -> Iterator[LedgerConnection]:
    if is_sqlite_mode(db_path):
        path = get_db_path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield LedgerConnection("sqlite", conn)
        finally:
            conn.close()
        return

    import psycopg2  # noqa: PLC0415

    pool, _ = _get_pg_pool(pg_config_path)
    conn = None
    discard = False
    for attempt in range(2):
        conn = pool.getconn()
        if conn.closed:
            pool.putconn(conn, close=True)
            conn = None
            if attempt == 0:
                continue
            raise psycopg2.InterfaceError("closed connection from ledger pool")
        break

    wrapper = LedgerConnection("postgres", conn)
    try:
        yield wrapper
    except Exception:
        try:
            if conn is not None and not conn.closed:
                conn.rollback()
        except Exception:  # noqa: BLE001
            discard = True
        raise
    finally:
        wrapper.close_cursors()
        if conn is not None:
            try:
                pool.putconn(conn, close=discard or bool(conn.closed))
            except Exception:  # noqa: BLE001
                pass


def init_db(
    db_path: Optional[str | Path] = None,
    pg_config_path: Optional[str | Path] = None,
) -> Path | str:
    if is_sqlite_mode(db_path):
        path = get_db_path(db_path)
        with get_connection(path) as conn:
            conn.raw_conn.executescript(SCHEMA_SQL)
            conn.commit()
        return path

    if not LEDGER_DDL_PATH.is_file():
        raise FileNotFoundError(f"Ledger DDL not found: {LEDGER_DDL_PATH}")
    ddl_sql = LEDGER_DDL_PATH.read_text(encoding="utf-8")
    _, cfg = _get_pg_pool(pg_config_path)
    with get_connection(pg_config_path=pg_config_path) as conn:
        with conn.raw_conn.cursor() as cur:
            cur.execute(ddl_sql)
        conn.commit()
    return f"postgresql://{cfg['host']}:{cfg['port']}/{cfg['database']}?schema=ledger"


def _safe_float(val: Any, default: Optional[float] = 0.0) -> Optional[float]:
    if val is None:
        return default
    s = str(val).replace(",", "").strip()
    if not s or s in ("--", "-"):
        return default
    try:
        return float(s)
    except ValueError:
        return default


def _parse_list_amount_yuan(raw: str) -> Optional[float]:
    if not raw:
        return None
    m = _AMOUNT_YUAN_RE.search(str(raw).replace(",", ""))
    if not m:
        return None
    try:
        return abs(float(m.group(1)))
    except ValueError:
        return None


def classify_trade_category(raw_trade_type: str) -> str:
    t = (raw_trade_type or "").strip()
    if t in ("定时定额投资", "定投") or "定投" in t or "定时定额" in t:
        return "dca"
    if t in ("申购", "普通申购", "认购", "买入", "购买") or "申购" in t or "认购" in t or "购买" in t:
        return "purchase"
    if t in ("赎回", "普通赎回", "快速赎回", "卖出") or "赎回" in t:
        return "redeem"
    if "修改分红方式" in t:
        return "other"
    if t in ("基金转换转入", "转换转入", "转入") or "转入" in t:
        return "transfer_in"
    if t in ("基金转换转出", "转换转出", "转出") or "转出" in t:
        return "transfer_out"
    if t in ("红利", "分红", "红利再投", "红利再投资", "现金分红") or "红利" in t or "分红" in t:
        return "dividend"
    return "other"


def build_record_uid(
    contract_no: str,
    confirm_date: str,
    raw_fund_name: str,
    raw_trade_type: str,
    shares: float,
    nav: Optional[float],
) -> str:
    c = (contract_no or "").strip()
    if c:
        return c
    nav_val = nav if nav is not None else 0.0
    return f"nocontract:{confirm_date}:{raw_fund_name}:{raw_trade_type}:{shares:.4f}:{nav_val:.4f}"


def normalize_transaction_record(
    raw: Dict[str, Any],
    fund_id: Optional[str],
    source_file: str = "",
    imported_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Convert raw T-002 JSONL/CSV record into normalized row dict."""
    raw_fund_name = str(raw.get("交易产品") or "").strip()
    raw_trade_type = str(raw.get("委托类型") or "").strip()
    category = classify_trade_category(raw_trade_type)
    status = str(raw.get("交易状态") or "").strip() or "未知"
    currency = str(raw.get("币种") or "人民币").strip() or "人民币"

    raw_confirm_date = str(raw.get("确认日期") or "").strip()
    confirm_date = raw_confirm_date if _DATE_RE.match(raw_confirm_date) else raw_confirm_date
    raw_trade_date = str(raw.get("交易日期") or "").strip()
    trade_date = raw_trade_date if _DATE_RE.match(raw_trade_date) else None
    effective_date = trade_date or (confirm_date if _DATE_RE.match(confirm_date) else "")

    nav = _safe_float(raw.get("净值"), default=None)
    shares = _safe_float(raw.get("确认份额"), default=0.0) or 0.0
    fee = _safe_float(raw.get("确认费用"), default=0.0) or 0.0
    list_amount_raw = str(raw.get("list_amount") or "").strip()
    contract_no = str(raw.get("合同号") or "").strip()

    is_success = status == "成功"
    shares_delta = 0.0
    amount = 0.0
    cash_flow = 0.0

    if is_success:
        if category in ("dca", "purchase", "transfer_in"):
            shares_delta = shares
            if nav is not None and shares > 0:
                amount = round(nav * shares + fee, 2)
            else:
                amount = round(_parse_list_amount_yuan(list_amount_raw) or 0.0, 2)
            cash_flow = -amount
        elif category in ("redeem", "transfer_out"):
            shares_delta = -shares
            if nav is not None and shares > 0:
                amount = round(max(nav * shares - fee, 0.0), 2)
            else:
                amount = round(_parse_list_amount_yuan(list_amount_raw) or 0.0, 2)
            cash_flow = amount
        elif category == "dividend":
            if shares > 0:
                shares_delta = shares
                amount = round((nav or 0.0) * shares, 2)
                cash_flow = 0.0
            else:
                shares_delta = 0.0
                amount = round(_parse_list_amount_yuan(list_amount_raw) or 0.0, 2)
                cash_flow = amount

    record_uid = build_record_uid(
        contract_no=contract_no,
        confirm_date=confirm_date,
        raw_fund_name=raw_fund_name,
        raw_trade_type=raw_trade_type,
        shares=shares,
        nav=nav,
    )

    return {
        "record_uid": record_uid,
        "contract_no": contract_no,
        "fund_id": fund_id,
        "raw_fund_name": raw_fund_name,
        "trade_date": trade_date,
        "confirm_date": confirm_date,
        "effective_date": effective_date,
        "raw_trade_type": raw_trade_type,
        "trade_category": category,
        "status": status,
        "currency": currency,
        "nav": nav,
        "shares": shares,
        "shares_delta": shares_delta,
        "fee": fee,
        "amount": amount,
        "cash_flow": cash_flow,
        "list_amount_raw": list_amount_raw,
        "source_file": source_file,
        "imported_at": imported_at or utc_now_iso(),
    }


def upsert_funds(conn: LedgerConnection, rows: Iterable[Dict[str, Any]]) -> None:
    batch = list(rows)
    if not batch:
        return
    now = utc_now_iso()
    if conn.backend == "sqlite":
        conn.raw_conn.executemany(
            """
            INSERT INTO funds (fund_id, fund_name, latest_nav, latest_acc_nav, latest_nav_date, updated_at)
            VALUES (:fund_id, :fund_name, :latest_nav, :latest_acc_nav, :latest_nav_date, :updated_at)
            ON CONFLICT(fund_id) DO UPDATE SET
                fund_name = excluded.fund_name,
                latest_nav = COALESCE(excluded.latest_nav, funds.latest_nav),
                latest_acc_nav = COALESCE(excluded.latest_acc_nav, funds.latest_acc_nav),
                latest_nav_date = COALESCE(excluded.latest_nav_date, funds.latest_nav_date),
                updated_at = excluded.updated_at
            """,
            [
                {
                    "fund_id": r["fund_id"],
                    "fund_name": r["fund_name"],
                    "latest_nav": r.get("latest_nav"),
                    "latest_acc_nav": r.get("latest_acc_nav"),
                    "latest_nav_date": r.get("latest_nav_date"),
                    "updated_at": r.get("updated_at") or now,
                }
                for r in batch
            ],
        )
        return

    from psycopg2.extras import execute_values  # noqa: PLC0415

    values = [
        (
            r["fund_id"],
            r["fund_name"],
            r.get("latest_nav"),
            r.get("latest_acc_nav"),
            r.get("latest_nav_date"),
            r.get("updated_at") or now,
        )
        for r in batch
    ]
    with conn.raw_conn.cursor() as cur:
        execute_values(
            cur,
            """
            INSERT INTO ledger.funds (fund_id, fund_name, latest_nav, latest_acc_nav, latest_nav_date, updated_at)
            VALUES %s
            ON CONFLICT (fund_id) DO UPDATE SET
                fund_name = EXCLUDED.fund_name,
                latest_nav = COALESCE(EXCLUDED.latest_nav, ledger.funds.latest_nav),
                latest_acc_nav = COALESCE(EXCLUDED.latest_acc_nav, ledger.funds.latest_acc_nav),
                latest_nav_date = COALESCE(EXCLUDED.latest_nav_date, ledger.funds.latest_nav_date),
                updated_at = EXCLUDED.updated_at
            """,
            values,
            page_size=1000,
        )


def upsert_aliases(conn: LedgerConnection, rows: Iterable[Dict[str, Any]]) -> None:
    batch = list(rows)
    if not batch:
        return
    now = utc_now_iso()
    if conn.backend == "sqlite":
        conn.raw_conn.executemany(
            """
            INSERT INTO fund_name_aliases (raw_name, fund_id, match_method, match_confidence, updated_at)
            VALUES (:raw_name, :fund_id, :match_method, :match_confidence, :updated_at)
            ON CONFLICT(raw_name) DO UPDATE SET
                fund_id = excluded.fund_id,
                match_method = excluded.match_method,
                match_confidence = excluded.match_confidence,
                updated_at = excluded.updated_at
            """,
            [
                {
                    "raw_name": r["raw_name"],
                    "fund_id": r["fund_id"],
                    "match_method": r["match_method"],
                    "match_confidence": float(r["match_confidence"]),
                    "updated_at": r.get("updated_at") or now,
                }
                for r in batch
            ],
        )
        return

    from psycopg2.extras import execute_values  # noqa: PLC0415

    values = [
        (
            r["raw_name"],
            r["fund_id"],
            r["match_method"],
            float(r["match_confidence"]),
            r.get("updated_at") or now,
        )
        for r in batch
    ]
    with conn.raw_conn.cursor() as cur:
        execute_values(
            cur,
            """
            INSERT INTO ledger.fund_name_aliases (raw_name, fund_id, match_method, match_confidence, updated_at)
            VALUES %s
            ON CONFLICT (raw_name) DO UPDATE SET
                fund_id = EXCLUDED.fund_id,
                match_method = EXCLUDED.match_method,
                match_confidence = EXCLUDED.match_confidence,
                updated_at = EXCLUDED.updated_at
            """,
            values,
            page_size=1000,
        )


def upsert_nav_cache(conn: LedgerConnection, rows: Iterable[Dict[str, Any]]) -> int:
    batch = list(rows)
    if not batch:
        return 0
    if conn.backend == "sqlite":
        conn.raw_conn.executemany(
            """
            INSERT INTO fund_nav_cache (fund_id, nav_date, unit_nav, acc_nav)
            VALUES (:fund_id, :nav_date, :unit_nav, :acc_nav)
            ON CONFLICT(fund_id, nav_date) DO UPDATE SET
                unit_nav = excluded.unit_nav,
                acc_nav = excluded.acc_nav
            """,
            batch,
        )
        return len(batch)

    from psycopg2.extras import execute_values  # noqa: PLC0415

    values = [
        (
            r["fund_id"],
            r["nav_date"],
            r["unit_nav"],
            r.get("acc_nav"),
        )
        for r in batch
    ]
    with conn.raw_conn.cursor() as cur:
        execute_values(
            cur,
            """
            INSERT INTO ledger.fund_nav_cache (fund_id, nav_date, unit_nav, acc_nav)
            VALUES %s
            ON CONFLICT (fund_id, nav_date) DO UPDATE SET
                unit_nav = EXCLUDED.unit_nav,
                acc_nav = EXCLUDED.acc_nav
            """,
            values,
            page_size=1000,
        )
    return len(batch)


def upsert_transactions(conn: LedgerConnection, rows: Iterable[Dict[str, Any]]) -> int:
    batch = list(rows)
    if not batch:
        return 0
    if conn.backend == "sqlite":
        conn.raw_conn.executemany(
            """
            INSERT INTO fund_transactions (
                record_uid, contract_no, fund_id, raw_fund_name,
                trade_date, confirm_date, effective_date,
                raw_trade_type, trade_category, status, currency,
                nav, shares, shares_delta, fee, amount, cash_flow,
                list_amount_raw, source_file, imported_at
            ) VALUES (
                :record_uid, :contract_no, :fund_id, :raw_fund_name,
                :trade_date, :confirm_date, :effective_date,
                :raw_trade_type, :trade_category, :status, :currency,
                :nav, :shares, :shares_delta, :fee, :amount, :cash_flow,
                :list_amount_raw, :source_file, :imported_at
            )
            ON CONFLICT(record_uid) DO UPDATE SET
                fund_id = COALESCE(excluded.fund_id, fund_transactions.fund_id),
                raw_fund_name = excluded.raw_fund_name,
                trade_date = excluded.trade_date,
                confirm_date = excluded.confirm_date,
                effective_date = excluded.effective_date,
                raw_trade_type = excluded.raw_trade_type,
                trade_category = excluded.trade_category,
                status = excluded.status,
                currency = excluded.currency,
                nav = excluded.nav,
                shares = excluded.shares,
                shares_delta = excluded.shares_delta,
                fee = excluded.fee,
                amount = excluded.amount,
                cash_flow = excluded.cash_flow,
                list_amount_raw = CASE
                    WHEN excluded.list_amount_raw != '' THEN excluded.list_amount_raw
                    ELSE fund_transactions.list_amount_raw
                END,
                source_file = excluded.source_file,
                imported_at = excluded.imported_at
            """,
            batch,
        )
        return len(batch)

    from psycopg2.extras import execute_values  # noqa: PLC0415

    values = [
        (
            r["record_uid"],
            r["contract_no"],
            r["fund_id"],
            r["raw_fund_name"],
            r["trade_date"],
            r["confirm_date"],
            r["effective_date"],
            r["raw_trade_type"],
            r["trade_category"],
            r["status"],
            r["currency"],
            r["nav"],
            r["shares"],
            r["shares_delta"],
            r["fee"],
            r["amount"],
            r["cash_flow"],
            r["list_amount_raw"],
            r["source_file"],
            r["imported_at"],
        )
        for r in batch
    ]
    with conn.raw_conn.cursor() as cur:
        execute_values(
            cur,
            """
            INSERT INTO ledger.fund_transactions (
                record_uid, contract_no, fund_id, raw_fund_name,
                trade_date, confirm_date, effective_date,
                raw_trade_type, trade_category, status, currency,
                nav, shares, shares_delta, fee, amount, cash_flow,
                list_amount_raw, source_file, imported_at
            ) VALUES %s
            ON CONFLICT (record_uid) DO UPDATE SET
                fund_id = COALESCE(EXCLUDED.fund_id, ledger.fund_transactions.fund_id),
                raw_fund_name = EXCLUDED.raw_fund_name,
                trade_date = EXCLUDED.trade_date,
                confirm_date = EXCLUDED.confirm_date,
                effective_date = EXCLUDED.effective_date,
                raw_trade_type = EXCLUDED.raw_trade_type,
                trade_category = EXCLUDED.trade_category,
                status = EXCLUDED.status,
                currency = EXCLUDED.currency,
                nav = EXCLUDED.nav,
                shares = EXCLUDED.shares,
                shares_delta = EXCLUDED.shares_delta,
                fee = EXCLUDED.fee,
                amount = EXCLUDED.amount,
                cash_flow = EXCLUDED.cash_flow,
                list_amount_raw = CASE
                    WHEN EXCLUDED.list_amount_raw != '' THEN EXCLUDED.list_amount_raw
                    ELSE ledger.fund_transactions.list_amount_raw
                END,
                source_file = EXCLUDED.source_file,
                imported_at = EXCLUDED.imported_at
            """,
            values,
            page_size=1000,
        )
    return len(batch)


def set_sync_meta(conn: LedgerConnection, key: str, value: str, updated_at: Optional[str] = None) -> None:
    conn.execute(
        """
        INSERT INTO sync_metadata (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = excluded.updated_at
        """,
        (key, value, updated_at or utc_now_iso()),
    )
