import asyncio
import datetime
import math
from typing import Any, Dict, Optional

import httpx

from util.eastmoney import _SSL_CONTEXT
from util.holdings import build_asset_id

QUOTE_URL = "https://push2.eastmoney.com/api/qt/stock/get"
CLIST_URL = "https://push2.eastmoney.com/api/qt/clist/get"
CLIST_FALLBACK_URL = "https://push2delay.eastmoney.com/api/qt/clist/get"
_QUOTE_FIELDS = "f57,f58,f127,f128,f116,f117,f189"
_CLIST_FIELDS = "f12,f13,f14,f20,f21,f26,f100,f102"
MARKET_FS_MAP = {
    "CN": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048",
    "HK": "m:128+t:3,m:128+t:4,m:128+t:1,m:128+t:2",
    "US": "m:105,m:106,m:107",
}
_QUOTE_HEADERS = {
    "Referer": "https://quote.eastmoney.com/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
}


def new_quote_client(max_connections: int = 20) -> httpx.AsyncClient:
    limits = httpx.Limits(max_connections=max_connections, max_keepalive_connections=max_connections)
    return httpx.AsyncClient(timeout=10.0, headers=_QUOTE_HEADERS, verify=_SSL_CONTEXT, limits=limits)


def resolve_stock_secid(
    asset_code: Optional[str],
    market: Optional[str],
    external_ids: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    if isinstance(external_ids, dict):
        existing = str(external_ids.get("eastmoney_secid") or "").strip()
        if existing and "." in existing:
            return existing
    code = (asset_code or "").strip()
    mkt = (market or "").strip().upper()
    if not code or not mkt:
        return None
    if mkt == "SH":
        return f"1.{code}"
    if mkt in ("SZ", "BJ"):
        return f"0.{code}"
    if mkt == "HK":
        norm = code.zfill(5) if code.isdigit() and len(code) < 5 else code
        return f"116.{norm}"
    return None


def _clean_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    text = str(val).strip()
    if not text or text in ("-", "--"):
        return None
    return text


def _format_listing_date(raw: Any) -> Optional[str]:
    text = _clean_str(raw)
    if not text or not re_yyyymmdd(text):
        return None
    try:
        return datetime.date(int(text[:4]), int(text[4:6]), int(text[6:8])).isoformat()
    except ValueError:
        return None


def re_yyyymmdd(text: str) -> bool:
    return len(text) == 8 and text.isdigit()


async def fetch_stock_meta(
    client: httpx.AsyncClient,
    secid: str,
    retries: int = 3,
    base_delay: float = 0.5,
) -> Optional[Dict[str, Any]]:
    params = {"secid": secid, "fields": _QUOTE_FIELDS}
    last_exc: Optional[Exception] = None
    resp: Optional[httpx.Response] = None
    for attempt in range(retries + 1):
        try:
            resp = await client.get(QUOTE_URL, params=params)
            if resp.status_code in (429, 502, 503, 514) and attempt < retries:
                await asyncio.sleep(base_delay * (2 ** attempt))
                continue
            resp.raise_for_status()
            break
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt < retries:
                await asyncio.sleep(base_delay * (2 ** attempt))
                continue
            raise
    if resp is None:
        if last_exc:
            raise last_exc
        return None

    data = resp.json().get("data")
    if not isinstance(data, dict) or not data:
        return None

    extra: Dict[str, Any] = {}
    board = _clean_str(data.get("f128"))
    if board:
        extra["board"] = board
    market_cap = data.get("f116")
    if isinstance(market_cap, (int, float)) and market_cap > 0:
        extra["market_cap"] = market_cap
    float_market_cap = data.get("f117")
    if isinstance(float_market_cap, (int, float)) and float_market_cap > 0:
        extra["float_market_cap"] = float_market_cap
    listing_date = _format_listing_date(data.get("f189"))
    if listing_date:
        extra["listing_date"] = listing_date

    return {
        "asset_name": _clean_str(data.get("f58")),
        "industry": _clean_str(data.get("f127")),
        "external_ids": {"eastmoney_secid": secid},
        "extra": extra,
    }


def _resolve_clist_market(f13: Any, code: str) -> Optional[str]:
    prefix = str(f13).strip()
    if prefix == "1":
        return "SH"
    if prefix == "0":
        if code.isdigit() and len(code) == 6 and code.startswith(("43", "83", "87", "88", "92")):
            return "BJ"
        return "SZ"
    if prefix in ("116", "128"):
        return "HK"
    if prefix in ("105", "106", "107"):
        return "US"
    return None


def _build_clist_meta(item: Dict[str, Any]) -> list[tuple[str, Dict[str, Any]]]:
    code = _clean_str(item.get("f12"))
    f13 = item.get("f13")
    if not code or f13 is None:
        return []
    market = _resolve_clist_market(f13, code)
    if not market:
        return []

    extra: Dict[str, Any] = {}
    board = _clean_str(item.get("f102"))
    if board:
        extra["board"] = board
    market_cap = item.get("f20")
    if isinstance(market_cap, (int, float)) and market_cap > 0:
        extra["market_cap"] = market_cap
    float_market_cap = item.get("f21")
    if isinstance(float_market_cap, (int, float)) and float_market_cap > 0:
        extra["float_market_cap"] = float_market_cap
    listing_date = _format_listing_date(item.get("f26"))
    if listing_date:
        extra["listing_date"] = listing_date

    meta = {
        "asset_name": _clean_str(item.get("f14")),
        "industry": _clean_str(item.get("f100")),
        "external_ids": {"eastmoney_secid": f"{str(f13).strip()}.{code}"},
        "extra": extra,
    }

    candidates = [code]
    if market == "US" and "_" in code:
        candidates.append(code.replace("_", "."))

    results: list[tuple[str, Dict[str, Any]]] = []
    for cand in candidates:
        try:
            aid = build_asset_id("STOCK", market, cand)
            results.append((aid, meta))
        except ValueError:
            continue
    return results


async def _fetch_clist_page(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    fs: str,
    page: int,
    page_size: int = 100,
    retries: int = 3,
    base_delay: float = 0.6,
) -> Dict[str, Any]:
    params = {
        "pn": page,
        "pz": page_size,
        "po": 1,
        "np": 1,
        "fltt": 2,
        "invt": 2,
        "fid": "f20",
        "fs": fs,
        "fields": _CLIST_FIELDS,
    }
    last_exc: Optional[Exception] = None
    urls = (CLIST_URL, CLIST_FALLBACK_URL)
    async with semaphore:
        for attempt in range(retries + 1):
            await asyncio.sleep(0.15)
            url = urls[attempt % len(urls)]
            try:
                resp = await client.get(url, params=params)
                if resp.status_code in (429, 502, 503, 514) and attempt < retries:
                    await asyncio.sleep(base_delay * (2 ** attempt))
                    continue
                resp.raise_for_status()
                return resp.json()
            except (httpx.HTTPError, ValueError) as exc:
                last_exc = exc
                if attempt < retries:
                    await asyncio.sleep(base_delay * (2 ** attempt))
                    continue
                raise
    if last_exc:
        raise last_exc
    return {}


async def fetch_market_stock_meta(
    client: httpx.AsyncClient,
    market_group: str,
    concurrency: int = 8,
) -> Dict[str, Dict[str, Any]]:
    fs = MARKET_FS_MAP.get(market_group.upper())
    if not fs:
        raise ValueError(f"不支持的 market_group: {market_group!r}")

    semaphore = asyncio.Semaphore(max(1, concurrency))
    first_payload = await _fetch_clist_page(client, semaphore, fs, page=1, page_size=100)
    data = first_payload.get("data") or {}
    total = int(data.get("total") or 0)
    all_items = list(data.get("diff") or [])

    total_pages = math.ceil(total / 100) if total > 0 else 1
    if total_pages > 1:
        pages = await asyncio.gather(
            *[_fetch_clist_page(client, semaphore, fs, page=p, page_size=100) for p in range(2, total_pages + 1)]
        )
        for p_payload in pages:
            p_diff = (p_payload.get("data") or {}).get("diff") or []
            all_items.extend(p_diff)

    meta_map: Dict[str, Dict[str, Any]] = {}
    for item in all_items:
        for aid, meta in _build_clist_meta(item):
            meta_map[aid] = meta
    return meta_map
