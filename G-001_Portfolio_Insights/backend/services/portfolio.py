"""Pure functions turning raw NAV records into fund and portfolio series (no I/O)."""


def parse_fund_records(data_list):
    """Series for a single fund, sorted by date."""
    processed_data = []
    for item in data_list:
        try:
            val = item.get("DWJZ")
            if val:
                processed_data.append(
                    {
                        "date": item["FSRQ"],
                        "value": float(val),
                        "cumulative_value": float(item.get("LJJZ", 0)),
                    }
                )
        except (ValueError, KeyError):
            continue

    processed_data.sort(key=lambda x: x["date"])
    return processed_data


def parse_holding_records(data_list, shares):
    """Series for one portfolio holding, with the held amount, sorted by date."""
    processed = []
    for entry in data_list:
        val = entry.get("DWJZ")
        cumulative_val = entry.get("LJJZ")
        date_str = entry.get("FSRQ")
        if not val or not date_str:
            continue
        try:
            value = float(val)
            cumulative_value = float(cumulative_val) if cumulative_val not in (None, "") else None
        except ValueError:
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
