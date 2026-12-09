"""SQLite storage schema and persistence helpers for G-001 fund transaction ledger."""

from __future__ import annotations

import datetime
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, Optional

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "fund_ledger.db"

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


def utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def get_db_path(db_path: Optional[str | Path] = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    env_path = os.environ.get("G001_LEDGER_DB_PATH", "").strip()
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


@contextmanager
def get_connection(db_path: Optional[str | Path] = None) -> Iterator[sqlite3.Connection]:
    path = get_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: Optional[str | Path] = None) -> Path:
    path = get_db_path(db_path)
    with get_connection(path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    return path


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
    """Convert raw T-002 JSONL/CSV record into normalized SQLite row dict."""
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


def upsert_funds(conn: sqlite3.Connection, rows: Iterable[Dict[str, Any]]) -> None:
    now = utc_now_iso()
    conn.executemany(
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
            for r in rows
        ],
    )


def upsert_aliases(conn: sqlite3.Connection, rows: Iterable[Dict[str, Any]]) -> None:
    now = utc_now_iso()
    conn.executemany(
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
            for r in rows
        ],
    )


def upsert_nav_cache(conn: sqlite3.Connection, rows: Iterable[Dict[str, Any]]) -> int:
    batch = list(rows)
    if not batch:
        return 0
    conn.executemany(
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


def upsert_transactions(conn: sqlite3.Connection, rows: Iterable[Dict[str, Any]]) -> int:
    batch = list(rows)
    if not batch:
        return 0
    conn.executemany(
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


def set_sync_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        """
        INSERT INTO sync_metadata (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = excluded.updated_at
        """,
        (key, value, utc_now_iso()),
    )
