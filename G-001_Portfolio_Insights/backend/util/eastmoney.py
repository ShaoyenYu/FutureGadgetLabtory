"""Compatibility entry point; the Eastmoney clients live in the clients package."""
from clients.fund_name import get_fund_name_from_api
from clients.fund_nav import get_fund_data_from_api

__all__ = ["get_fund_data_from_api", "get_fund_name_from_api"]
