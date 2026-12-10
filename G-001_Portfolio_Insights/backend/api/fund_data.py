import asyncio
from typing import List, Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from clients.g002_nav import (
    G002NavDatabaseError,
    get_fund_nav_from_db,
    get_funds_nav_batch_from_db,
)
from services.portfolio import (
    aggregate_portfolio,
    aggregate_portfolio_v2,
    collect_fund_series,
    parse_fund_records,
    parse_holding_records,
)
from util.date_range import resolve_range
from util.eastmoney import get_fund_data_from_api

router = APIRouter()


class PortfolioItem(BaseModel):
    code: str
    shares: float


class PortfolioRequest(BaseModel):
    items: List[PortfolioItem]
    start_date: Optional[str] = None
    end_date: Optional[str] = None


class PortfolioV2Request(PortfolioRequest):
    align_mode: Literal["forward_fill", "common_dates"] = "forward_fill"
    include_funds: bool = True


@router.get("/api/fund/{code}")
async def get_fund_data(
        code: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
):
    s_date, e_date = resolve_range(start_date, end_date)

    data_list, error, debug_info = await get_fund_data_from_api(code, s_date, e_date)

    if error:
        return JSONResponse(status_code=500, content={"error": str(error), "debug_info": debug_info})

    if not data_list:
        return JSONResponse(status_code=404, content={"error": "No data found", "debug_info": debug_info})

    return {"fund_code": code, "data": parse_fund_records(data_list), "debug_info": debug_info}


@router.post("/api/portfolio")
async def get_portfolio_data(request: PortfolioRequest):
    filtered_items = [item for item in request.items if item.code and item.shares and item.shares > 0]
    if not filtered_items:
        raise HTTPException(status_code=400, detail="Portfolio items are required.")

    s_date, e_date = resolve_range(request.start_date, request.end_date)

    tasks = [get_fund_data_from_api(item.code, s_date, e_date) for item in filtered_items]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    fund_series, errors, debug_info = collect_fund_series(filtered_items, results)

    if not fund_series and errors:
        only_no_data = all(error.get("error") == "No data found" for error in errors)
        if only_no_data:
            return JSONResponse(
                status_code=404,
                content={"error": "No data found for requested date range", "details": errors,
                         "debug_info": debug_info},
            )
        return JSONResponse(
            status_code=502,
            content={"error": "Portfolio fetch failed", "details": errors, "debug_info": debug_info},
        )

    aggregated = aggregate_portfolio(fund_series)
    if aggregated is None:
        return JSONResponse(status_code=404,
                            content={"error": "No dates found", "debug_info": debug_info, "details": errors})
    portfolio_series, base_value, base_total_value = aggregated

    response_payload = {
        "portfolio": {
            "start_date": s_date.strftime("%Y-%m-%d"),
            "end_date": e_date.strftime("%Y-%m-%d"),
            "base_value": base_value,
            "base_total_value": base_total_value,
            "data": portfolio_series,
        },
        "funds": fund_series,
        "debug_info": debug_info,
    }
    if errors:
        response_payload["warnings"] = errors
    return response_payload


@router.get("/api/v2/fund/{code}")
async def get_fund_data_v2(
        code: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
):
    s_date, e_date = resolve_range(start_date, end_date)
    try:
        records, meta = await get_fund_nav_from_db(code, s_date, e_date)
    except G002NavDatabaseError as exc:
        return JSONResponse(status_code=503, content={"error": str(exc), "source": "g002_pg"})

    if not records:
        return JSONResponse(status_code=404, content={"error": "No data found", "source": "g002_pg"})

    return {
        "fund_code": code,
        "source": "g002_pg",
        "data": parse_fund_records(records),
        "meta": meta,
    }


@router.post("/api/v2/portfolio")
async def get_portfolio_data_v2(request: PortfolioV2Request):
    filtered_items = [item for item in request.items if item.code and item.shares and item.shares > 0]
    if not filtered_items:
        raise HTTPException(status_code=400, detail="Portfolio items are required.")

    s_date, e_date = resolve_range(request.start_date, request.end_date)

    try:
        records_by_code, db_meta = await get_funds_nav_batch_from_db(
            [item.code for item in filtered_items],
            s_date,
            e_date,
        )
    except G002NavDatabaseError as exc:
        return JSONResponse(status_code=503, content={"error": str(exc), "source": "g002_pg"})

    fund_series = []
    warnings = []
    for item in filtered_items:
        raw_records = records_by_code.get(item.code) or []
        if not raw_records:
            warnings.append({"code": item.code, "error": "No data found"})
            continue
        processed = parse_holding_records(raw_records, item.shares)
        if not processed:
            warnings.append({"code": item.code, "error": "No valid NAV records"})
            continue
        fund_series.append({"code": item.code, "shares": item.shares, "data": processed})

    if not fund_series:
        return JSONResponse(
            status_code=404,
            content={
                "error": "No data found for requested date range",
                "source": "g002_pg",
                "details": warnings,
            },
        )

    aggregated = aggregate_portfolio_v2(fund_series, align_mode=request.align_mode)
    if aggregated is None:
        return JSONResponse(
            status_code=404,
            content={
                "error": "No overlapping dates found",
                "source": "g002_pg",
                "details": warnings,
            },
        )
    portfolio_series, base_value, base_total_value, agg_meta = aggregated

    response_payload = {
        "source": "g002_pg",
        "portfolio": {
            "start_date": s_date.strftime("%Y-%m-%d"),
            "end_date": e_date.strftime("%Y-%m-%d"),
            "actual_start_date": agg_meta["actual_start_date"],
            "actual_end_date": agg_meta["actual_end_date"],
            "align_mode": agg_meta["align_mode"],
            "base_value": base_value,
            "base_total_value": base_total_value,
            "cumulative_complete": agg_meta["cumulative_complete"],
            "latest_disclosed_dates": agg_meta["latest_disclosed_dates"],
            "data": portfolio_series,
        },
        "funds": fund_series if request.include_funds else [],
        "meta": {
            **db_meta,
            "missing_cumulative_dates": agg_meta["missing_cumulative_dates"],
            "carried_forward_points": agg_meta["carried_forward_points"],
        },
    }
    if warnings:
        response_payload["warnings"] = warnings
    return response_payload
