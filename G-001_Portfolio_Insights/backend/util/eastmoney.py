"""Compatibility entry point; the Eastmoney clients live in the clients package."""
import asyncio
import datetime
import html as html_lib
import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from clients.fund_name import get_fund_name_from_api
from clients.fund_nav import get_fund_data_from_api

__all__ = [
    "get_fund_data_from_api",
    "get_fund_name_from_api",
    "get_fund_holdings_from_api",
    "get_stock_meta_batch",
]

_CACHE_TTL_SECONDS = 6 * 3600
_HOLDINGS_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_STOCK_META_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}

_MARKET_MAP = {
    "0": "CN",
    "1": "CN",
    "105": "US",
    "106": "US",
    "107": "US",
    "116": "HK",
}


def _strip_tags(raw: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", "", raw)).strip()


def _parse_float(raw: str) -> Optional[float]:
    cleaned = raw.replace(",", "").replace("%", "").strip()
    if not cleaned or cleaned in ("--", "-"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_jjcc_html(text: str) -> Tuple[Optional[str], Optional[str], Optional[str], List[Dict[str, Any]]]:
    content_match = re.search(r'content:"(.*?)"\s*,\s*arryear:', text, re.S)
    if not content_match:
        return None, None, None, []
    content = content_match.group(1).replace('\\"', '"').replace("\\/", "/")

    first_box = re.search(r"<div class='boxitem[^>]*>(.*?)</table>", content, re.S)
    if not first_box:
        return None, None, None, []
    block = first_box.group(1)

    name_match = re.search(r"<a[^>]*title='([^']*)'[^>]*>", block)
    fund_name = html_lib.unescape(name_match.group(1)).strip() if name_match else None

    date_match = re.search(r"截止至：<font[^>]*>(\d{4}-\d{2}-\d{2})</font>", block)
    report_date = date_match.group(1) if date_match else None

    title_match = re.search(r"</a>\s*(?:&nbsp;|\s)*([^<]+?)</label>", block)
    report_title = html_lib.unescape(title_match.group(1)).strip() if title_match else None

    tbody_match = re.search(r"<tbody>(.*?)</tbody>", block, re.S)
    if not tbody_match:
        return fund_name, report_date, report_title, []

    holdings: List[Dict[str, Any]] = []
    for row_html in re.findall(r"<tr>(.*?)</tr>", tbody_match.group(1), re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S)
        if len(cells) < 7:
            continue
        secid_match = re.search(r"//quote\.eastmoney\.com/unify/r/([^'\"\s>]+)", row_html)
        secid = secid_match.group(1).strip() if secid_match else ""
        market_prefix = secid.split(".", 1)[0] if "." in secid else ""
        market = _MARKET_MAP.get(market_prefix, "OTHER")

        stock_code = _strip_tags(cells[1])
        stock_name = _strip_tags(cells[2])
        ratio = _parse_float(_strip_tags(cells[6]))
        shares_wan = _parse_float(_strip_tags(cells[7])) if len(cells) > 7 else None
        market_value_wan = _parse_float(_strip_tags(cells[8])) if len(cells) > 8 else None

        if not stock_code or ratio is None:
            continue
        holdings.append(
            {
                "stock_code": stock_code,
                "stock_name": stock_name,
                "secid": secid or stock_code,
                "market": market,
                "ratio": ratio,
                "shares_wan": shares_wan,
                "market_value_wan": market_value_wan,
            }
        )

    return fund_name, report_date, report_title, holdings


async def _get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    params: Optional[Dict[str, Any]] = None,
    retries: int = 3,
    base_delay: float = 0.6,
) -> httpx.Response:
    last_exc: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            resp = await client.get(url, params=params)
            if resp.status_code in (429, 514, 502, 503) and attempt < retries:
                await asyncio.sleep(base_delay * (2 ** attempt))
                continue
            resp.raise_for_status()
            return resp
        except (httpx.TimeoutException, httpx.TransportError) as e:
            last_exc = e
            if attempt < retries:
                await asyncio.sleep(base_delay * (2 ** attempt))
                continue
            raise
    if last_exc:
        raise last_exc
    raise httpx.HTTPError("Request failed after retries")


async def _fetch_jjcc(client: httpx.AsyncClient, code: str) -> Tuple[Optional[str], Optional[str], Optional[str], List[Dict[str, Any]]]:
    url = f"https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=jjcc&code={code}&topline=10&year=&month="
    resp = await _get_with_retry(client, url)
    return _parse_jjcc_html(resp.text)


async def _fetch_linked_etf(client: httpx.AsyncClient, code: str) -> Optional[str]:
    url = f"https://fund.eastmoney.com/{code}.html"
    try:
        resp = await _get_with_retry(client, url, retries=2, base_delay=0.5)
        m = re.search(r'href="https?://fund\.eastmoney\.com/(\d{6})\.html"[^>]*>查看相关ETF', resp.text)
        if m and m.group(1) != code:
            return m.group(1)
    except httpx.HTTPError:
        return None
    return None


async def _fetch_asset_allocation(client: httpx.AsyncClient, code: str) -> Optional[Dict[str, Any]]:
    url = f"https://fund.eastmoney.com/pingzhongdata/{code}.js"
    try:
        resp = await _get_with_retry(client, url, retries=2, base_delay=0.5)
        m = re.search(r"var\s+Data_assetAllocation\s*=\s*(\{.*?\});", resp.text, re.S)
        if not m:
            return None
        payload = json.loads(m.group(1))
        categories = payload.get("categories") or []
        series = payload.get("series") or []
        if not categories or not series:
            return None
        result: Dict[str, Any] = {"date": categories[-1], "stock_pct": 0.0, "bond_pct": 0.0, "cash_pct": 0.0}
        for s in series:
            name = s.get("name") or ""
            data = s.get("data") or []
            val = data[-1] if data and data[-1] is not None else 0.0
            try:
                num = float(val)
            except (TypeError, ValueError):
                num = 0.0
            if "股票" in name:
                result["stock_pct"] = num
            elif "债券" in name:
                result["bond_pct"] = num
            elif "现金" in name:
                result["cash_pct"] = num
        return result
    except (httpx.HTTPError, ValueError, KeyError):
        return None


def _is_stale_report(report_date: Optional[str], max_days: int = 240) -> bool:
    if not report_date:
        return True
    try:
        dt = datetime.datetime.strptime(report_date, "%Y-%m-%d").date()
        return (datetime.date.today() - dt).days > max_days
    except ValueError:
        return True


async def get_fund_holdings_from_api(code: str, client: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    now = time.time()
    cached = _HOLDINGS_CACHE.get(code)
    if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    headers = {
        "Referer": "https://fundf10.eastmoney.com/",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    }

    async def _run(c: httpx.AsyncClient) -> Dict[str, Any]:
        try:
            fund_name, report_date, report_title, holdings = await _fetch_jjcc(c, code)
            penetrated_etf: Optional[str] = None
            if not holdings or _is_stale_report(report_date):
                linked = await _fetch_linked_etf(c, code)
                if linked:
                    etf_name, etf_date, etf_title, etf_holdings = await _fetch_jjcc(c, linked)
                    if etf_holdings:
                        penetrated_etf = linked
                        holdings = etf_holdings
                        report_date = etf_date
                        report_title = etf_title
                        if not fund_name:
                            fund_name = etf_name

            alloc_code = penetrated_etf or code
            asset_allocation = await _fetch_asset_allocation(c, alloc_code)
            if asset_allocation is None and penetrated_etf:
                asset_allocation = await _fetch_asset_allocation(c, code)

            result = {
                "code": code,
                "fund_name": fund_name,
                "report_date": report_date,
                "report_title": report_title,
                "penetrated_etf": penetrated_etf,
                "holdings": holdings,
                "asset_allocation": asset_allocation,
                "error": None,
            }
            _HOLDINGS_CACHE[code] = (time.time(), result)
            return result
        except httpx.HTTPError as e:
            return {
                "code": code,
                "fund_name": None,
                "report_date": None,
                "report_title": None,
                "penetrated_etf": None,
                "holdings": [],
                "asset_allocation": None,
                "error": f"网络请求失败: {e}",
            }

    if client is not None:
        return await _run(client)
    async with httpx.AsyncClient(timeout=15.0, headers=headers) as owned_client:
        return await _run(owned_client)


async def get_stock_meta_batch(secids: List[str]) -> Dict[str, Dict[str, Any]]:
    now = time.time()
    result: Dict[str, Dict[str, Any]] = {}
    missing: List[str] = []
    for secid in set(s for s in secids if s and "." in s):
        cached = _STOCK_META_CACHE.get(secid)
        if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
            result[secid] = cached[1]
        else:
            missing.append(secid)

    if not missing:
        return result

    headers = {
        "Referer": "https://quote.eastmoney.com/",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    }
    semaphore = asyncio.Semaphore(10)

    async def _fetch_one(client: httpx.AsyncClient, secid: str):
        url = "https://push2.eastmoney.com/api/qt/stock/get"
        params = {"secid": secid, "fields": "f57,f58,f127,f116"}
        async with semaphore:
            try:
                resp = await _get_with_retry(client, url, params=params, retries=2, base_delay=0.5)
                data = resp.json().get("data") or {}
                meta = {
                    "industry": str(data.get("f127") or "").strip(),
                    "market_cap": data.get("f116") if isinstance(data.get("f116"), (int, float)) else None,
                }
                _STOCK_META_CACHE[secid] = (time.time(), meta)
                result[secid] = meta
            except (httpx.HTTPError, ValueError):
                result[secid] = {"industry": "", "market_cap": None}

    async with httpx.AsyncClient(timeout=6.0, headers=headers) as client:
        await asyncio.gather(*[_fetch_one(client, secid) for secid in missing])

    return result
