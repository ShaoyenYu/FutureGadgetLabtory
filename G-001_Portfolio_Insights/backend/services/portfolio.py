"""Pure functions turning raw NAV records into fund and portfolio series (no I/O)."""


def _is_sorted_by_date(entries):
    return all(entries[i]["date"] <= entries[i + 1]["date"] for i in range(len(entries) - 1))


def _to_float(val):
    if type(val) in (int, float):
        return float(val)
    return float(val)


def parse_fund_records(data_list):
    """Series for a single fund, sorted by date."""
    processed_data = []
    is_sorted = True
    prev_date = ""
    for item in data_list:
        val = item.get("DWJZ")
        date_str = item.get("FSRQ")
        if val in (None, "") or not date_str:
            continue
        cumulative_val = item.get("LJJZ")
        try:
            value = _to_float(val)
            cumulative_value = _to_float(cumulative_val) if cumulative_val not in (None, "") else None
        except (ValueError, TypeError):
            continue
        if prev_date and date_str < prev_date:
            is_sorted = False
        prev_date = date_str
        processed_data.append(
            {
                "date": date_str,
                "value": value,
                "cumulative_value": cumulative_value,
            }
        )

    if not is_sorted:
        processed_data.sort(key=lambda x: x["date"])
    return processed_data


def parse_holding_records(data_list, shares):
    """Series for one portfolio holding, with the held amount, sorted by date."""
    processed = []
    is_sorted = True
    prev_date = ""
    for entry in data_list:
        val = entry.get("DWJZ")
        cumulative_val = entry.get("LJJZ")
        date_str = entry.get("FSRQ")
        if val in (None, "") or not date_str:
            continue
        try:
            value = _to_float(val)
            cumulative_value = _to_float(cumulative_val) if cumulative_val not in (None, "") else None
        except (ValueError, TypeError):
            continue
        if prev_date and date_str < prev_date:
            is_sorted = False
        prev_date = date_str
        processed.append(
            {
                "date": date_str,
                "value": value,
                "cumulative_value": cumulative_value,
                "amount": value * shares,
            }
        )
    if not is_sorted:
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

    fund_codes = []
    fund_shares = []
    fund_entries_list = []
    latest_disclosed_dates = {}
    date_sets = []

    for fund in non_empty_funds:
        code = fund["code"]
        raw_entries = fund["data"]
        sorted_entries = raw_entries if _is_sorted_by_date(raw_entries) else sorted(raw_entries, key=lambda x: x["date"])
        fund_codes.append(code)
        fund_shares.append(fund["shares"])
        fund_entries_list.append(sorted_entries)
        latest_disclosed_dates[code] = sorted_entries[-1]["date"]
        date_sets.append({entry["date"] for entry in sorted_entries})

    if align_mode == "common_dates":
        target_dates = sorted(set.intersection(*date_sets))
    else:
        target_dates = sorted(set.union(*date_sets))

    if not target_dates:
        return None

    num_funds = len(non_empty_funds)
    ptrs = [0] * num_funds
    last_known = [None] * num_funds
    is_forward_fill = align_mode == "forward_fill"

    portfolio_series = []
    missing_cumulative_dates = 0
    carried_forward_points = 0
    prev_amounts = None
    norm_total = 1.0
    prev_perfs = None
    norm_perf = 1.0

    for date_str in target_dates:
        total_value = 0.0
        performance_value = 0.0
        has_all_cumulative = True
        carried_forward_codes = []
        curr_amounts = {}
        curr_perfs = {}

        for idx in range(num_funds):
            entries = fund_entries_list[idx]
            n_entries = len(entries)
            ptr = ptrs[idx]

            while ptr < n_entries and entries[ptr]["date"] < date_str:
                if is_forward_fill:
                    last_known[idx] = entries[ptr]
                ptr += 1

            exact_entry = None
            if ptr < n_entries and entries[ptr]["date"] == date_str:
                while ptr + 1 < n_entries and entries[ptr + 1]["date"] == date_str:
                    ptr += 1
                exact_entry = entries[ptr]
                last_known[idx] = exact_entry
                ptr += 1

            ptrs[idx] = ptr

            if exact_entry is not None:
                entry = exact_entry
            elif is_forward_fill and last_known[idx] is not None:
                entry = last_known[idx]
                carried_forward_codes.append(fund_codes[idx])
            else:
                entry = None

            if entry is None:
                if not is_forward_fill:
                    has_all_cumulative = False
                continue

            amount = entry["amount"]
            total_value += amount
            curr_amounts[idx] = amount
            if entry["cumulative_value"] is not None:
                perf = entry["cumulative_value"] * fund_shares[idx]
                performance_value += perf
                curr_perfs[idx] = perf
            else:
                has_all_cumulative = False

        if not curr_amounts:
            continue

        if carried_forward_codes:
            carried_forward_points += 1

        if prev_amounts is None:
            norm_total = 1.0 if total_value else 0.0
        else:
            common_prev = sum(prev_amounts[i] for i in curr_amounts if i in prev_amounts)
            common_curr = sum(curr_amounts[i] for i in curr_amounts if i in prev_amounts)
            if common_prev > 0:
                norm_total *= common_curr / common_prev
        prev_amounts = curr_amounts

        if not has_all_cumulative:
            missing_cumulative_dates += 1
            point_performance = None
            normalized_value = None
        else:
            point_performance = performance_value
            if prev_perfs is None:
                norm_perf = 1.0 if point_performance else 0.0
            else:
                common_prev_p = sum(prev_perfs[i] for i in curr_perfs if i in prev_perfs)
                common_curr_p = sum(curr_perfs[i] for i in curr_perfs if i in prev_perfs)
                if common_prev_p > 0:
                    norm_perf *= common_curr_p / common_prev_p
            prev_perfs = curr_perfs
            normalized_value = norm_perf

        portfolio_series.append(
            {
                "date": date_str,
                "total_value": total_value,
                "performance_value": point_performance,
                "carried_forward_codes": carried_forward_codes,
                "normalized_total_value": norm_total,
                "normalized_value": normalized_value,
            }
        )

    if not portfolio_series:
        return None

    base_total_value = portfolio_series[0]["total_value"]
    base_value = portfolio_series[0]["performance_value"]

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
