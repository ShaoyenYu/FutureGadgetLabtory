"""Parsing and validation of the optional start/end date range."""
import datetime
from typing import Optional, Tuple

from fastapi import HTTPException


def resolve_range(start_date: Optional[str], end_date: Optional[str]) -> Tuple[datetime.date, datetime.date]:
    """Defaults to the last 365 days and caps the end date at today. Raises HTTP 400 on invalid input."""
    try:
        s_date = datetime.datetime.strptime(start_date, "%Y-%m-%d").date() if start_date else None
        e_date = datetime.datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else None
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    if not s_date:
        s_date = datetime.date.today() - datetime.timedelta(days=365)
    if not e_date:
        e_date = datetime.date.today()
    today = datetime.date.today()
    if e_date > today:
        e_date = today
    if s_date > e_date:
        raise HTTPException(status_code=400, detail="Start date cannot be later than end date.")
    return s_date, e_date
