import asyncio
import datetime
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from util.eastmoney import (
    get_fund_data_from_api,
    get_fund_holdings_from_api,
    get_stock_meta_batch,
)

router = APIRouter()


class HoldingsPortfolioItem(BaseModel):
    code: str
    shares: float
    nav: Optional[float] = None
    name: Optional[str] = None


class PortfolioHoldingsRequest(BaseModel):
    items: List[HoldingsPortfolioItem]


async def _resolve_latest_nav(client: httpx.AsyncClient, code: str) -> Optional[float]:
    try:
        resp = await client.get(
            "https://api.fund.eastmoney.com/f10/lsjz",
            params={"fundCode": code, "pageIndex": 1, "pageSize": 1},
            headers={"Referer": "https://fund.eastmoney.com/"},
        )
        resp.raise_for_status()
        items = (resp.json().get("Data") or {}).get("LSJZList") or []
        if not items:
            return None
        return float(items[0].get("DWJZ"))
    except (httpx.HTTPError, ValueError, TypeError):
        return None


def _build_style_summary(
    market_exposure: Dict[str, Dict[str, Any]],
    sector_exposure: List[Dict[str, Any]],
    concentration: Dict[str, Any],
    asset_mix: Dict[str, float],
    penetrated_coverage: float,
) -> Dict[str, Any]:
    tags: List[str] = []
    insights: List[str] = []

    us_share = market_exposure["US"]["share_of_penetrated"]
    cn_share = market_exposure["CN"]["share_of_penetrated"]
    hk_share = market_exposure["HK"]["share_of_penetrated"]
    cn_hk_share = cn_share + hk_share

    if us_share >= 65:
        tags.append("美股主导")
        insights.append(f"已穿透重仓股中，美股占比高达 {us_share:.1f}%，组合收益与波动高度受美股市场影响。")
    elif cn_hk_share >= 65:
        tags.append("中港股主导")
        insights.append(f"已穿透重仓股中，中国A股({cn_share:.1f}%)+港股({hk_share:.1f}%)合计占比 {cn_hk_share:.1f}%，以本土及港股资产为核心。")
    elif us_share >= 25 and cn_hk_share >= 25:
        tags.append("中美均衡配置")
        insights.append(f"已穿透重仓股呈中美双核配置（美股 {us_share:.1f}% / A股 {cn_share:.1f}% / 港股 {hk_share:.1f}%），具备跨市场分散效应。")
    elif penetrated_coverage > 0:
        tags.append("多市场分散")

    stock_pct = asset_mix.get("stock_pct", 0.0)
    bond_pct = asset_mix.get("bond_pct", 0.0)
    if stock_pct >= 70:
        tags.append("高仓位偏股")
    elif stock_pct >= 35:
        tags.append("股债平衡")
    elif bond_pct >= 50:
        tags.append("偏债稳健")
        insights.append(f"组合加权债券占净比达 {bond_pct:.1f}%、股票占净比 {stock_pct:.1f}%，整体偏重固收防御。")

    top10_w = concentration.get("top10_weight", 0.0)
    overlap_cnt = concentration.get("overlap_stock_count", 0)
    if top10_w >= 25:
        tags.append("头部个股高集中")
        insights.append(f"前 10 大穿透个股合计占总仓位 {top10_w:.2f}%，存在明显的头部重仓集中风险。")
    elif top10_w >= 12:
        tags.append("适度集中")
    elif penetrated_coverage > 0:
        tags.append("个股分散")

    if overlap_cnt > 0:
        insights.append(f"共有 {overlap_cnt} 只股票被 2 只及以上基金同时重仓，建议关注多只同类基金叠加导致的隐性集中度。")

    if sector_exposure:
        top_sectors = [s["industry"] for s in sector_exposure[:3] if s["industry"] and s["industry"] != "未分类"]
        if top_sectors:
            top3_share = sum(s["share_of_penetrated"] for s in sector_exposure[:3])
            tags.append(f"重仓行业: {' / '.join(top_sectors[:2])}")
            insights.append(f"前三大行业（{'、'.join(top_sectors)}）占已穿透股票仓位的 {top3_share:.1f}%。")

    return {"tags": tags, "insights": insights}


@router.post("/api/portfolio/holdings")
async def get_portfolio_holdings(request: PortfolioHoldingsRequest):
    filtered_items = [
        item for item in request.items if item.code and item.shares and item.shares > 0
    ]
    if not filtered_items:
        raise HTTPException(status_code=400, detail="Portfolio items are required.")

    headers = {
        "Referer": "https://fundf10.eastmoney.com/",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    }
    semaphore = asyncio.Semaphore(5)

    async def _fetch_fund_bundle(client: httpx.AsyncClient, item: HoldingsPortfolioItem):
        async with semaphore:
            holdings_task = get_fund_holdings_from_api(item.code, client=client)
            nav_task = (
                asyncio.sleep(0, result=item.nav)
                if item.nav and item.nav > 0
                else _resolve_latest_nav(client, item.code)
            )
            holdings_res, nav_val = await asyncio.gather(holdings_task, nav_task)
            return item, holdings_res, nav_val

    async with httpx.AsyncClient(timeout=15.0, headers=headers) as client:
        bundles = await asyncio.gather(
            *[_fetch_fund_bundle(client, item) for item in filtered_items]
        )

    all_secids: List[str] = []
    for _, h_res, _ in bundles:
        for h in h_res.get("holdings") or []:
            if h.get("secid"):
                all_secids.append(h["secid"])

    stock_meta_map = await get_stock_meta_batch(all_secids)

    total_position_value = 0.0
    fund_entries: List[Dict[str, Any]] = []
    for item, h_res, nav_val in bundles:
        effective_nav = nav_val if nav_val and nav_val > 0 else 1.0
        pos_val = item.shares * effective_nav
        total_position_value += pos_val
        fund_entries.append(
            {
                "item": item,
                "holdings_res": h_res,
                "nav": effective_nav,
                "nav_missing": not (nav_val and nav_val > 0),
                "position_value": pos_val,
            }
        )

    funds_output: List[Dict[str, Any]] = []
    stock_agg: Dict[str, Dict[str, Any]] = {}
    market_totals: Dict[str, Dict[str, Any]] = {
        "US": {"weight": 0.0, "amount": 0.0, "secids": set()},
        "CN": {"weight": 0.0, "amount": 0.0, "secids": set()},
        "HK": {"weight": 0.0, "amount": 0.0, "secids": set()},
        "OTHER": {"weight": 0.0, "amount": 0.0, "secids": set()},
    }
    sector_totals: Dict[str, Dict[str, Any]] = {}

    weighted_stock_pct = 0.0
    weighted_bond_pct = 0.0
    weighted_cash_pct = 0.0
    alloc_weight_sum = 0.0

    for entry in fund_entries:
        item: HoldingsPortfolioItem = entry["item"]
        h_res = entry["holdings_res"]
        pos_val = entry["position_value"]
        fund_weight = (pos_val / total_position_value * 100.0) if total_position_value > 0 else 0.0
        fund_name = item.name or h_res.get("fund_name") or item.code

        alloc = h_res.get("asset_allocation")
        if alloc:
            weighted_stock_pct += fund_weight * alloc.get("stock_pct", 0.0)
            weighted_bond_pct += fund_weight * alloc.get("bond_pct", 0.0)
            weighted_cash_pct += fund_weight * alloc.get("cash_pct", 0.0)
            alloc_weight_sum += fund_weight

        fund_market_breakdown = {"US": 0.0, "CN": 0.0, "HK": 0.0, "OTHER": 0.0}
        enriched_holdings: List[Dict[str, Any]] = []
        top10_total_ratio = 0.0

        for h in h_res.get("holdings") or []:
            secid = h["secid"]
            market = h["market"]
            ratio = h["ratio"]
            top10_total_ratio += ratio
            fund_market_breakdown[market] = fund_market_breakdown.get(market, 0.0) + ratio

            meta = stock_meta_map.get(secid, {})
            industry = meta.get("industry") or "未分类"
            market_cap = meta.get("market_cap")

            eff_weight = fund_weight * (ratio / 100.0)
            eff_amount = pos_val * (ratio / 100.0)

            enriched_holdings.append(
                {
                    "stock_code": h["stock_code"],
                    "stock_name": h["stock_name"],
                    "secid": secid,
                    "market": market,
                    "industry": industry,
                    "market_cap": market_cap,
                    "ratio": round(ratio, 2),
                    "effective_portfolio_weight": round(eff_weight, 4),
                    "effective_amount": round(eff_amount, 2),
                }
            )

            m_bucket = market_totals[market if market in market_totals else "OTHER"]
            m_bucket["weight"] += eff_weight
            m_bucket["amount"] += eff_amount
            m_bucket["secids"].add(secid)

            if industry not in sector_totals:
                sector_totals[industry] = {"industry": industry, "weight": 0.0, "amount": 0.0, "secids": set()}
            sector_totals[industry]["weight"] += eff_weight
            sector_totals[industry]["amount"] += eff_amount
            sector_totals[industry]["secids"].add(secid)

            if secid not in stock_agg:
                stock_agg[secid] = {
                    "secid": secid,
                    "stock_code": h["stock_code"],
                    "stock_name": h["stock_name"],
                    "market": market,
                    "industry": industry,
                    "market_cap": market_cap,
                    "effective_weight": 0.0,
                    "effective_amount": 0.0,
                    "funds": [],
                }
            stock_agg[secid]["effective_weight"] += eff_weight
            stock_agg[secid]["effective_amount"] += eff_amount
            stock_agg[secid]["funds"].append(
                {
                    "code": item.code,
                    "name": fund_name,
                    "fund_weight": round(fund_weight, 2),
                    "stock_ratio_in_fund": round(ratio, 2),
                    "contribution_weight": round(eff_weight, 4),
                }
            )

        funds_output.append(
            {
                "code": item.code,
                "name": fund_name,
                "shares": item.shares,
                "nav": round(entry["nav"], 4),
                "position_value": round(pos_val, 2),
                "portfolio_weight": round(fund_weight, 2),
                "report_date": h_res.get("report_date"),
                "report_title": h_res.get("report_title"),
                "penetrated_etf": h_res.get("penetrated_etf"),
                "asset_allocation": alloc,
                "top10_total_ratio": round(top10_total_ratio, 2),
                "market_breakdown": {k: round(v, 2) for k, v in fund_market_breakdown.items()},
                "holdings": enriched_holdings,
                "error": h_res.get("error"),
            }
        )

    funds_output.sort(key=lambda x: x["portfolio_weight"], reverse=True)

    aggregated_stocks = []
    for s in stock_agg.values():
        s["funds"].sort(key=lambda f: f["contribution_weight"], reverse=True)
        aggregated_stocks.append(
            {
                **s,
                "effective_weight": round(s["effective_weight"], 4),
                "effective_amount": round(s["effective_amount"], 2),
                "fund_count": len(s["funds"]),
            }
        )
    aggregated_stocks.sort(key=lambda x: x["effective_weight"], reverse=True)

    penetrated_coverage = sum(m["weight"] for m in market_totals.values())
    market_exposure = {}
    for m_key, m_val in market_totals.items():
        market_exposure[m_key] = {
            "weight": round(m_val["weight"], 2),
            "amount": round(m_val["amount"], 2),
            "stock_count": len(m_val["secids"]),
            "share_of_penetrated": round(
                (m_val["weight"] / penetrated_coverage * 100.0) if penetrated_coverage > 0 else 0.0,
                2,
            ),
        }

    sector_exposure = [
        {
            "industry": s["industry"],
            "weight": round(s["weight"], 2),
            "amount": round(s["amount"], 2),
            "stock_count": len(s["secids"]),
            "share_of_penetrated": round(
                (s["weight"] / penetrated_coverage * 100.0) if penetrated_coverage > 0 else 0.0,
                2,
            ),
        }
        for s in sector_totals.values()
    ]
    sector_exposure.sort(key=lambda x: x["weight"], reverse=True)

    concentration = {
        "top1_weight": round(aggregated_stocks[0]["effective_weight"], 2) if aggregated_stocks else 0.0,
        "top5_weight": round(sum(s["effective_weight"] for s in aggregated_stocks[:5]), 2),
        "top10_weight": round(sum(s["effective_weight"] for s in aggregated_stocks[:10]), 2),
        "unique_stock_count": len(aggregated_stocks),
        "overlap_stock_count": sum(1 for s in aggregated_stocks if s["fund_count"] >= 2),
    }

    asset_mix = {
        "stock_pct": round(weighted_stock_pct / alloc_weight_sum, 2) if alloc_weight_sum > 0 else 0.0,
        "bond_pct": round(weighted_bond_pct / alloc_weight_sum, 2) if alloc_weight_sum > 0 else 0.0,
        "cash_pct": round(weighted_cash_pct / alloc_weight_sum, 2) if alloc_weight_sum > 0 else 0.0,
    }

    style_summary = _build_style_summary(
        market_exposure, sector_exposure, concentration, asset_mix, penetrated_coverage
    )

    return {
        "funds": funds_output,
        "aggregated_stocks": aggregated_stocks,
        "style_analysis": {
            "total_position_value": round(total_position_value, 2),
            "penetrated_stock_coverage_pct": round(penetrated_coverage, 2),
            "market_exposure": market_exposure,
            "sector_exposure": sector_exposure[:15],
            "concentration": concentration,
            "asset_mix": asset_mix,
            "style_summary": style_summary,
        },
    }
