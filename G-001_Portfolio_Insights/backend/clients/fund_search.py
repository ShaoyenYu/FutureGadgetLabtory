"""Search Eastmoney's fund suggestions without returning non-fund hits."""
import re

import httpx

from clients.common import EASTMONEY_HEADERS

SEARCH_URL = "https://fundsuggest.eastmoney.com/FundSearch/api/FundSearchAPI.ashx"


class FundSearchError(Exception):
    """The upstream search service failed or returned an unexpected response."""


async def search_funds(query: str) -> list[dict[str, str]]:
    try:
        async with httpx.AsyncClient(timeout=8.0, headers=EASTMONEY_HEADERS) as client:
            response = await client.get(SEARCH_URL, params={"m": 1, "key": query})
            response.raise_for_status()
            payload = response.json()
    except httpx.TimeoutException:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise FundSearchError("Invalid response from Eastmoney") from exc

    if not isinstance(payload, dict) or payload.get("ErrCode") != 0 or "Datas" not in payload:
        raise FundSearchError("Unexpected Eastmoney search response")
    records = payload["Datas"]
    if records is None:
        return []
    if not isinstance(records, list):
        raise FundSearchError("Unexpected Eastmoney search results")

    matches = {}
    keyword = query.casefold()
    for item in records:
        if not isinstance(item, dict) or str(item.get("CATEGORY")) != "700":
            continue
        code, name = item.get("CODE"), item.get("NAME")
        if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
            continue
        if not isinstance(name, str) or not name.strip():
            continue
        if keyword in code or keyword in name.casefold():
            matches.setdefault(code, {"code": code, "name": name.strip()})
    return list(matches.values())
