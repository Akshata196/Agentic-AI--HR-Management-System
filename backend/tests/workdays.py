"""Weekday-proof dates for leave tests (weekends are not leave days)."""
from datetime import date, timedelta


def workday(offset: int = 1, run: int = 1) -> date:
    """First date on/after today+offset such that ``run`` consecutive days are all Monday-Friday."""
    day = date.today() + timedelta(days=offset)
    while any((day + timedelta(days=i)).weekday() >= 5 for i in range(run)):
        day += timedelta(days=1)
    return day
