"""Analytics, holdings, PnL, and chart-series queries for the SQLite fund ledger."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from services.ledger_db import get_connection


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
                MIN(effective_date) AS min_date,
                MAX(effective_date) AS max_date,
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
            GROUP BY f.fund_id
            ORDER BY tx_count DESC, f.fund_id ASC
            """
        ).fetchall()

        funds_options = [
            {
                "fund_id": r["fund_id"],
                "fund_name": r["fund_name"],
                "tx_count": r["tx_count"],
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

        prior_shares = 0.0
        period_shares_delta = 0.0
        running_shares = 0.0
        has_pre_period_position = False

        dca_amount = 0.0
        dca_count = 0
        purchase_amount = 0.0
        purchase_count = 0
        redeem_amount = 0.0
        redeem_count = 0
        dividend_shares = 0.0
        dividend_value = 0.0
        dividend_count = 0
        cash_dividend_amount = 0.0
        total_fee = 0.0
        failed_count = 0
        matched_cat_tx_count = 0
        last_tx_nav: Optional[float] = None

        for tx in all_tx:
            eff_date = tx["effective_date"]
            status = tx["status"]
            cat = tx["trade_category"]
            if tx["nav"] is not None:
                last_tx_nav = float(tx["nav"])

            if eff_date > effective_end:
                continue

            if status == "成功":
                running_shares += float(tx["shares_delta"])
                if running_shares < -0.01:
                    has_pre_period_position = True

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

        start_nav, _ = _closest_nav_on_or_before(nav_series, effective_start)
        end_nav, end_nav_date = _closest_nav_on_or_before(nav_series, effective_end)
        if end_nav is None:
            end_nav = float(f["latest_nav"]) if f["latest_nav"] is not None else last_tx_nav
            end_nav_date = f["latest_nav_date"] or effective_end

        start_mv = round(max(prior_shares, 0.0) * (start_nav or 0.0), 2)
        market_value = round(holding_shares * (end_nav or 0.0), 2)
        total_invested = round(dca_amount + purchase_amount, 2)
        net_invested = round(total_invested - redeem_amount, 2)
        total_pnl = round(
            market_value + redeem_amount + cash_dividend_amount - start_mv - total_invested,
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
    overview_div_val = round(sum(h["dividend_value"] for h in holdings), 2)
    overview_cash_div = round(sum(h["cash_dividend_amount"] for h in holdings), 2)
    overview_fee = round(sum(h["total_fee"] for h in holdings), 2)
    overview_invested = round(overview_dca + overview_purchase, 2)
    overview_net_invested = round(overview_invested - overview_redeem, 2)
    overview_pnl = round(
        overview_mv + overview_redeem + overview_cash_div - overview_start_mv - overview_invested,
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
            "total_records": bounds_row["total_records"] or 0,
            "unmatched_count": bounds_row["unmatched_count"] or 0,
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
        where_clauses.append("(t.raw_fund_name LIKE ? OR COALESCE(f.fund_name, '') LIKE ? OR COALESCE(t.fund_id, '') LIKE ? OR t.contract_no LIKE ?)")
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
        "total": total,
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

    # Running cumulative shares across all history
    running_shares = 0.0
    has_pre_period_position = False
    delta_by_date: Dict[str, float] = defaultdict(float)
    for r in tx_rows:
        d = r["effective_date"]
        sd = float(r["shares_delta"])
        if d < min_date:
            running_shares += sd
            if running_shares < -0.01:
                has_pre_period_position = True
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
        if cur_shares < -0.01:
            has_pre_period_position = True
        cum_shares_series.append(round(max(cur_shares, 0.0), 2))

    nav_by_chart_date = {d: nav_series[i] for i, d in enumerate(dates)}

    # Group events by (date, category) so same-day multiple trades don't overlap invisibly
    grouped: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in tx_rows:
        d = r["effective_date"]
        cat = r["trade_category"]
        if not (min_date <= d <= max_date) or cat not in ("dca", "purchase", "redeem", "dividend"):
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
