import asyncio
import datetime
from typing import Any, Dict, Optional

import httpx

from util.eastmoney import _SSL_CONTEXT

QUOTE_URL = "https://push2.eastmoney.com/api/qt/stock/get"
_QUOTE_FIELDS = "f57,f58,f127,f128,f116,f117,f189"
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
