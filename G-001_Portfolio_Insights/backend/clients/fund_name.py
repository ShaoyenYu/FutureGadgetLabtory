"""Eastmoney client: fund name lookup."""
import httpx

from clients.common import EASTMONEY_HEADERS


async def get_fund_name_from_api(code: str):
    url = f"https://fundsuggest.eastmoney.com/FundSearch/api/FundSearchAPI.ashx?m=1&key={code}"
    headers = dict(EASTMONEY_HEADERS)
    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        try:
            response = await client.get(url)
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError as e:
                return None, f"响应数据不是有效的JSON: {e}", {"url": str(response.url)}
            err_code = payload.get("ErrCode")
            err_msg = payload.get("ErrMsg", "")
            debug_info = {
                "url": str(response.url),
                "status_code": response.status_code,
                "err_code": err_code,
                "err_msg": err_msg,
            }
            if err_code is not None and err_code != 0:
                return None, f"API返回错误: {err_msg} (错误码: {err_code})", debug_info
            records = payload.get("Datas") or []
            target = next(
                (item for item in records if str(item.get("CATEGORY")) == "700"),
                None
            )
            fund_name = target.get("NAME") if target else None
            return fund_name, None, debug_info
        except httpx.HTTPError as e:
            return None, f"网络请求失败: {e}", {"url": url}
