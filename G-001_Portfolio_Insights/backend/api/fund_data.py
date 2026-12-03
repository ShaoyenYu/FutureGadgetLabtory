import asyncio
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from services.portfolio import aggregate_portfolio, collect_fund_series, parse_fund_records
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
