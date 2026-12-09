"""Sync T-002 collected fund transactions into SQLite and resolve fund_id/NAVs via G-002 PostgreSQL."""

from __future__ import annotations

import argparse
import csv
import datetime
import difflib
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import yaml

from services.ledger_db import (
    get_connection,
    get_db_path,
    init_db,
    normalize_transaction_record,
    set_sync_meta,
    upsert_aliases,
    upsert_funds,
    upsert_nav_cache,
    upsert_transactions,
    utc_now_iso,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PG_CONFIG = REPO_ROOT / "G-002_GateOfBabylon" / "eastmoney" / "config.yaml"
DEFAULT_T002_CACHE_DIR = REPO_ROOT / "T-002_CMB_Fund_Exporter" / ".cache"

_SHARE_CLASS_TAIL_RE = re.compile(r"([ACEHI])(?:类)?(?:\s*\(?(?:LOF|QDII|人民币)\)?)?$", re.I)
_SHARE_CLASS_MID_RE = re.compile(r"([ACEHI])(?:类)?(?=\s*(?:\(|人民币|QDII|$))", re.I)


def normalize_fund_name(name: str) -> str:
    s = unicodedata.normalize("NFKC", (name or "").strip())
    s = s.replace("（", "(").replace("）", ")")
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"([ACEHIacehi])类", r"\1", s)
    return s.lower()


def extract_share_class(name: str) -> Optional[str]:
    norm = normalize_fund_name(name)
    if not norm:
        return None
    m = _SHARE_CLASS_TAIL_RE.search(norm)
    if m:
        return m.group(1).upper()
    m2 = _SHARE_CLASS_MID_RE.search(norm)
    if m2:
        return m2.group(1).upper()
    return None


def name_similarity(a: str, b: str) -> float:
    na = normalize_fund_name(a)
    nb = normalize_fund_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    seq = difflib.SequenceMatcher(None, na, nb).ratio()
    sa, sb = set(na), set(nb)
    jaccard = len(sa & sb) / max(len(sa | sb), 1)
    bonus = 0.0
    ca, cb = extract_share_class(a), extract_share_class(b)
    if ca and cb:
        bonus += 0.06 if ca == cb else -0.08
    if na[:4] == nb[:4]:
        bonus += 0.05
    return min(1.0, max(0.0, 0.72 * seq + 0.28 * jaccard + bonus))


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


def connect_pg(cfg: Dict[str, Any]):
    import psycopg2  # noqa: PLC0415

    return psycopg2.connect(
        host=cfg["host"],
        port=cfg["port"],
        user=cfg["user"],
        password=cfg["password"],
        dbname=cfg["database"],
        connect_timeout=10,
    )


def discover_default_inputs() -> List[Path]:
    cache_dir = Path(os.environ.get("T002_CACHE_DIR", "").strip() or DEFAULT_T002_CACHE_DIR)
    if not cache_dir.is_dir():
        return []
    return sorted(cache_dir.glob("records_*.jsonl"))


def load_raw_records(paths: Sequence[Path]) -> List[Tuple[str, Dict[str, Any]]]:
    loaded: List[Tuple[str, Dict[str, Any]]] = []
    for p in paths:
        if not p.is_file():
            continue
        if p.suffix.lower() == ".jsonl":
            with p.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    loaded.append((p.name, json.loads(line)))
        elif p.suffix.lower() == ".csv":
            with p.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    loaded.append((p.name, dict(row)))
    return loaded


def _collect_nav_samples(records: Iterable[Tuple[str, Dict[str, Any]]]) -> Dict[str, List[Tuple[str, float]]]:
    """Collect up to 5 (date, nav) verification pairs per raw product name."""
    samples: Dict[str, List[Tuple[str, float]]] = defaultdict(list)
    seen: Dict[str, set] = defaultdict(set)
    for _, raw in records:
        name = str(raw.get("交易产品") or "").strip()
        if not name or len(samples[name]) >= 5:
            continue
        nav_raw = str(raw.get("净值") or "").strip()
        try:
            nav_val = float(nav_raw)
        except ValueError:
            continue
        if nav_val <= 0:
            continue
        for dt_key in ("交易日期", "确认日期"):
            dt = str(raw.get(dt_key) or "").strip()
            if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", dt) and (dt, nav_val) not in seen[name]:
                seen[name].add((dt, nav_val))
                samples[name].append((dt, nav_val))
                break
    return samples


def _verify_candidates_with_pg_nav(
    pg_cur,
    candidate_ids: List[str],
    samples: List[Tuple[str, float]],
) -> List[Tuple[str, int, float]]:
    """Return [(fund_id, match_count, avg_err)] sorted by best NAV match."""
    if not candidate_ids or not samples:
        return []
    dates = sorted({d for d, _ in samples})
    pg_cur.execute(
        """
        SELECT fund_id, date::text, net_asset_value::float
        FROM public.fund_nav
        WHERE fund_id = ANY(%s) AND date = ANY(%s::date[])
        """,
        (candidate_ids, dates),
    )
    nav_map: Dict[Tuple[str, str], float] = {}
    for fid, dt_str, nav_val in pg_cur.fetchall():
        if nav_val is not None:
            nav_map[(fid, dt_str)] = float(nav_val)

    scored: List[Tuple[str, int, float]] = []
    for fid in candidate_ids:
        hits = 0
        err_sum = 0.0
        for dt_str, target_nav in samples:
            actual = nav_map.get((fid, dt_str))
            if actual is None:
                continue
            diff = abs(actual - target_nav)
            if diff <= 0.0005:
                hits += 1
                err_sum += diff
        if hits > 0:
            scored.append((fid, hits, err_sum / hits))
    scored.sort(key=lambda x: (-x[1], x[2]))
    return scored


def _reverse_lookup_by_pg_nav(
    pg_cur,
    raw_name: str,
    samples: List[Tuple[str, float]],
    id_to_name: Dict[str, str],
) -> Optional[Tuple[str, str, float]]:
    """Query public.fund_nav by exact (date, nav) and pick highest name similarity."""
    if not samples:
        return None
    hit_counts: Dict[str, int] = defaultdict(int)
    for dt_str, target_nav in samples[:3]:
        pg_cur.execute(
            """
            SELECT fund_id
            FROM public.fund_nav
            WHERE date = %s::date AND ABS(net_asset_value - %s) <= 0.0002
            LIMIT 80
            """,
            (dt_str, target_nav),
        )
        for (fid,) in pg_cur.fetchall():
            hit_counts[fid] += 1

    if not hit_counts:
        return None

    best_fid = None
    best_score = -1.0
    for fid, hits in hit_counts.items():
        cname = id_to_name.get(fid, "")
        sim = name_similarity(raw_name, cname)
        if sim < 0.30:
            continue
        combined = hits * 0.5 + sim
        if combined > best_score:
            best_score = combined
            best_fid = fid

    if best_fid and best_fid in id_to_name:
        sim = name_similarity(raw_name, id_to_name[best_fid])
        return best_fid, id_to_name[best_fid], round(max(sim, 0.75), 4)
    return None


def _lookup_eastmoney_search(raw_name: str) -> Optional[Tuple[str, str, float]]:
    """Fallback to Eastmoney FundSearchAPI when a fund is absent from G-002 PG."""
    import httpx  # noqa: PLC0415

    clean_key = re.sub(r"(?:\(|（)?(?:QDII|FOF|LOF|人民币|[ACEHI]类?)(?:\)|）)?|-", " ", raw_name, flags=re.I)
    clean_key = re.sub(r"\s+", " ", clean_key).strip()[:16] or raw_name[:12]
    try:
        resp = httpx.get(
            "https://fundsuggest.eastmoney.com/FundSearch/api/FundSearchAPI.ashx",
            params={"m": 1, "key": clean_key},
            headers={"Referer": "https://fund.eastmoney.com/"},
            timeout=8.0,
        )
        resp.raise_for_status()
        datas = [d for d in (resp.json().get("Datas") or []) if str(d.get("CATEGORY")) == "700"]
        if not datas:
            return None
        best = max(datas, key=lambda d: name_similarity(raw_name, d.get("NAME") or ""))
        fid = str(best.get("CODE") or "").strip()
        fname = str(best.get("NAME") or "").strip()
        sim = max(name_similarity(raw_name, fname), name_similarity(clean_key, fname))
        if fid and sim >= 0.35:
            return fid, fname, round(sim, 4)
    except Exception:  # noqa: BLE001
        return None
    return None


def _fetch_eastmoney_nav_fallback(fund_id: str, min_date: str) -> List[Dict[str, Any]]:
    """Fetch daily NAV from Eastmoney lsjz when PG fund_nav has no rows for fund_id."""
    import httpx  # noqa: PLC0415

    rows: List[Dict[str, Any]] = []
    try:
        with httpx.Client(timeout=10.0, headers={"Referer": "https://fund.eastmoney.com/"}) as client:
            for page in range(1, 10):
                resp = client.get(
                    "https://api.fund.eastmoney.com/f10/lsjz",
                    params={"fundCode": fund_id, "pageIndex": page, "pageSize": 20, "startDate": min_date},
                )
                resp.raise_for_status()
                items = (resp.json().get("Data") or {}).get("LSJZList") or []
                if not items:
                    break
                for it in items:
                    dt = str(it.get("FSRQ") or "").strip()
                    dwjz = it.get("DWJZ")
                    ljjz = it.get("LJJZ")
                    if dt and dwjz not in (None, ""):
                        rows.append(
                            {
                                "fund_id": fund_id,
                                "nav_date": dt,
                                "unit_nav": float(dwjz),
                                "acc_nav": float(ljjz) if ljjz not in (None, "") else None,
                            }
                        )
                if len(items) < 20:
                    break
    except Exception:  # noqa: BLE001
        return []
    return rows


def resolve_fund_mappings(
    raw_names: Sequence[str],
    nav_samples: Dict[str, List[Tuple[str, float]]],
    conn,
    pg_conn=None,
) -> Tuple[Dict[str, str], Dict[str, Dict[str, Any]], List[str]]:
    """Resolve raw product names -> fund_id. Returns (name_to_id, funds_meta, unmatched)."""
    existing_aliases = {
        row["raw_name"]: row["fund_id"]
        for row in conn.execute("SELECT raw_name, fund_id FROM fund_name_aliases").fetchall()
    }
    existing_funds = {
        row["fund_id"]: dict(row)
        for row in conn.execute("SELECT * FROM funds").fetchall()
    }

    name_to_id: Dict[str, str] = {}
    funds_meta: Dict[str, Dict[str, Any]] = dict(existing_funds)
    aliases_to_save: List[Dict[str, Any]] = []
    unmatched: List[str] = []

    if pg_conn is None:
        for raw_name in raw_names:
            if raw_name in existing_aliases:
                name_to_id[raw_name] = existing_aliases[raw_name]
            else:
                unmatched.append(raw_name)
        return name_to_id, funds_meta, unmatched

    pg_cur = pg_conn.cursor()
    pg_cur.execute("SELECT fund_id, fund_name FROM public.fund_info")
    all_pg_funds = pg_cur.fetchall()

    id_to_name: Dict[str, str] = {}
    exact_index: Dict[str, List[str]] = defaultdict(list)
    norm_index: Dict[str, List[str]] = defaultdict(list)
    for fid, fname in all_pg_funds:
        id_to_name[fid] = fname
        exact_index[fname.strip()].append(fid)
        norm_index[normalize_fund_name(fname)].append(fid)

    for raw_name in raw_names:
        samples = nav_samples.get(raw_name, [])
        matched_fid: Optional[str] = None
        method = ""
        confidence = 0.0

        # Tier 1: Exact / Normalized Exact
        exact_cands = exact_index.get(raw_name.strip(), [])
        if len(exact_cands) == 1:
            matched_fid = exact_cands[0]
            method = "exact"
            confidence = 1.0
        else:
            norm_cands = exact_cands or norm_index.get(normalize_fund_name(raw_name), [])
            if len(norm_cands) == 1:
                matched_fid = norm_cands[0]
                method = "normalized"
                confidence = 0.99
            elif len(norm_cands) > 1:
                verified = _verify_candidates_with_pg_nav(pg_cur, norm_cands, samples)
                matched_fid = verified[0][0] if verified else norm_cands[0]
                method = "nav_verified" if verified else "normalized"
                confidence = 0.98 if verified else 0.90

        # Tier 2: Fuzzy top-15 + NAV verification
        if matched_fid is None:
            scored_names = sorted(
                ((name_similarity(raw_name, fname), fid) for fid, fname in all_pg_funds),
                key=lambda x: x[0],
                reverse=True,
            )[:15]
            top_ids = [fid for _, fid in scored_names]
            verified = _verify_candidates_with_pg_nav(pg_cur, top_ids, samples)
            if verified:
                matched_fid = verified[0][0]
                method = "fuzzy_nav"
                confidence = round(max(0.85, name_similarity(raw_name, id_to_name[matched_fid])), 4)

        # Tier 3: NAV-first reverse lookup for severe OCR garbling
        if matched_fid is None:
            rev = _reverse_lookup_by_pg_nav(pg_cur, raw_name, samples, id_to_name)
            if rev is not None:
                matched_fid, _, confidence = rev
                method = "nav_verified"

        # Tier 3.5: Eastmoney FundSearch fallback for funds absent from G-002 PG
        em_canonical_name: Optional[str] = None
        if matched_fid is None:
            em = _lookup_eastmoney_search(raw_name)
            if em is not None:
                matched_fid, em_canonical_name, confidence = em
                method = "eastmoney_search"

        # Tier 4: Alias cache or high-confidence fuzzy fallback
        if matched_fid is None and raw_name in existing_aliases:
            matched_fid = existing_aliases[raw_name]
            method = "cached"
            confidence = 0.85

        if matched_fid is not None:
            canonical_name = (
                em_canonical_name
                or id_to_name.get(matched_fid)
                or existing_funds.get(matched_fid, {}).get("fund_name")
                or raw_name
            )
            name_to_id[raw_name] = matched_fid
            funds_meta[matched_fid] = {
                "fund_id": matched_fid,
                "fund_name": canonical_name,
                "latest_nav": existing_funds.get(matched_fid, {}).get("latest_nav"),
                "latest_acc_nav": existing_funds.get(matched_fid, {}).get("latest_acc_nav"),
                "latest_nav_date": existing_funds.get(matched_fid, {}).get("latest_nav_date"),
            }
            aliases_to_save.append(
                {
                    "raw_name": raw_name,
                    "fund_id": matched_fid,
                    "match_method": method,
                    "match_confidence": confidence,
                }
            )
        else:
            unmatched.append(raw_name)

    pg_cur.close()
    if funds_meta:
        upsert_funds(conn, funds_meta.values())
    if aliases_to_save:
        upsert_aliases(conn, aliases_to_save)
    return name_to_id, funds_meta, unmatched


def sync_navs_from_pg(
    conn,
    pg_conn,
    fund_ids: Sequence[str],
    min_date: str,
) -> int:
    if not fund_ids or pg_conn is None:
        return 0
    try:
        dt = datetime.datetime.strptime(min_date, "%Y-%m-%d").date()
        nav_start = (dt - datetime.timedelta(days=35)).strftime("%Y-%m-%d")
    except ValueError:
        nav_start = "2025-01-01"

    pg_cur = pg_conn.cursor()
    pg_cur.execute(
        """
        SELECT fund_id, date::text, net_asset_value::float, accumulated_asset_value::float
        FROM public.fund_nav
        WHERE fund_id = ANY(%s) AND date >= %s::date AND net_asset_value IS NOT NULL
        ORDER BY fund_id, date
        """,
        (list(fund_ids), nav_start),
    )
    nav_rows: List[Dict[str, Any]] = []
    latest_by_fund: Dict[str, Tuple[str, float, Optional[float]]] = {}
    for fid, dt_str, unit_nav, acc_nav in pg_cur.fetchall():
        nav_rows.append(
            {
                "fund_id": fid,
                "nav_date": dt_str,
                "unit_nav": float(unit_nav),
                "acc_nav": float(acc_nav) if acc_nav is not None else None,
            }
        )
        prev = latest_by_fund.get(fid)
        if prev is None or dt_str > prev[0]:
            latest_by_fund[fid] = (dt_str, float(unit_nav), float(acc_nav) if acc_nav is not None else None)
    pg_cur.close()

    # Fallback to Eastmoney lsjz for any matched fund_ids absent from PG fund_nav
    pg_found_ids = {r["fund_id"] for r in nav_rows}
    for fid in fund_ids:
        if fid not in pg_found_ids:
            em_rows = _fetch_eastmoney_nav_fallback(fid, nav_start)
            for er in em_rows:
                nav_rows.append(er)
                prev = latest_by_fund.get(fid)
                if prev is None or er["nav_date"] > prev[0]:
                    latest_by_fund[fid] = (er["nav_date"], er["unit_nav"], er["acc_nav"])

    count = upsert_nav_cache(conn, nav_rows)
    if latest_by_fund:
        existing_funds = {
            row["fund_id"]: row["fund_name"]
            for row in conn.execute("SELECT fund_id, fund_name FROM funds").fetchall()
        }
        upsert_funds(
            conn,
            [
                {
                    "fund_id": fid,
                    "fund_name": existing_funds.get(fid, fid),
                    "latest_nav": vals[1],
                    "latest_acc_nav": vals[2],
                    "latest_nav_date": vals[0],
                }
                for fid, vals in latest_by_fund.items()
            ],
        )
    return count


def sync_ledger(
    input_paths: Optional[Sequence[str | Path]] = None,
    db_path: Optional[str | Path] = None,
    pg_config_path: Optional[str | Path] = None,
    skip_pg: bool = False,
) -> Dict[str, Any]:
    resolved_db = init_db(db_path)
    paths = [Path(p) for p in input_paths] if input_paths else discover_default_inputs()
    raw_records = load_raw_records(paths)

    raw_names = sorted({str(r.get("交易产品") or "").strip() for _, r in raw_records if str(r.get("交易产品") or "").strip()})
    nav_samples = _collect_nav_samples(raw_records)

    pg_conn = None
    pg_error = None
    if not skip_pg:
        try:
            cfg = load_pg_config(pg_config_path)
            pg_conn = connect_pg(cfg)
        except Exception as exc:  # noqa: BLE001
            pg_error = str(exc)

    try:
        with get_connection(resolved_db) as conn:
            name_to_id, funds_meta, unmatched = resolve_fund_mappings(
                raw_names=raw_names,
                nav_samples=nav_samples,
                conn=conn,
                pg_conn=pg_conn,
            )

            now_iso = utc_now_iso()
            deduped_tx: Dict[str, Dict[str, Any]] = {}
            min_date = "9999-12-31"
            for src_name, raw in raw_records:
                raw_name = str(raw.get("交易产品") or "").strip()
                fid = name_to_id.get(raw_name)
                tx = normalize_transaction_record(
                    raw=raw,
                    fund_id=fid,
                    source_file=src_name,
                    imported_at=now_iso,
                )
                deduped_tx[tx["record_uid"]] = tx
                if tx["effective_date"] and tx["effective_date"] < min_date:
                    min_date = tx["effective_date"]

            tx_count = upsert_transactions(conn, deduped_tx.values())
            nav_count = sync_navs_from_pg(
                conn=conn,
                pg_conn=pg_conn,
                fund_ids=sorted(set(name_to_id.values())),
                min_date=min_date if min_date != "9999-12-31" else "2026-01-01",
            )
            set_sync_meta(conn, "last_synced_at", now_iso)
            set_sync_meta(conn, "last_sources", json.dumps([str(p) for p in paths], ensure_ascii=False))
            conn.commit()
    finally:
        if pg_conn is not None:
            pg_conn.close()

    return {
        "db_path": str(get_db_path(resolved_db)),
        "input_files": [str(p) for p in paths],
        "raw_rows_read": len(raw_records),
        "transactions_upserted": tx_count,
        "unique_raw_names": len(raw_names),
        "matched_funds": len(set(name_to_id.values())),
        "unmatched_names": unmatched,
        "nav_rows_synced": nav_count,
        "pg_connected": pg_conn is not None,
        "pg_error": pg_error,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", default=[], help="Input JSONL or CSV path (repeatable)")
    parser.add_argument("--db-path", help="Override SQLite DB path")
    parser.add_argument("--pg-config", help="Override G-002 PG config.yaml path")
    parser.add_argument("--skip-pg", action="store_true", help="Skip remote PG lookup and use cached aliases only")
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    result = sync_ledger(
        input_paths=args.input or None,
        db_path=args.db_path,
        pg_config_path=args.pg_config,
        skip_pg=args.skip_pg,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
