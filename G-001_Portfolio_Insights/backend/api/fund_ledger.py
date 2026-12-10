"""FastAPI router for SQLite fund transaction ledger, holdings, PnL, and charts."""

from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from services.ledger_analytics import (
    get_fund_chart_data,
    get_holdings_insights,
    get_ledger_positions_as_of,
    get_ledger_summary,
    get_ledger_transactions,
    get_portfolio_chart_data,
)
from services.ledger_sync import sync_ledger

router = APIRouter(prefix="/api/ledger", tags=["ledger"])


@router.get("/positions")
def ledger_positions(
    date: Optional[str] = Query(default=None),
):
    try:
        return get_ledger_positions_as_of(as_of_date=date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/summary")
def ledger_summary(
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    fund_ids: Optional[str] = Query(default=None),
    categories: Optional[str] = Query(default=None),
    include_failed: bool = Query(default=False),
):
    return get_ledger_summary(
        start_date=start_date,
        end_date=end_date,
        fund_ids_param=fund_ids,
        categories_param=categories,
        include_failed=include_failed,
    )


@router.get("/transactions")
def ledger_transactions(
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    fund_id: Optional[str] = Query(default=None),
    categories: Optional[str] = Query(default=None),
    status: str = Query(default="all"),
    keyword: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
):
    return get_ledger_transactions(
        start_date=start_date,
        end_date=end_date,
        fund_id=fund_id,
        categories_param=categories,
        status=status,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )


@router.get("/portfolio/chart")
def ledger_portfolio_chart(
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    fund_ids: Optional[str] = Query(default=None),
    categories: Optional[str] = Query(default=None),
    include_failed: bool = Query(default=False),
):
    return get_portfolio_chart_data(
        start_date=start_date,
        end_date=end_date,
        fund_ids_param=fund_ids,
        categories_param=categories,
        include_failed=include_failed,
    )


@router.get("/holdings-insights")
def ledger_holdings_insights(
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    fund_ids: Optional[str] = Query(default=None),
):
    return get_holdings_insights(
        start_date=start_date,
        end_date=end_date,
        fund_ids_param=fund_ids,
    )


@router.get("/fund/{fund_id}/chart")
def ledger_fund_chart(
    fund_id: str,
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
):
    data = get_fund_chart_data(fund_id=fund_id, start_date=start_date, end_date=end_date)
    if data is None:
        raise HTTPException(status_code=404, detail=f"Fund {fund_id} not found in ledger")
    return data


@router.post("/sync")
async def ledger_sync_endpoint():
    return await asyncio.to_thread(sync_ledger)
