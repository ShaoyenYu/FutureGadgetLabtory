import asyncio
import datetime
import html as html_lib
import json
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

import httpx
from pydantic import BaseModel, Field

from util.eastmoney import _SSL_CONTEXT

VALID_ASSET_TYPES = {
    "STOCK",
    "BOND",
    "FUND",
    "CASH",
    "COMMODITY",
    "REPO",
    "DERIVATIVE",
    "OTHER",
}
ASSET_ID_RE = re.compile(r"^[A-Z]+:[A-Z0-9._-]+(:[A-Za-z0-9._/-]+)?$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")

_SECID_MARKET_MAP = {
    "0": "SZ",
    "1": "SH",
    "2": "BJ",
    "105": "US",
    "106": "US",
    "107": "US",
    "116": "HK",
    "128": "HK",
}

_F10_HEADERS = {
    "Referer": "https://fundf10.eastmoney.com/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
}

JJGG_URL = "https://api.fund.eastmoney.com/f10/JJGG"
_PERIODIC_REPORT_INCLUDE_RE = re.compile(
    r"(?:季度报告|季报|中期报告|半年度报告|半年报|年度报告|年报|定期报告)"
)
_PERIODIC_REPORT_EXCLUDE_RE = re.compile(r"(?:净值日报|净值公告|提示性公告)")


class AssetInfoRow(BaseModel):
    asset_id: str
    asset_type: str
    asset_code: Optional[str] = None
    asset_name: str
    market: Optional[str] = None
    currency: str = "CNY"
    external_ids: Dict[str, Any] = Field(default_factory=dict)
    extra: Dict[str, Any] = Field(default_factory=dict)


class FundHoldingReportRow(BaseModel):
    fund_id: str
    report_date: datetime.date
    report_type: str = "OTHER"
    publish_date: Optional[datetime.date] = None
    disclosure_scope: str = "TOP_ONLY"
    net_asset_value_total: Optional[Decimal] = None
    stock_ratio: Optional[Decimal] = None
    bond_ratio: Optional[Decimal] = None
    cash_ratio: Optional[Decimal] = None
    fund_ratio: Optional[Decimal] = None
    other_ratio: Optional[Decimal] = None
    source: str = "eastmoney"
    extra: Dict[str, Any] = Field(default_factory=dict)


class FundHoldingDetailRow(BaseModel):
    fund_id: str
    report_date: datetime.date
    asset_id: str
    asset_type: str
    asset_code: Optional[str] = None
    asset_name: str
    market: Optional[str] = None
    holding_ratio: Optional[Decimal] = None
    holding_quantity: Optional[Decimal] = None
    quantity_unit: Optional[str] = None
    market_value: Optional[Decimal] = None
    currency: str = "CNY"
    holding_rank: Optional[int] = None
    is_top_holding: bool = True
    extra: Dict[str, Any] = Field(default_factory=dict)


class FundHoldingsBundle(BaseModel):
    fund_id: str
    assets: List[AssetInfoRow] = Field(default_factory=list)
    reports: List[FundHoldingReportRow] = Field(default_factory=list)
    details: List[FundHoldingDetailRow] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)


def build_asset_id(asset_type: str, market: Optional[str], code: str) -> str:
    """Build and strictly validate asset_id without any truncation."""
    atype = (asset_type or "").strip().upper()
    if atype not in VALID_ASSET_TYPES:
        raise ValueError(f"非法 asset_type: {asset_type!r}")

    raw_code = (code or "").strip()
    if not raw_code or re.search(r"\s", raw_code):
        raise ValueError(f"非法标的 code（空或含空白）: {code!r}")

    if atype == "CASH":
        ccy = raw_code.upper()
        if not CURRENCY_RE.match(ccy):
            raise ValueError(f"CASH 标的 code 必须为 3 位 ISO 4217 货币代码: {code!r}")
        asset_id = f"CASH:{ccy}"
    else:
        mkt = (market or "").strip().upper()
        if not mkt or re.search(r"\s", mkt):
            raise ValueError(f"{atype} 标的缺少合法 market: {market!r}")
        norm_code = raw_code
        if atype == "STOCK":
            if mkt == "HK" and norm_code.isdigit() and len(norm_code) < 5:
                norm_code = norm_code.zfill(5)
            elif mkt == "US":
                norm_code = norm_code.upper()
        asset_id = f"{atype}:{mkt}:{norm_code}"

    if not ASSET_ID_RE.match(asset_id):
        raise ValueError(f"生成的 asset_id 不符合规范: {asset_id!r}")
    return asset_id


def infer_report_type(report_date: datetime.date) -> str:
    md = (report_date.month, report_date.day)
    if md == (3, 31):
        return "Q1"
    if md == (6, 30):
        return "H1"
    if md == (9, 30):
        return "Q3"
    if md == (12, 31):
        return "FY"
    return "OTHER"


def infer_report_date_from_title(title: str) -> Optional[datetime.date]:
    text = (title or "").strip()
    if not text:
        return None
    patterns = (
        (r"(\d{4})\s*年\s*(?:第?\s*[1一]\s*季度|一季报)", 3, 31),
        (r"(\d{4})\s*年\s*(?:第?\s*[2二]\s*季度|二季报|中期报告|半年度报告|半年报)", 6, 30),
        (r"(\d{4})\s*年\s*(?:第?\s*[3三]\s*季度|三季报)", 9, 30),
        (r"(\d{4})\s*年\s*(?:第?\s*[4四]\s*季度|四季报|年度报告|年报)", 12, 31),
    )
    for pat, month, day in patterns:
        m = re.search(pat, text)
        if m:
            try:
                return datetime.date(int(m.group(1)), month, day)
            except ValueError:
                return None
    return None


def _strip_tags(raw: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", "", raw)).strip()


def _to_decimal(raw: Any) -> Optional[Decimal]:
    if raw is None:
        return None
    cleaned = str(raw).replace(",", "").replace("%", "").strip()
    if not cleaned or cleaned in ("--", "-", "---"):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _resolve_market_from_secid(secid: str, code: str, fallback: str = "OTHER") -> str:
    prefix = secid.split(".", 1)[0] if "." in secid else ""
    mkt = _SECID_MARKET_MAP.get(prefix, fallback)
    if mkt == "SZ" and code.isdigit() and len(code) == 6 and code.startswith(("43", "83", "87", "88", "92")):
        return "BJ"
    return mkt


def _infer_currency(market: str) -> str:
    if market == "HK":
        return "HKD"
    if market == "US":
        return "USD"
    return "CNY"


def _parse_header_indices(block_html: str) -> Dict[str, int]:
    thead_match = re.search(r"<thead>(.*?)</thead>", block_html, re.S)
    if not thead_match:
        return {}
    headers = [_strip_tags(h) for h in re.findall(r"<th[^>]*>(.*?)</th>", thead_match.group(1), re.S)]
    mapping: Dict[str, int] = {}
    for idx, title in enumerate(headers):
        if "代码" in title and "code" not in mapping:
            mapping["code"] = idx
        elif "名称" in title and "name" not in mapping:
            mapping["name"] = idx
        elif "占净值" in title and "ratio" not in mapping:
            mapping["ratio"] = idx
        elif "持股数" in title and "shares" not in mapping:
            mapping["shares"] = idx
        elif "持仓市值" in title and "market_value" not in mapping:
            mapping["market_value"] = idx
    return mapping


def _parse_archive_blocks(text: str, asset_type: str) -> List[Dict[str, Any]]:
    content_match = re.search(r'content:"(.*?)"\s*,\s*(?:arryear|curyear):', text, re.S)
    if not content_match:
        return []
    content = content_match.group(1).replace('\\"', '"').replace("\\/", "/")
    blocks = re.findall(r"<div class='boxitem[^>]*>(.*?)</table>", content, re.S)

    periods: List[Dict[str, Any]] = []
    for block in blocks:
        date_match = re.search(r"截止至：<font[^>]*>(\d{4}-\d{2}-\d{2})</font>", block)
        if not date_match:
            continue
        try:
            report_date = datetime.date.fromisoformat(date_match.group(1))
        except ValueError:
            continue

        title_match = re.search(r"</a>\s*(?:&nbsp;|\s)*([^<]+?)</label>", block)
        report_title = html_lib.unescape(title_match.group(1)).strip() if title_match else None

        col_idx = _parse_header_indices(block)
        tbody_match = re.search(r"<tbody>(.*?)</tbody>", block, re.S)
        if not tbody_match:
            continue

        items: List[Dict[str, Any]] = []
        for rank, row_html in enumerate(re.findall(r"<tr>(.*?)</tr>", tbody_match.group(1), re.S), start=1):
            cells = re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S)
            if len(cells) < 5:
                continue

            code_i = col_idx.get("code", 1)
            name_i = col_idx.get("name", 2)
            ratio_i = col_idx.get("ratio", len(cells) - 3 if asset_type == "STOCK" and len(cells) >= 9 else len(cells) - 2)
            shares_i = col_idx.get("shares")
            mv_i = col_idx.get("market_value", len(cells) - 1)

            if max(code_i, name_i, ratio_i, mv_i) >= len(cells):
                continue

            code = _strip_tags(cells[code_i])
            name = _strip_tags(cells[name_i])
            ratio = _to_decimal(_strip_tags(cells[ratio_i]))
            if not code or not name or ratio is None:
                continue

            secid_match = re.search(r"//quote\.eastmoney\.com/unify/r/([^'\"\s>]+)", row_html)
            secid = secid_match.group(1).strip() if secid_match else ""
            fallback_mkt = "CN" if asset_type == "BOND" else "OTHER"
            market = _resolve_market_from_secid(secid, code, fallback=fallback_mkt)

            shares_wan = (
                _to_decimal(_strip_tags(cells[shares_i]))
                if shares_i is not None and shares_i < len(cells)
                else None
            )
            mv_wan = _to_decimal(_strip_tags(cells[mv_i])) if mv_i < len(cells) else None

            items.append(
                {
                    "code": code,
                    "name": name,
                    "secid": secid,
                    "market": market,
                    "ratio": ratio,
                    "holding_quantity": (shares_wan * Decimal("10000")) if shares_wan is not None else None,
                    "quantity_unit": "SHARE" if (asset_type == "STOCK" and shares_wan is not None) else None,
                    "market_value": (mv_wan * Decimal("10000")) if mv_wan is not None else None,
                    "rank": rank,
                }
            )

        if items:
            periods.append(
                {
                    "report_date": report_date,
                    "report_title": report_title,
                    "items": items,
                }
            )
    return periods


async def _get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    retries: int = 3,
    base_delay: float = 0.6,
    params: Optional[Dict[str, Any]] = None,
) -> httpx.Response:
    last_exc: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            resp = await client.get(url, params=params)
            if resp.status_code in (429, 502, 503, 514) and attempt < retries:
                await asyncio.sleep(base_delay * (2 ** attempt))
                continue
            resp.raise_for_status()
            return resp
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt < retries:
                await asyncio.sleep(base_delay * (2 ** attempt))
                continue
            raise
    if last_exc:
        raise last_exc
    raise httpx.HTTPError("Request failed")


async def fetch_recent_disclosed_funds(
    client: httpx.AsyncClient,
    start_date: datetime.date,
    end_date: datetime.date,
    max_pages: int = 200,
) -> Dict[str, Dict[datetime.date, datetime.date]]:
    """Scan Eastmoney JJGG periodic report notices and return fund_id -> {report_date: publish_date}."""
    discovered: Dict[str, Dict[datetime.date, datetime.date]] = {}
    for page in range(1, max_pages + 1):
        resp = await _get_with_retry(
            client,
            JJGG_URL,
            params={"fundcode": "", "pageIndex": page, "pageSize": 100, "type": 3},
        )
        payload = resp.json()
        items = payload.get("Data") or []
        if not items:
            break

        oldest_pub_date: Optional[datetime.date] = None
        for item in items:
            raw_pub = str(item.get("PUBLISHDATEDesc") or item.get("PUBLISHDATE") or "")[:10]
            try:
                pub_date = datetime.date.fromisoformat(raw_pub)
            except ValueError:
                continue
            if oldest_pub_date is None or pub_date < oldest_pub_date:
                oldest_pub_date = pub_date
            if pub_date > end_date or pub_date < start_date:
                continue

            fund_id = str(item.get("FUNDCODE") or "").strip()
            title = str(item.get("TITLE") or "").strip()
            if not fund_id or not title:
                continue
            if not _PERIODIC_REPORT_INCLUDE_RE.search(title) or _PERIODIC_REPORT_EXCLUDE_RE.search(title):
                continue

            report_map = discovered.setdefault(fund_id, {})
            report_date = infer_report_date_from_title(title)
            if report_date is not None:
                prev = report_map.get(report_date)
                if prev is None or pub_date > prev:
                    report_map[report_date] = pub_date

        if oldest_pub_date is not None and oldest_pub_date < start_date:
            break
    return discovered


async def fetch_stock_holdings(client: httpx.AsyncClient, fund_id: str, year: str = "") -> List[Dict[str, Any]]:
    url = f"https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=jjcc&code={fund_id}&topline=10&year={year}&month="
    resp = await _get_with_retry(client, url)
    return _parse_archive_blocks(resp.text, asset_type="STOCK")


async def fetch_bond_holdings(client: httpx.AsyncClient, fund_id: str, year: str = "") -> List[Dict[str, Any]]:
    url = f"https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=zqcc&code={fund_id}&year={year}"
    resp = await _get_with_retry(client, url)
    return _parse_archive_blocks(resp.text, asset_type="BOND")


async def fetch_asset_allocation(client: httpx.AsyncClient, fund_id: str) -> Dict[datetime.date, Dict[str, Optional[Decimal]]]:
    url = f"https://fund.eastmoney.com/pingzhongdata/{fund_id}.js"
    resp = await _get_with_retry(client, url)
    m = re.search(r"var\s+Data_assetAllocation\s*=\s*(\{.*?\});", resp.text, re.S)
    if not m:
        return {}
    payload = json.loads(m.group(1))
    categories = payload.get("categories") or []
    series = payload.get("series") or []
    if not categories or not series:
        return {}

    by_date: Dict[datetime.date, Dict[str, Optional[Decimal]]] = {}
    parsed_dates: List[Optional[datetime.date]] = []
    for raw_d in categories:
        try:
            d = datetime.date.fromisoformat(str(raw_d).strip())
            parsed_dates.append(d)
            by_date[d] = {
                "stock_ratio": None,
                "bond_ratio": None,
                "cash_ratio": None,
                "net_asset_value_total": None,
            }
        except ValueError:
            parsed_dates.append(None)

    for s in series:
        name = s.get("name") or ""
        data = s.get("data") or []
        for idx, d in enumerate(parsed_dates):
            if d is None or idx >= len(data):
                continue
            val = _to_decimal(data[idx])
            if val is None:
                continue
            if "股票" in name:
                by_date[d]["stock_ratio"] = val
            elif "债券" in name:
                by_date[d]["bond_ratio"] = val
            elif "现金" in name:
                by_date[d]["cash_ratio"] = val
            elif "净资产" in name:
                by_date[d]["net_asset_value_total"] = (val * Decimal("100000000")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
    return by_date


async def fetch_fund_holdings_bundle(
    client: httpx.AsyncClient,
    fund_id: str,
    year: str = "",
    max_reports: int = 4,
    publish_dates: Optional[Dict[datetime.date, datetime.date]] = None,
) -> FundHoldingsBundle:
    stock_res, bond_res, alloc_res = await asyncio.gather(
        fetch_stock_holdings(client, fund_id, year=year),
        fetch_bond_holdings(client, fund_id, year=year),
        fetch_asset_allocation(client, fund_id),
        return_exceptions=True,
    )

    errors: List[str] = []
    stock_periods = stock_res if isinstance(stock_res, list) else []
    if isinstance(stock_res, Exception):
        errors.append(f"jjcc: {stock_res}")

    bond_periods = bond_res if isinstance(bond_res, list) else []
    if isinstance(bond_res, Exception):
        errors.append(f"zqcc: {bond_res}")

    alloc_map = alloc_res if isinstance(alloc_res, dict) else {}
    if isinstance(alloc_res, Exception):
        errors.append(f"assetAllocation: {alloc_res}")

    period_titles: Dict[datetime.date, str] = {}
    items_by_date: Dict[datetime.date, List[Tuple[str, Dict[str, Any]]]] = {}

    for p in stock_periods:
        d = p["report_date"]
        if p.get("report_title"):
            period_titles[d] = p["report_title"]
        bucket = items_by_date.setdefault(d, [])
        for it in p["items"]:
            bucket.append(("STOCK", it))

    for p in bond_periods:
        d = p["report_date"]
        if p.get("report_title") and d not in period_titles:
            period_titles[d] = p["report_title"]
        bucket = items_by_date.setdefault(d, [])
        for it in p["items"]:
            bucket.append(("BOND", it))

    all_dates = sorted(set(items_by_date.keys()) | set(alloc_map.keys()), reverse=True)
    if max_reports > 0:
        all_dates = all_dates[:max_reports]

    assets_map: Dict[str, AssetInfoRow] = {}
    reports: List[FundHoldingReportRow] = []
    details_map: Dict[Tuple[datetime.date, str], FundHoldingDetailRow] = {}

    for report_date in all_dates:
        alloc = alloc_map.get(report_date, {})
        nav_total = alloc.get("net_asset_value_total")
        cash_ratio = alloc.get("cash_ratio")

        reports.append(
            FundHoldingReportRow(
                fund_id=fund_id,
                report_date=report_date,
                report_type=infer_report_type(report_date),
                publish_date=(publish_dates or {}).get(report_date),
                disclosure_scope="TOP_ONLY",
                net_asset_value_total=nav_total,
                stock_ratio=alloc.get("stock_ratio"),
                bond_ratio=alloc.get("bond_ratio"),
                cash_ratio=cash_ratio,
                source="eastmoney",
                extra={"report_title": period_titles[report_date]} if report_date in period_titles else {},
            )
        )

        for asset_type, it in items_by_date.get(report_date, []):
            asset_id = build_asset_id(asset_type, it["market"], it["code"])
            currency = _infer_currency(it["market"])
            if asset_id not in assets_map:
                ext_ids = {"eastmoney_secid": it["secid"]} if it.get("secid") else {}
                assets_map[asset_id] = AssetInfoRow(
                    asset_id=asset_id,
                    asset_type=asset_type,
                    asset_code=it["code"],
                    asset_name=it["name"],
                    market=it["market"],
                    currency=currency,
                    external_ids=ext_ids,
                )

            details_map[(report_date, asset_id)] = FundHoldingDetailRow(
                fund_id=fund_id,
                report_date=report_date,
                asset_id=asset_id,
                asset_type=asset_type,
                asset_code=it["code"],
                asset_name=it["name"],
                market=it["market"],
                holding_ratio=it["ratio"],
                holding_quantity=it["holding_quantity"],
                quantity_unit=it["quantity_unit"],
                market_value=it["market_value"],
                currency=currency,
                holding_rank=it["rank"],
                is_top_holding=True,
                extra={"eastmoney_secid": it["secid"]} if it.get("secid") else {},
            )

        if cash_ratio is not None and cash_ratio > Decimal("0"):
            cash_id = build_asset_id("CASH", None, "CNY")
            if cash_id not in assets_map:
                assets_map[cash_id] = AssetInfoRow(
                    asset_id=cash_id,
                    asset_type="CASH",
                    asset_code="CNY",
                    asset_name="人民币现金及存款",
                    market="CN",
                    currency="CNY",
                )
            est_cash_mv = (
                (nav_total * cash_ratio / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if nav_total is not None
                else None
            )
            details_map[(report_date, cash_id)] = FundHoldingDetailRow(
                fund_id=fund_id,
                report_date=report_date,
                asset_id=cash_id,
                asset_type="CASH",
                asset_code="CNY",
                asset_name="人民币现金及存款",
                market="CN",
                holding_ratio=cash_ratio,
                market_value=est_cash_mv,
                currency="CNY",
                is_top_holding=False,
                extra={"derived_from": "Data_assetAllocation"},
            )

    return FundHoldingsBundle(
        fund_id=fund_id,
        assets=list(assets_map.values()),
        reports=reports,
        details=list(details_map.values()),
        errors=errors,
    )


def new_f10_client(max_connections: int = 20) -> httpx.AsyncClient:
    limits = httpx.Limits(max_connections=max_connections, max_keepalive_connections=max_connections)
    return httpx.AsyncClient(timeout=15.0, headers=_F10_HEADERS, verify=_SSL_CONTEXT, limits=limits)
