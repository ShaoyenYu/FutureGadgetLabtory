"""Pure functions turning raw NAV records into fund and portfolio series (no I/O)."""


def parse_fund_records(data_list):
    """Series for a single fund, sorted by date."""
    processed_data = []
    for item in data_list:
        val = item.get("DWJZ")
        date_str = item.get("FSRQ")
        if val in (None, "") or not date_str:
            continue
        cumulative_val = item.get("LJJZ")
        try:
            value = float(val)
            cumulative_value = float(cumulative_val) if cumulative_val not in (None, "") else None
        except (ValueError, TypeError):
            continue
        processed_data.append(
            {
                "date": date_str,
                "value": value,
                "cumulative_value": cumulative_value,
            }
        )

    processed_data.sort(key=lambda x: x["date"])
    return processed_data


def parse_holding_records(data_list, shares):
    """Series for one portfolio holding, with the held amount, sorted by date."""
    processed = []
    for entry in data_list:
        val = entry.get("DWJZ")
        cumulative_val = entry.get("LJJZ")
        date_str = entry.get("FSRQ")
        if val in (None, "") or not date_str:
            continue
        try:
            value = float(val)
            cumulative_value = float(cumulative_val) if cumulative_val not in (None, "") else None
        except (ValueError, TypeError):
            continue
        processed.append(
            {
                "date": date_str,
                "value": value,
                "cumulative_value": cumulative_value,
                "amount": value * shares,
            }
        )
    processed.sort(key=lambda x: x["date"])
    return processed


def collect_fund_series(items, results):
    """Split gathered fetch results into (fund_series, errors, debug_info)."""
    fund_series = []
    debug_info = {}
    errors = []

    for item, result in zip(items, results):
        if isinstance(result, Exception):
            errors.append({"code": item.code, "error": str(result)})
            continue
        data_list, error, fund_debug = result
        debug_info[item.code] = fund_debug
        if error:
            errors.append({"code": item.code, "error": str(error)})
            continue
        if not data_list:
            errors.append({"code": item.code, "error": "No data found"})
            continue
        processed = parse_holding_records(data_list, item.shares)
        fund_series.append({"code": item.code, "shares": item.shares, "data": processed})

    return fund_series, errors, debug_info


def aggregate_portfolio(fund_series):
    """Combine holdings over the union of their dates.

    Returns (portfolio_series, base_value, base_total_value), or None when there are no dates.
    """
    date_sets = [set(item["date"] for item in fund["data"]) for fund in fund_series]
    all_dates = sorted(set.union(*date_sets)) if date_sets else []
    if not all_dates:
        return None

    fund_value_maps = {fund["code"]: {entry["date"]: entry for entry in fund["data"]} for fund in fund_series}

    portfolio_series = []
    for date_str in all_dates:
        total_value = 0.0
        performance_value = 0.0
        for fund in fund_series:
            entry = fund_value_maps[fund["code"]].get(date_str)
            if entry:
                total_value += entry["amount"]
                if entry["cumulative_value"] is not None:
                    performance_value += entry["cumulative_value"] * fund["shares"]
        portfolio_series.append(
            {"date": date_str, "total_value": total_value, "performance_value": performance_value}
        )

    base_value = portfolio_series[0]["performance_value"] if portfolio_series else 0.0
    base_total_value = portfolio_series[0]["total_value"] if portfolio_series else 0.0
    for entry in portfolio_series:
        entry["normalized_value"] = entry["performance_value"] / base_value if base_value else 0.0
        entry["normalized_total_value"] = entry["total_value"] / base_total_value if base_total_value else 0.0

    return portfolio_series, base_value, base_total_value


def aggregate_portfolio_v2(fund_series, align_mode: str = "forward_fill"):
    """Combine holdings with explicit date alignment and null-safe cumulative NAV.

    align_mode:
      - "forward_fill": union of dates from max(first_date) onward, carrying forward
        the latest disclosed NAV for any lagging fund and recording carried_forward_codes.
      - "common_dates": strict intersection of dates across all funds.

    Returns (portfolio_series, base_value, base_total_value, meta), or None when empty.
    """
    if align_mode not in ("forward_fill", "common_dates"):
        raise ValueError(f"Unsupported align_mode: {align_mode}")

    non_empty_funds = [fund for fund in fund_series if fund.get("data")]
    if not non_empty_funds:
        return None

    fund_sorted = {}
    fund_value_maps = {}
    latest_disclosed_dates = {}
    date_sets = []

    for fund in non_empty_funds:
        code = fund["code"]
        sorted_entries = sorted(fund["data"], key=lambda x: x["date"])
        fund_sorted[code] = sorted_entries
        fund_value_maps[code] = {entry["date"]: entry for entry in sorted_entries}
        latest_disclosed_dates[code] = sorted_entries[-1]["date"]
        date_sets.append(set(fund_value_maps[code].keys()))

    if align_mode == "common_dates":
        target_dates = sorted(set.intersection(*date_sets))
    else:
        overlap_start = max(entries[0]["date"] for entries in fund_sorted.values())
        target_dates = sorted(d for d in set.union(*date_sets) if d >= overlap_start)

    if not target_dates:
        return None

    last_known = {}
    if align_mode == "forward_fill":
        first_date = target_dates[0]
        for code, entries in fund_sorted.items():
            seed = None
            for entry in entries:
                if entry["date"] <= first_date:
                    seed = entry
                else:
                    break
            if seed is not None:
                last_known[code] = seed

    portfolio_series = []
    missing_cumulative_dates = 0
    carried_forward_points = 0

    for date_str in target_dates:
        total_value = 0.0
        performance_value = 0.0
        has_all_cumulative = True
        carried_forward_codes = []

        for fund in non_empty_funds:
            code = fund["code"]
            exact_entry = fund_value_maps[code].get(date_str)
            if exact_entry is not None:
                entry = exact_entry
                last_known[code] = exact_entry
            elif align_mode == "forward_fill" and code in last_known:
                entry = last_known[code]
                carried_forward_codes.append(code)
            else:
                entry = None

            if entry is None:
                has_all_cumulative = False
                continue

            total_value += entry["amount"]
            if entry["cumulative_value"] is not None:
                performance_value += entry["cumulative_value"] * fund["shares"]
            else:
                has_all_cumulative = False

        if carried_forward_codes:
            carried_forward_points += 1

        if not has_all_cumulative:
            missing_cumulative_dates += 1
            point_performance = None
        else:
            point_performance = performance_value

        portfolio_series.append(
            {
                "date": date_str,
                "total_value": total_value,
                "performance_value": point_performance,
                "carried_forward_codes": carried_forward_codes,
            }
        )

    base_total_value = portfolio_series[0]["total_value"] if portfolio_series else 0.0
    base_value = portfolio_series[0]["performance_value"] if portfolio_series else None
    for entry in portfolio_series:
        entry["normalized_total_value"] = entry["total_value"] / base_total_value if base_total_value else 0.0
        if entry["performance_value"] is not None and base_value:
            entry["normalized_value"] = entry["performance_value"] / base_value
        else:
            entry["normalized_value"] = None

    meta = {
        "align_mode": align_mode,
        "actual_start_date": portfolio_series[0]["date"],
        "actual_end_date": portfolio_series[-1]["date"],
        "latest_disclosed_dates": latest_disclosed_dates,
        "cumulative_complete": missing_cumulative_dates == 0,
        "missing_cumulative_dates": missing_cumulative_dates,
        "carried_forward_points": carried_forward_points,
    }
    return portfolio_series, base_value, base_total_value, meta
