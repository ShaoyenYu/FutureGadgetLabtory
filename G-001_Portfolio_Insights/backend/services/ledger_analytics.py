"""Analytics, holdings, PnL, and chart-series queries for the SQLite fund ledger."""

from __future__ import annotations

from collections import defaultdict
import datetime
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from services.ledger_db import get_connection, is_sqlite_mode


def _parse_csv_param(value: Optional[str]) -> List[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _closest_nav_on_or_before(
    nav_rows: List[Tuple[str, float]],
    target_date: str,
) -> Tuple[Optional[float], Optional[str]]:
    """nav_rows must be sorted ascending by nav_date."""
    best_nav: Optional[float] = None
    best_date: Optional[str] = None
    for dt, nav in nav_rows:
        if dt <= target_date:
            best_nav = nav
            best_date = dt
        else:
            break
    return best_nav, best_date


def _resolve_start_nav(
    nav_series: List[Tuple[str, float]],
    target_date: str,
    fallback_tx_nav: Optional[float] = None,
) -> Tuple[Optional[float], Optional[str]]:
    """Resolve period-start NAV: on-or-before target_date, else earliest cached NAV, else first tx NAV."""
    best_nav, best_date = _closest_nav_on_or_before(nav_series, target_date)
    if best_nav is not None:
        return best_nav, best_date
    if nav_series:
        return nav_series[0][1], nav_series[0][0]
    if fallback_tx_nav is not None:
        return fallback_tx_nav, None
    return None, None


def _compute_inferred_opening_shares(all_tx: Sequence[Any]) -> float:
    """Infer pre-period opening shares from the deepest negative running share balance."""
    running = 0.0
    min_running = 0.0
    for tx in all_tx:
        if tx["status"] != "成功":
            continue
        running += float(tx["shares_delta"])
        if running < min_running:
            min_running = running
    return -min_running if min_running < -0.01 else 0.0


def get_ledger_summary(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    fund_ids_param: Optional[str] = None,
    categories_param: Optional[str] = None,
    include_failed: bool = False,
    db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    fund_filter = set(_parse_csv_param(fund_ids_param))
    cat_filter = set(_parse_csv_param(categories_param))

    with get_connection(db_path) as conn:
        bounds_row = conn.execute(
            """
            SELECT
                MIN(CASE WHEN LENGTH(effective_date) = 10 AND effective_date LIKE '20__-__-__' THEN effective_date END) AS min_date,
                MAX(CASE WHEN LENGTH(effective_date) = 10 AND effective_date LIKE '20__-__-__' THEN effective_date END) AS max_date,
                COUNT(*) AS total_records,
                SUM(CASE WHEN fund_id IS NULL THEN 1 ELSE 0 END) AS unmatched_count
            FROM fund_transactions
            """
        ).fetchone()
        latest_nav_row = conn.execute(
            "SELECT MAX(latest_nav_date) AS latest_nav_date FROM funds"
        ).fetchone()
        sync_row = conn.execute(
            "SELECT value FROM sync_metadata WHERE key = 'last_synced_at'"
        ).fetchone()

        min_date = bounds_row["min_date"] or ""
        max_tx_date = bounds_row["max_date"] or ""
        latest_nav_date = (latest_nav_row["latest_nav_date"] if latest_nav_row else None) or ""
        effective_start = start_date or min_date or "2026-01-01"
        effective_end = end_date or max(max_tx_date, latest_nav_date) or "2026-12-31"

        funds_rows = conn.execute(
            """
            SELECT
                f.fund_id,
                f.fund_name,
                f.latest_nav,
                f.latest_nav_date,
                COUNT(t.record_uid) AS tx_count
            FROM funds f
            LEFT JOIN fund_transactions t ON t.fund_id = f.fund_id
            GROUP BY f.fund_id, f.fund_name, f.latest_nav, f.latest_nav_date
            ORDER BY tx_count DESC, f.fund_id ASC
            """
        ).fetchall()

        funds_options = [
            {
                "fund_id": r["fund_id"],
                "fund_name": r["fund_name"],
                "tx_count": int(r["tx_count"] or 0),
            }
            for r in funds_rows
        ]

        nav_by_fund: Dict[str, List[Tuple[str, float]]] = defaultdict(list)
        for r in conn.execute(
            "SELECT fund_id, nav_date, unit_nav FROM fund_nav_cache ORDER BY fund_id, nav_date"
        ).fetchall():
            nav_by_fund[r["fund_id"]].append((r["nav_date"], float(r["unit_nav"])))

        tx_rows = conn.execute(
            """
            SELECT *
            FROM fund_transactions
            WHERE fund_id IS NOT NULL
            ORDER BY effective_date ASC, confirm_date ASC, record_uid ASC
            """
        ).fetchall()

        tx_by_fund: Dict[str, List[Any]] = defaultdict(list)
        for r in tx_rows:
            tx_by_fund[r["fund_id"]].append(r)

    holdings: List[Dict[str, Any]] = []
    for f in funds_rows:
        fid = f["fund_id"]
        if fund_filter and fid not in fund_filter:
            continue

        all_tx = tx_by_fund.get(fid, [])
        nav_series = nav_by_fund.get(fid, [])

        inferred_opening_shares = _compute_inferred_opening_shares(all_tx)
        has_pre_period_position = inferred_opening_shares > 0.01

        prior_shares = inferred_opening_shares
        period_shares_delta = 0.0

        dca_amount = 0.0
        dca_count = 0
        purchase_amount = 0.0
        purchase_count = 0
        redeem_amount = 0.0
        redeem_count = 0
        transfer_in_amount = 0.0
        transfer_in_count = 0
        transfer_out_amount = 0.0
        transfer_out_count = 0
        dividend_shares = 0.0
        dividend_value = 0.0
        dividend_count = 0
        cash_dividend_amount = 0.0
        total_fee = 0.0
        failed_count = 0
        matched_cat_tx_count = 0
        first_tx_nav: Optional[float] = None
        last_tx_nav: Optional[float] = None

        for tx in all_tx:
            eff_date = tx["effective_date"]
            status = tx["status"]
            cat = tx["trade_category"]
            if tx["nav"] is not None:
                nav_f = float(tx["nav"])
                if first_tx_nav is None:
                    first_tx_nav = nav_f
                last_tx_nav = nav_f

            if eff_date > effective_end:
                continue

            if eff_date < effective_start:
                if status == "成功":
                    prior_shares += float(tx["shares_delta"])
                continue

            # Inside [effective_start, effective_end]
            if not cat_filter or cat in cat_filter:
                if status == "成功" or include_failed:
                    matched_cat_tx_count += 1

            if status != "成功":
                failed_count += 1
                continue

            period_shares_delta += float(tx["shares_delta"])
            total_fee += float(tx["fee"])
            amt = float(tx["amount"])
            sh = float(tx["shares"])

            if cat == "dca":
                dca_amount += amt
                dca_count += 1
            elif cat == "purchase":
                purchase_amount += amt
                purchase_count += 1
            elif cat == "redeem":
                redeem_amount += amt
                redeem_count += 1
            elif cat == "transfer_in":
                transfer_in_amount += amt
                transfer_in_count += 1
            elif cat == "transfer_out":
                transfer_out_amount += amt
                transfer_out_count += 1
            elif cat == "dividend":
                dividend_count += 1
                if sh > 0:
                    dividend_shares += sh
                    dividend_value += amt
                else:
                    cash_dividend_amount += amt
                    dividend_value += amt

        end_shares_raw = prior_shares + period_shares_delta
        holding_shares = max(end_shares_raw, 0.0)

        if matched_cat_tx_count == 0 and holding_shares <= 0.001:
            continue
        if cat_filter and matched_cat_tx_count == 0:
            continue

        start_nav, start_nav_date = _resolve_start_nav(nav_series, effective_start, first_tx_nav)
        end_nav, end_nav_date = _closest_nav_on_or_before(nav_series, effective_end)
        if end_nav is None:
            end_nav = float(f["latest_nav"]) if f["latest_nav"] is not None else last_tx_nav
            end_nav_date = f["latest_nav_date"] or effective_end

        start_mv = round(max(prior_shares, 0.0) * (start_nav or 0.0), 2)
        market_value = round(holding_shares * (end_nav or 0.0), 2)
        total_invested = round(dca_amount + purchase_amount + transfer_in_amount, 2)
        total_outflow = round(redeem_amount + transfer_out_amount, 2)
        net_invested = round(total_invested - total_outflow, 2)
        total_pnl = round(
            market_value + total_outflow + cash_dividend_amount - start_mv - total_invested,
            2,
        )
        denom = start_mv + total_invested
        return_rate = round((total_pnl / denom) * 100, 2) if denom > 0 else None

        holdings.append(
            {
                "fund_id": fid,
                "fund_name": f["fund_name"],
                "holding_shares": round(holding_shares, 2),
                "prior_shares": round(max(prior_shares, 0.0), 2),
                "inferred_opening_shares": round(inferred_opening_shares, 2),
                "start_nav": round(start_nav, 4) if start_nav is not None else None,
                "start_nav_date": start_nav_date,
                "latest_nav": round(end_nav, 4) if end_nav is not None else None,
                "latest_nav_date": end_nav_date,
                "start_market_value": start_mv,
                "market_value": market_value,
                "dca_amount": round(dca_amount, 2),
                "dca_count": dca_count,
                "purchase_amount": round(purchase_amount, 2),
                "purchase_count": purchase_count,
                "redeem_amount": round(redeem_amount, 2),
                "redeem_count": redeem_count,
                "transfer_in_amount": round(transfer_in_amount, 2),
                "transfer_in_count": transfer_in_count,
                "transfer_out_amount": round(transfer_out_amount, 2),
                "transfer_out_count": transfer_out_count,
                "dividend_shares": round(dividend_shares, 2),
                "dividend_value": round(dividend_value, 2),
                "dividend_count": dividend_count,
                "cash_dividend_amount": round(cash_dividend_amount, 2),
                "total_fee": round(total_fee, 2),
                "total_invested": total_invested,
                "net_invested": net_invested,
                "total_pnl": total_pnl,
                "return_rate": return_rate,
                "has_pre_period_position": has_pre_period_position,
                "failed_count": failed_count,
            }
        )

    holdings.sort(key=lambda item: (item["market_value"], item["total_invested"]), reverse=True)

    overview_start_mv = round(sum(h["start_market_value"] for h in holdings), 2)
    overview_mv = round(sum(h["market_value"] for h in holdings), 2)
    overview_dca = round(sum(h["dca_amount"] for h in holdings), 2)
    overview_purchase = round(sum(h["purchase_amount"] for h in holdings), 2)
    overview_redeem = round(sum(h["redeem_amount"] for h in holdings), 2)
    overview_transfer_in = round(sum(h["transfer_in_amount"] for h in holdings), 2)
    overview_transfer_out = round(sum(h["transfer_out_amount"] for h in holdings), 2)
    overview_div_val = round(sum(h["dividend_value"] for h in holdings), 2)
    overview_cash_div = round(sum(h["cash_dividend_amount"] for h in holdings), 2)
    overview_fee = round(sum(h["total_fee"] for h in holdings), 2)
    overview_invested = round(overview_dca + overview_purchase + overview_transfer_in, 2)
    overview_outflow = round(overview_redeem + overview_transfer_out, 2)
    overview_net_invested = round(overview_invested - overview_outflow, 2)
    overview_pnl = round(
        overview_mv + overview_outflow + overview_cash_div - overview_start_mv - overview_invested,
        2,
    )
    overview_denom = overview_start_mv + overview_invested
    overview_return_rate = round((overview_pnl / overview_denom) * 100, 2) if overview_denom > 0 else None

    return {
        "date_bounds": {
            "min_date": min_date,
            "max_date": max_tx_date,
            "latest_nav_date": latest_nav_date,
            "effective_start": effective_start,
            "effective_end": effective_end,
            "total_records": int(bounds_row["total_records"] or 0),
            "unmatched_count": int(bounds_row["unmatched_count"] or 0),
            "last_synced_at": sync_row["value"] if sync_row else None,
        },
        "funds_options": funds_options,
        "overview": {
            "fund_count": len(holdings),
            "holding_fund_count": sum(1 for h in holdings if h["holding_shares"] > 0.01),
            "start_market_value": overview_start_mv,
            "market_value": overview_mv,
            "dca_amount": overview_dca,
            "dca_count": sum(h["dca_count"] for h in holdings),
            "purchase_amount": overview_purchase,
            "purchase_count": sum(h["purchase_count"] for h in holdings),
            "redeem_amount": overview_redeem,
            "redeem_count": sum(h["redeem_count"] for h in holdings),
            "transfer_in_amount": overview_transfer_in,
            "transfer_in_count": sum(h["transfer_in_count"] for h in holdings),
            "transfer_out_amount": overview_transfer_out,
            "transfer_out_count": sum(h["transfer_out_count"] for h in holdings),
            "dividend_value": overview_div_val,
            "dividend_count": sum(h["dividend_count"] for h in holdings),
            "total_fee": overview_fee,
            "total_invested": overview_invested,
            "net_invested": overview_net_invested,
            "total_pnl": overview_pnl,
            "return_rate": overview_return_rate,
        },
        "holdings": holdings,
    }


def get_ledger_transactions(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    fund_id: Optional[str] = None,
    categories_param: Optional[str] = None,
    status: str = "all",
    keyword: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
    db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(200, page_size))
    where_clauses: List[str] = []
    params: List[Any] = []

    if start_date:
        where_clauses.append("t.effective_date >= ?")
        params.append(start_date)
    if end_date:
        where_clauses.append("t.effective_date <= ?")
        params.append(end_date)
    if fund_id:
        fids = _parse_csv_param(fund_id)
        if len(fids) == 1:
            where_clauses.append("t.fund_id = ?")
            params.append(fids[0])
        elif fids:
            placeholders = ",".join("?" for _ in fids)
            where_clauses.append(f"t.fund_id IN ({placeholders})")
            params.extend(fids)

    cats = _parse_csv_param(categories_param)
    if cats:
        placeholders = ",".join("?" for _ in cats)
        where_clauses.append(f"t.trade_category IN ({placeholders})")
        params.extend(cats)

    if status and status != "all":
        where_clauses.append("t.status = ?")
        params.append(status)

    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        where_clauses.append(
            "(LOWER(t.raw_fund_name) LIKE LOWER(?) OR LOWER(COALESCE(f.fund_name, '')) LIKE LOWER(?) OR LOWER(COALESCE(t.fund_id, '')) LIKE LOWER(?) OR LOWER(t.contract_no) LIKE LOWER(?))"
        )
        params.extend([kw, kw, kw, kw])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    with get_connection(db_path) as conn:
        total = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM fund_transactions t
            LEFT JOIN funds f ON f.fund_id = t.fund_id
            {where_sql}
            """,
            params,
        ).fetchone()[0]

        offset = (page - 1) * page_size
        rows = conn.execute(
            f"""
            SELECT
                t.*,
                COALESCE(f.fund_name, t.raw_fund_name) AS canonical_fund_name
            FROM fund_transactions t
            LEFT JOIN funds f ON f.fund_id = t.fund_id
            {where_sql}
            ORDER BY t.effective_date DESC, t.confirm_date DESC, t.record_uid DESC
            LIMIT ? OFFSET ?
            """,
            [*params, page_size, offset],
        ).fetchall()

    return {
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
        "items": [dict(r) for r in rows],
    }


def get_fund_chart_data(
    fund_id: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    db_path: Optional[str | Path] = None,
) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        fund_row = conn.execute(
            "SELECT * FROM funds WHERE fund_id = ?",
            (fund_id,),
        ).fetchone()
        if fund_row is None:
            return None

        nav_rows = conn.execute(
            "SELECT nav_date, unit_nav FROM fund_nav_cache WHERE fund_id = ? ORDER BY nav_date ASC",
            (fund_id,),
        ).fetchall()
        tx_rows = conn.execute(
            """
            SELECT *
            FROM fund_transactions
            WHERE fund_id = ? AND status = '成功'
            ORDER BY effective_date ASC, confirm_date ASC, record_uid ASC
            """,
            (fund_id,),
        ).fetchall()

    all_nav_map = {r["nav_date"]: float(r["unit_nav"]) for r in nav_rows}
    tx_dates = [r["effective_date"] for r in tx_rows if r["effective_date"]]
    min_date = start_date or (min(tx_dates) if tx_dates else (min(all_nav_map.keys()) if all_nav_map else "2026-01-01"))
    max_date = end_date or max(
        max(tx_dates) if tx_dates else "",
        fund_row["latest_nav_date"] or "",
        max(all_nav_map.keys()) if all_nav_map else "",
    )

    date_set = {d for d in all_nav_map if min_date <= d <= max_date}
    for r in tx_rows:
        d = r["effective_date"]
        if min_date <= d <= max_date:
            date_set.add(d)
            if d not in all_nav_map and r["nav"] is not None:
                all_nav_map[d] = float(r["nav"])

    dates = sorted(date_set)

    # Running cumulative shares across all history (seeded with inferred pre-period position)
    inferred_opening_shares = _compute_inferred_opening_shares(tx_rows)
    has_pre_period_position = inferred_opening_shares > 0.01
    running_shares = inferred_opening_shares
    delta_by_date: Dict[str, float] = defaultdict(float)
    for r in tx_rows:
        d = r["effective_date"]
        sd = float(r["shares_delta"])
        if d < min_date:
            running_shares += sd
        elif d <= max_date:
            delta_by_date[d] += sd

    nav_series: List[Optional[float]] = []
    cum_shares_series: List[float] = []
    last_nav: Optional[float] = None
    cur_shares = running_shares
    for d in dates:
        if d in all_nav_map:
            last_nav = all_nav_map[d]
        nav_series.append(round(last_nav, 4) if last_nav is not None else None)
        cur_shares += delta_by_date.get(d, 0.0)
        cum_shares_series.append(round(max(cur_shares, 0.0), 2))

    nav_by_chart_date = {d: nav_series[i] for i, d in enumerate(dates)}

    # Group events by (date, category) so same-day multiple trades don't overlap invisibly
    grouped: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in tx_rows:
        d = r["effective_date"]
        cat = r["trade_category"]
        if not (min_date <= d <= max_date) or cat not in ("dca", "purchase", "redeem", "dividend", "transfer_in", "transfer_out"):
            continue
        key = (d, cat)
        if key not in grouped:
            plot_nav = nav_by_chart_date.get(d)
            if plot_nav is None and r["nav"] is not None:
                plot_nav = float(r["nav"])
            grouped[key] = {
                "date": d,
                "nav": plot_nav,
                "amount": 0.0,
                "shares": 0.0,
                "fee": 0.0,
                "count": 0,
            }
        g = grouped[key]
        g["amount"] = round(g["amount"] + float(r["amount"]), 2)
        g["shares"] = round(g["shares"] + float(r["shares"]), 2)
        g["fee"] = round(g["fee"] + float(r["fee"]), 2)
        g["count"] += 1

    events: Dict[str, List[Dict[str, Any]]] = {
        "dca": [],
        "purchase": [],
        "redeem": [],
        "dividend": [],
        "transfer_in": [],
        "transfer_out": [],
    }
    for (_, cat), item in sorted(grouped.items()):
        if item["nav"] is not None:
            events[cat].append(item)

    return {
        "fund_id": fund_row["fund_id"],
        "fund_name": fund_row["fund_name"],
        "latest_nav": fund_row["latest_nav"],
        "latest_nav_date": fund_row["latest_nav_date"],
        "has_pre_period_position": has_pre_period_position,
        "dates": dates,
        "nav_series": nav_series,
        "cum_shares_series": cum_shares_series,
        "events": events,
    }


def get_portfolio_chart_data(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    fund_ids_param: Optional[str] = None,
    categories_param: Optional[str] = None,
    include_failed: bool = False,
    db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Build daily aggregate market value, net capital, PnL, and return-rate series."""
    fund_filter = set(_parse_csv_param(fund_ids_param))
    cat_filter = set(_parse_csv_param(categories_param))

    with get_connection(db_path) as conn:
        bounds_row = conn.execute(
            """
            SELECT
                MIN(CASE WHEN LENGTH(effective_date) = 10 AND effective_date LIKE '20__-__-__' THEN effective_date END) AS min_date,
                MAX(CASE WHEN LENGTH(effective_date) = 10 AND effective_date LIKE '20__-__-__' THEN effective_date END) AS max_date
            FROM fund_transactions
            """
        ).fetchone()
        latest_nav_row = conn.execute(
            "SELECT MAX(latest_nav_date) AS latest_nav_date FROM funds"
        ).fetchone()
        funds_rows = conn.execute(
            """
            SELECT fund_id, fund_name, latest_nav, latest_nav_date
            FROM funds
            ORDER BY fund_id ASC
            """
        ).fetchall()
        nav_by_fund: Dict[str, List[Tuple[str, float]]] = defaultdict(list)
        for r in conn.execute(
            "SELECT fund_id, nav_date, unit_nav FROM fund_nav_cache ORDER BY fund_id, nav_date"
        ).fetchall():
            nav_by_fund[r["fund_id"]].append((r["nav_date"], float(r["unit_nav"])))
        tx_rows = conn.execute(
            """
            SELECT *
            FROM fund_transactions
            WHERE fund_id IS NOT NULL
            ORDER BY effective_date ASC, confirm_date ASC, record_uid ASC
            """
        ).fetchall()

    tx_by_fund: Dict[str, List[Any]] = defaultdict(list)
    for r in tx_rows:
        tx_by_fund[r["fund_id"]].append(r)

    min_date = bounds_row["min_date"] or ""
    max_tx_date = bounds_row["max_date"] or ""
    latest_nav_date = (latest_nav_row["latest_nav_date"] if latest_nav_row else None) or ""
    effective_start = start_date or min_date or "2026-01-01"
    effective_end = end_date or max(max_tx_date, latest_nav_date) or "2026-12-31"

    included_funds: List[Dict[str, Any]] = []
    date_set: set[str] = set()
    any_pre_period = False

    for f in funds_rows:
        fid = f["fund_id"]
        if fund_filter and fid not in fund_filter:
            continue

        all_tx = tx_by_fund.get(fid, [])
        nav_series = nav_by_fund.get(fid, [])
        inferred_opening = _compute_inferred_opening_shares(all_tx)
        prior_shares = inferred_opening
        period_shares_delta = 0.0
        matched_cat_tx_count = 0
        first_tx_nav: Optional[float] = None
        last_tx_nav: Optional[float] = None

        for tx in all_tx:
            eff_date = tx["effective_date"]
            status = tx["status"]
            cat = tx["trade_category"]
            if tx["nav"] is not None:
                nav_f = float(tx["nav"])
                if first_tx_nav is None:
                    first_tx_nav = nav_f
                last_tx_nav = nav_f
            if eff_date > effective_end:
                continue
            if eff_date < effective_start:
                if status == "成功":
                    prior_shares += float(tx["shares_delta"])
                continue
            if not cat_filter or cat in cat_filter:
                if status == "成功" or include_failed:
                    matched_cat_tx_count += 1
            if status == "成功":
                period_shares_delta += float(tx["shares_delta"])

        holding_shares = max(prior_shares + period_shares_delta, 0.0)
        if matched_cat_tx_count == 0 and holding_shares <= 0.001:
            continue
        if cat_filter and matched_cat_tx_count == 0:
            continue

        if inferred_opening > 0.01:
            any_pre_period = True

        for dt, _ in nav_series:
            if effective_start <= dt <= effective_end:
                date_set.add(dt)
        for tx in all_tx:
            eff_date = tx["effective_date"]
            if tx["status"] == "成功" and effective_start <= eff_date <= effective_end:
                date_set.add(eff_date)

        included_funds.append(
            {
                "fund_id": fid,
                "latest_nav": f["latest_nav"],
                "all_tx": all_tx,
                "nav_series": nav_series,
                "prior_shares": max(prior_shares, 0.0),
                "first_tx_nav": first_tx_nav,
                "last_tx_nav": last_tx_nav,
            }
        )

    if date_set and effective_start <= effective_end:
        date_set.add(effective_end)
    dates = sorted(date_set)

    if not dates or not included_funds:
        return {
            "effective_start": effective_start,
            "effective_end": effective_end,
            "fund_count": len(included_funds),
            "has_pre_period_position": any_pre_period,
            "start_market_value": 0.0,
            "dates": [],
            "market_value_series": [],
            "capital_series": [],
            "cum_pnl_series": [],
            "return_rate_series": [],
            "daily_flows": {},
        }

    n_days = len(dates)
    daily_mv = [0.0] * n_days
    daily_inflow = [0.0] * n_days
    daily_outflow = [0.0] * n_days
    daily_cash_div = [0.0] * n_days
    daily_div_val = [0.0] * n_days
    daily_inflow_cnt = [0] * n_days
    daily_outflow_cnt = [0] * n_days
    daily_div_cnt = [0] * n_days

    total_start_mv = 0.0

    for item in included_funds:
        nav_series = item["nav_series"]
        fund_nav_map = {dt: nav for dt, nav in nav_series}
        for tx in item["all_tx"]:
            d = tx["effective_date"]
            if tx["status"] == "成功" and d not in fund_nav_map and tx["nav"] is not None:
                fund_nav_map[d] = float(tx["nav"])

        start_nav, _ = _resolve_start_nav(nav_series, effective_start, item["first_tx_nav"])
        cur_nav = (
            start_nav
            if start_nav is not None
            else (float(item["latest_nav"]) if item["latest_nav"] is not None else (item["last_tx_nav"] or 0.0))
        )
        cur_shares = item["prior_shares"]
        total_start_mv += round(cur_shares * cur_nav, 2)

        tx_by_day: Dict[str, List[Any]] = defaultdict(list)
        for tx in item["all_tx"]:
            eff_date = tx["effective_date"]
            if tx["status"] == "成功" and effective_start <= eff_date <= effective_end:
                tx_by_day[eff_date].append(tx)

        for i, d in enumerate(dates):
            if d in fund_nav_map:
                cur_nav = fund_nav_map[d]
            for tx in tx_by_day.get(d, ()):
                cur_shares += float(tx["shares_delta"])
                cat = tx["trade_category"]
                amt = float(tx["amount"])
                sh = float(tx["shares"])
                if cat in ("dca", "purchase", "transfer_in"):
                    daily_inflow[i] += amt
                    daily_inflow_cnt[i] += 1
                elif cat in ("redeem", "transfer_out"):
                    daily_outflow[i] += amt
                    daily_outflow_cnt[i] += 1
                elif cat == "dividend":
                    daily_div_val[i] += amt
                    daily_div_cnt[i] += 1
                    if sh <= 0:
                        daily_cash_div[i] += amt
            daily_mv[i] += max(cur_shares, 0.0) * cur_nav

    total_start_mv = round(total_start_mv, 2)
    market_value_series: List[float] = []
    capital_series: List[float] = []
    cum_pnl_series: List[float] = []
    return_rate_series: List[float] = []
    daily_flows: Dict[str, Dict[str, Any]] = {}

    cum_invested = 0.0
    cum_outflow = 0.0
    cum_cash_div = 0.0

    for i, d in enumerate(dates):
        cum_invested += daily_inflow[i]
        cum_outflow += daily_outflow[i]
        cum_cash_div += daily_cash_div[i]
        mv = round(daily_mv[i], 2)
        capital = round(total_start_mv + cum_invested - cum_outflow, 2)
        pnl = round(mv + cum_outflow + cum_cash_div - total_start_mv - cum_invested, 2)
        denom = total_start_mv + cum_invested
        ret = round((pnl / denom) * 100, 2) if denom > 0 else 0.0

        market_value_series.append(mv)
        capital_series.append(capital)
        cum_pnl_series.append(pnl)
        return_rate_series.append(ret)

        if daily_inflow_cnt[i] or daily_outflow_cnt[i] or daily_div_cnt[i]:
            daily_flows[d] = {
                "inflow": round(daily_inflow[i], 2),
                "inflow_count": daily_inflow_cnt[i],
                "outflow": round(daily_outflow[i], 2),
                "outflow_count": daily_outflow_cnt[i],
                "dividend": round(daily_div_val[i], 2),
                "dividend_count": daily_div_cnt[i],
            }

    return {
        "effective_start": effective_start,
        "effective_end": effective_end,
        "fund_count": len(included_funds),
        "has_pre_period_position": any_pre_period,
        "start_market_value": total_start_mv,
        "dates": dates,
        "market_value_series": market_value_series,
        "capital_series": capital_series,
        "cum_pnl_series": cum_pnl_series,
        "return_rate_series": return_rate_series,
        "daily_flows": daily_flows,
    }


def _compute_series_metrics(
    dates: List[str],
    twr_values: List[float],
    active_daily_returns: List[float],
) -> Dict[str, Any]:
    """Compute return ratio, annualized Sharpe, and max drawdown with peak-to-trough days."""
    if len(twr_values) < 2 or not twr_values[0]:
        return {
            "return_ratio": None,
            "sharpe": None,
            "max_drawdown": None,
            "max_drawdown_days": None,
            "max_drawdown_start_date": None,
            "max_drawdown_end_date": None,
        }

    return_ratio = twr_values[-1] / twr_values[0] - 1.0

    sharpe: Optional[float] = None
    if active_daily_returns:
        n = len(active_daily_returns)
        mean = sum(active_daily_returns) / n
        variance = sum((r - mean) ** 2 for r in active_daily_returns) / n
        std = math.sqrt(variance)
        if std > 0:
            sharpe = (mean / std) * math.sqrt(252)

    peak = twr_values[0]
    peak_date = dates[0]
    max_drawdown = 0.0
    mdd_start: Optional[str] = None
    mdd_end: Optional[str] = None

    for d, val in zip(dates, twr_values):
        if val > peak:
            peak = val
            peak_date = d
            continue
        dd = (val - peak) / peak if peak else 0.0
        if dd < max_drawdown:
            max_drawdown = dd
            mdd_start = peak_date
            mdd_end = d

    mdd_days = 0
    if mdd_start and mdd_end:
        mdd_days = max(
            0,
            (datetime.date.fromisoformat(mdd_end) - datetime.date.fromisoformat(mdd_start)).days,
        )

    return {
        "return_ratio": round(return_ratio, 6),
        "sharpe": round(sharpe, 6) if sharpe is not None else None,
        "max_drawdown": round(max_drawdown, 6),
        "max_drawdown_days": mdd_days,
        "max_drawdown_start_date": mdd_start,
        "max_drawdown_end_date": mdd_end,
    }


def _resolve_start_nav_pair(
    nav_series: List[Tuple[str, float, Optional[float]]],
    target_date: str,
    fallback_tx_nav: Optional[float] = None,
) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    """Resolve period-start (unit_nav, acc_nav, nav_date) on-or-before target_date."""
    best_unit: Optional[float] = None
    best_acc: Optional[float] = None
    best_date: Optional[str] = None
    for dt, unit_nav, acc_nav in nav_series:
        if dt <= target_date:
            best_unit = unit_nav
            best_acc = acc_nav if acc_nav is not None else unit_nav
            best_date = dt
        else:
            break
    if best_unit is not None:
        return best_unit, best_acc, best_date
    if nav_series:
        dt, unit_nav, acc_nav = nav_series[0]
        return unit_nav, (acc_nav if acc_nav is not None else unit_nav), dt
    if fallback_tx_nav is not None:
        return fallback_tx_nav, fallback_tx_nav, None
    return None, None, None


def get_holdings_insights(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    fund_ids_param: Optional[str] = None,
    db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Compute dynamic-holdings TWR portfolio & per-fund metrics from transaction ledger."""
    fund_filter = set(_parse_csv_param(fund_ids_param))

    with get_connection(db_path) as conn:
        bounds_row = conn.execute(
            """
            SELECT
                MIN(CASE WHEN LENGTH(effective_date) = 10 AND effective_date LIKE '20__-__-__' THEN effective_date END) AS min_date,
                MAX(CASE WHEN LENGTH(effective_date) = 10 AND effective_date LIKE '20__-__-__' THEN effective_date END) AS max_date
            FROM fund_transactions
            """
        ).fetchone()
        latest_nav_row = conn.execute(
            "SELECT MAX(latest_nav_date) AS latest_nav_date FROM funds"
        ).fetchone()
        sync_row = conn.execute(
            "SELECT value FROM sync_metadata WHERE key = 'last_synced_at'"
        ).fetchone()
        funds_rows = conn.execute(
            """
            SELECT fund_id, fund_name, latest_nav, latest_acc_nav, latest_nav_date
            FROM funds
            ORDER BY fund_id ASC
            """
        ).fetchall()
        nav_by_fund: Dict[str, List[Tuple[str, float, Optional[float]]]] = defaultdict(list)
        for r in conn.execute(
            "SELECT fund_id, nav_date, unit_nav, acc_nav FROM fund_nav_cache ORDER BY fund_id, nav_date"
        ).fetchall():
            nav_by_fund[r["fund_id"]].append(
                (
                    r["nav_date"],
                    float(r["unit_nav"]),
                    float(r["acc_nav"]) if r["acc_nav"] is not None else None,
                )
            )
        tx_rows = conn.execute(
            """
            SELECT *
            FROM fund_transactions
            WHERE fund_id IS NOT NULL AND status = '成功'
            ORDER BY effective_date ASC, confirm_date ASC, record_uid ASC
            """
        ).fetchall()

    tx_by_fund: Dict[str, List[Any]] = defaultdict(list)
    for r in tx_rows:
        tx_by_fund[r["fund_id"]].append(r)

    min_date = bounds_row["min_date"] or ""
    max_tx_date = bounds_row["max_date"] or ""
    latest_nav_date = (latest_nav_row["latest_nav_date"] if latest_nav_row else None) or ""
    last_synced_at = sync_row["value"] if sync_row else None

    effective_start = start_date or min_date or "2026-01-01"
    effective_end = end_date or max(max_tx_date, latest_nav_date) or "2026-12-31"
    if effective_start > effective_end:
        effective_start, effective_end = effective_end, effective_start

    def _empty_result() -> Dict[str, Any]:
        empty_metrics = _compute_series_metrics([], [], [])
        return {
            "date_bounds": {
                "min_date": min_date,
                "max_date": max_tx_date,
                "latest_nav_date": latest_nav_date,
                "effective_start": effective_start,
                "effective_end": effective_end,
                "last_synced_at": last_synced_at,
            },
            "summary": {
                "fund_count": 0,
                "current_holding_count": 0,
                "total_amount": 0.0,
                "start_market_value": 0.0,
                "total_invested": 0.0,
                "total_outflow": 0.0,
                "cash_dividend": 0.0,
                "period_pnl": 0.0,
            },
            "portfolio": {
                "start_date": effective_start,
                "end_date": effective_end,
                "actual_start_date": None,
                "actual_end_date": None,
                "data": [],
                "metrics_ljjz": empty_metrics,
                "metrics_dwjz": dict(empty_metrics),
            },
            "funds": [],
        }

    active_funds: List[Dict[str, Any]] = []
    date_set: set[str] = set()

    for f in funds_rows:
        fid = f["fund_id"]
        if fund_filter and fid not in fund_filter:
            continue

        all_tx = tx_by_fund.get(fid, [])
        nav_series = nav_by_fund.get(fid, [])
        inferred_opening = _compute_inferred_opening_shares(all_tx)
        prior_shares = inferred_opening
        period_tx_count = 0
        first_tx_nav: Optional[float] = None
        last_tx_nav: Optional[float] = None

        for tx in all_tx:
            eff_date = tx["effective_date"]
            if tx["nav"] is not None:
                nav_f = float(tx["nav"])
                if first_tx_nav is None:
                    first_tx_nav = nav_f
                last_tx_nav = nav_f
            if eff_date > effective_end:
                continue
            if eff_date < effective_start:
                prior_shares += float(tx["shares_delta"])
                continue
            period_tx_count += 1

        prior_shares_pos = max(prior_shares, 0.0)
        if prior_shares_pos <= 0.01 and period_tx_count == 0:
            continue

        for dt, _, _ in nav_series:
            if effective_start <= dt <= effective_end:
                date_set.add(dt)
        for tx in all_tx:
            eff_date = tx["effective_date"]
            if effective_start <= eff_date <= effective_end:
                date_set.add(eff_date)

        active_funds.append(
            {
                "fund_id": fid,
                "fund_name": f["fund_name"],
                "latest_nav": f["latest_nav"],
                "latest_acc_nav": f["latest_acc_nav"],
                "latest_nav_date": f["latest_nav_date"],
                "all_tx": all_tx,
                "nav_series": nav_series,
                "prior_shares": prior_shares_pos,
                "has_pre_period_position": inferred_opening > 0.01,
                "first_tx_nav": first_tx_nav,
                "last_tx_nav": last_tx_nav,
            }
        )

    dates = sorted(date_set)
    if not dates or not active_funds:
        return _empty_result()

    n_days = len(dates)
    port_prev_mv = [0.0] * n_days
    port_dwjz_pnl = [0.0] * n_days
    port_ljjz_pnl = [0.0] * n_days
    port_eod_mv = [0.0] * n_days
    port_holding_count = [0] * n_days

    fund_results: List[Dict[str, Any]] = []
    total_start_mv = 0.0
    total_invested = 0.0
    total_outflow = 0.0
    total_cash_div = 0.0

    for item in active_funds:
        nav_series = item["nav_series"]
        nav_map: Dict[str, Tuple[float, Optional[float]]] = {
            dt: (u_nav, a_nav) for dt, u_nav, a_nav in nav_series
        }
        tx_by_day: Dict[str, List[Any]] = defaultdict(list)
        for tx in item["all_tx"]:
            eff_date = tx["effective_date"]
            if effective_start <= eff_date <= effective_end:
                tx_by_day[eff_date].append(tx)

        start_unit, start_acc, _ = _resolve_start_nav_pair(
            nav_series, effective_start, item["first_tx_nav"]
        )
        if start_unit is None:
            start_unit = (
                float(item["latest_nav"])
                if item["latest_nav"] is not None
                else (item["last_tx_nav"] or 0.0)
            )
        if start_acc is None:
            start_acc = (
                float(item["latest_acc_nav"])
                if item["latest_acc_nav"] is not None
                else start_unit
            )

        cur_unit_nav = start_unit
        cur_acc_nav = start_acc
        cur_shares = item["prior_shares"]
        start_mv = round(cur_shares * cur_unit_nav, 2)
        total_start_mv += start_mv

        f_dates_ljjz: List[str] = []
        f_vals_ljjz: List[float] = []
        f_rets_ljjz: List[float] = []
        f_dates_dwjz: List[str] = []
        f_vals_dwjz: List[float] = []
        f_rets_dwjz: List[float] = []
        f_twr_ljjz = 1.0
        f_twr_dwjz = 1.0
        f_started = False
        f_held_days = 0
        f_inflow = 0.0
        f_outflow = 0.0
        f_cash_div = 0.0
        last_nav_date: Optional[str] = None
        for dt, _, _ in nav_series:
            if dt <= effective_end:
                last_nav_date = dt
            else:
                break

        for i, d in enumerate(dates):
            prev_shares = max(cur_shares, 0.0)
            prev_unit_nav = cur_unit_nav
            prev_acc_nav = cur_acc_nav

            if d in nav_map:
                u_nav, a_nav = nav_map[d]
                cur_unit_nav = u_nav
                if a_nav is not None:
                    cur_acc_nav = a_nav
                else:
                    cur_acc_nav = prev_acc_nav + (cur_unit_nav - prev_unit_nav)
            else:
                day_txs = tx_by_day.get(d, ())
                tx_nav = next(
                    (float(t["nav"]) for t in day_txs if t["nav"] is not None),
                    None,
                )
                if tx_nav is not None and prev_unit_nav > 0:
                    cur_acc_nav = prev_acc_nav + (tx_nav - prev_unit_nav)
                    cur_unit_nav = tx_nav

            if i > 0 and prev_shares > 1e-6 and prev_unit_nav > 0:
                w = prev_shares * prev_unit_nav
                pnl_dwjz = prev_shares * (cur_unit_nav - prev_unit_nav)
                pnl_ljjz = prev_shares * (cur_acc_nav - prev_acc_nav)
                port_prev_mv[i] += w
                port_dwjz_pnl[i] += pnl_dwjz
                port_ljjz_pnl[i] += pnl_ljjz

                f_r_dwjz = (cur_unit_nav - prev_unit_nav) / prev_unit_nav
                f_r_ljjz = (cur_acc_nav - prev_acc_nav) / prev_unit_nav
                if not f_started:
                    f_dates_dwjz.append(dates[i - 1])
                    f_vals_dwjz.append(1.0)
                    f_dates_ljjz.append(dates[i - 1])
                    f_vals_ljjz.append(1.0)
                    f_started = True
                f_twr_dwjz *= 1.0 + f_r_dwjz
                f_twr_ljjz *= 1.0 + f_r_ljjz
                f_dates_dwjz.append(d)
                f_vals_dwjz.append(f_twr_dwjz)
                f_rets_dwjz.append(f_r_dwjz)
                f_dates_ljjz.append(d)
                f_vals_ljjz.append(f_twr_ljjz)
                f_rets_ljjz.append(f_r_ljjz)

            for tx in tx_by_day.get(d, ()):
                cur_shares += float(tx["shares_delta"])
                cat = tx["trade_category"]
                amt = float(tx["amount"])
                sh = float(tx["shares"])
                if cat in ("dca", "purchase", "transfer_in"):
                    f_inflow += amt
                elif cat in ("redeem", "transfer_out"):
                    f_outflow += amt
                elif cat == "dividend" and sh <= 0:
                    f_cash_div += amt

            eod_shares = max(cur_shares, 0.0)
            port_eod_mv[i] += eod_shares * cur_unit_nav
            if eod_shares > 0.01:
                port_holding_count[i] += 1
                f_held_days += 1

        end_shares = max(cur_shares, 0.0)
        end_amount = round(end_shares * cur_unit_nav, 2)
        is_current_holding = end_shares > 0.01
        period_pnl = round(end_amount + f_outflow + f_cash_div - start_mv - f_inflow, 2)
        total_invested += f_inflow
        total_outflow += f_outflow
        total_cash_div += f_cash_div

        fund_results.append(
            {
                "code": item["fund_id"],
                "name": item["fund_name"],
                "shares": round(end_shares, 2),
                "start_shares": round(item["prior_shares"], 2),
                "is_current_holding": is_current_holding,
                "nav": round(cur_unit_nav, 4) if cur_unit_nav > 0 else None,
                "nav_date": last_nav_date or item["latest_nav_date"] or effective_end,
                "amount": end_amount,
                "weight": 0.0,
                "held_days": f_held_days,
                "period_pnl": period_pnl,
                "has_pre_period_position": item["has_pre_period_position"],
                "metrics_ljjz": _compute_series_metrics(f_dates_ljjz, f_vals_ljjz, f_rets_ljjz),
                "metrics_dwjz": _compute_series_metrics(f_dates_dwjz, f_vals_dwjz, f_rets_dwjz),
            }
        )

    i0 = next((idx for idx, mv in enumerate(port_eod_mv) if mv > 0.01), None)
    if i0 is None:
        return _empty_result()

    twr_ljjz = 1.0
    twr_dwjz = 1.0
    p_dates: List[str] = [dates[i0]]
    p_vals_ljjz: List[float] = [1.0]
    p_vals_dwjz: List[float] = [1.0]
    p_active_ljjz: List[float] = []
    p_active_dwjz: List[float] = []
    series_points: List[Dict[str, Any]] = [
        {
            "date": dates[i0],
            "total_value": round(port_eod_mv[i0], 2),
            "normalized_value": 1.0,
            "normalized_total_value": 1.0,
            "daily_return_ljjz": 0.0,
            "daily_return_dwjz": 0.0,
            "holding_count": port_holding_count[i0],
        }
    ]

    for i in range(i0 + 1, n_days):
        if port_prev_mv[i] > 0.01:
            r_ljjz = port_ljjz_pnl[i] / port_prev_mv[i]
            r_dwjz = port_dwjz_pnl[i] / port_prev_mv[i]
            twr_ljjz *= 1.0 + r_ljjz
            twr_dwjz *= 1.0 + r_dwjz
            p_active_ljjz.append(r_ljjz)
            p_active_dwjz.append(r_dwjz)
        else:
            r_ljjz = 0.0
            r_dwjz = 0.0

        p_dates.append(dates[i])
        p_vals_ljjz.append(twr_ljjz)
        p_vals_dwjz.append(twr_dwjz)
        series_points.append(
            {
                "date": dates[i],
                "total_value": round(port_eod_mv[i], 2),
                "normalized_value": round(twr_ljjz, 6),
                "normalized_total_value": round(twr_dwjz, 6),
                "daily_return_ljjz": round(r_ljjz, 6),
                "daily_return_dwjz": round(r_dwjz, 6),
                "holding_count": port_holding_count[i],
            }
        )

    total_amount = round(sum(f["amount"] for f in fund_results), 2)
    for f in fund_results:
        f["weight"] = round((f["amount"] / total_amount) * 100, 2) if total_amount > 0 else 0.0

    fund_results.sort(key=lambda item: (item["amount"], item["period_pnl"]), reverse=True)

    total_start_mv = round(total_start_mv, 2)
    total_invested = round(total_invested, 2)
    total_outflow = round(total_outflow, 2)
    total_cash_div = round(total_cash_div, 2)
    period_pnl = round(total_amount + total_outflow + total_cash_div - total_start_mv - total_invested, 2)

    return {
        "date_bounds": {
            "min_date": min_date,
            "max_date": max_tx_date,
            "latest_nav_date": latest_nav_date,
            "effective_start": effective_start,
            "effective_end": effective_end,
            "last_synced_at": last_synced_at,
        },
        "summary": {
            "fund_count": len(fund_results),
            "current_holding_count": sum(1 for f in fund_results if f["is_current_holding"]),
            "total_amount": total_amount,
            "start_market_value": total_start_mv,
            "total_invested": total_invested,
            "total_outflow": total_outflow,
            "cash_dividend": total_cash_div,
            "period_pnl": period_pnl,
        },
        "portfolio": {
            "start_date": effective_start,
            "end_date": effective_end,
            "actual_start_date": p_dates[0],
            "actual_end_date": p_dates[-1],
            "data": series_points,
            "metrics_ljjz": _compute_series_metrics(p_dates, p_vals_ljjz, p_active_ljjz),
            "metrics_dwjz": _compute_series_metrics(p_dates, p_vals_dwjz, p_active_dwjz),
        },
        "funds": fund_results,
    }


def get_ledger_positions_as_of(
    as_of_date: Optional[str] = None,
    db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Return holding (fund_id, fund_name, shares) as of a specific date (inclusive)."""
    if as_of_date is not None:
        try:
            datetime.date.fromisoformat(as_of_date)
        except ValueError as exc:
            raise ValueError("Invalid date format, expected YYYY-MM-DD") from exc

    with get_connection(db_path) as conn:
        bounds_row = conn.execute(
            """
            SELECT
                MIN(CASE WHEN LENGTH(effective_date) = 10 AND effective_date LIKE '20__-__-__' THEN effective_date END) AS min_date,
                MAX(CASE WHEN LENGTH(effective_date) = 10 AND effective_date LIKE '20__-__-__' THEN effective_date END) AS max_date
            FROM fund_transactions
            """
        ).fetchone()
        min_date = bounds_row["min_date"] or ""
        max_date = bounds_row["max_date"] or ""
        effective_date_bound = as_of_date or max_date or datetime.date.today().isoformat()
        source = "sqlite" if is_sqlite_mode(db_path) else "g002_pg"

        if not min_date or effective_date_bound < min_date:
            return {
                "source": source,
                "date": effective_date_bound,
                "min_date": min_date,
                "max_date": max_date,
                "count": 0,
                "items": [],
            }

        funds_rows = conn.execute(
            "SELECT fund_id, fund_name FROM funds ORDER BY fund_id ASC"
        ).fetchall()
        tx_rows = conn.execute(
            """
            SELECT fund_id, effective_date, status, shares_delta
            FROM fund_transactions
            WHERE fund_id IS NOT NULL
            ORDER BY effective_date ASC, confirm_date ASC, record_uid ASC
            """
        ).fetchall()

    tx_by_fund: Dict[str, List[Any]] = defaultdict(list)
    for row in tx_rows:
        tx_by_fund[row["fund_id"]].append(row)

    items: List[Dict[str, Any]] = []
    for fund_row in funds_rows:
        fid = fund_row["fund_id"]
        all_tx = tx_by_fund.get(fid, [])
        if not all_tx:
            continue
        tx_up_to_date = [
            tx for tx in all_tx
            if tx["status"] == "成功" and tx["effective_date"] <= effective_date_bound
        ]
        if not tx_up_to_date:
            continue
        opening = _compute_inferred_opening_shares(tx_up_to_date)
        delta = sum(float(tx["shares_delta"]) for tx in tx_up_to_date)
        holding_shares = max(opening + delta, 0.0)
        if holding_shares <= 0.001:
            continue
        rounded_shares = round(holding_shares, 2)
        if rounded_shares <= 0:
            continue
        items.append(
            {
                "fund_id": fid,
                "fund_name": fund_row["fund_name"],
                "shares": rounded_shares,
            }
        )

    return {
        "source": source,
        "date": effective_date_bound,
        "min_date": min_date,
        "max_date": max_date,
        "count": len(items),
        "items": items,
    }
