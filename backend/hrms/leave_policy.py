"""Leave rules in one place: leave types, yearly quotas, accrual, carry-forward, working days.

* ``casual`` and ``sick`` are credited in full at the start of the year.
* ``earned`` leave accrues monthly (quota / 12 per month).
* At year end each balance is reset to the new quota, plus the unused days of the old year up to the
  carry-forward cap of that leave type.
* Weekends and company holidays are not leave days.
"""
from datetime import date, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from hrms.config import Settings, get_settings
from hrms.models import Holiday, LeaveBalance


class LeaveType(StrEnum):
    """The supported leave types."""

    CASUAL = "casual"
    SICK = "sick"
    EARNED = "earned"


#: Column of ``leave_balances`` that holds the balance of each type.
BALANCE_COLUMN: dict[LeaveType, str] = {
    LeaveType.CASUAL: "balance",
    LeaveType.SICK: "sick_balance",
    LeaveType.EARNED: "earned_balance",
}
#: Types credited month by month instead of up front.
ACCRUES_MONTHLY = frozenset({LeaveType.EARNED})
HALF_DAY_VALUES = ("first_half", "second_half")


def yearly_quota(leave_type: LeaveType, settings: Settings | None = None) -> int:
    """Days granted per year for ``leave_type``."""
    s = settings or get_settings()
    return {
        LeaveType.CASUAL: s.default_leave_balance,
        LeaveType.SICK: s.leave_quota_sick,
        LeaveType.EARNED: s.leave_quota_earned,
    }[leave_type]


def carry_forward_cap(leave_type: LeaveType, settings: Settings | None = None) -> int:
    """Most unused days that move into the next year."""
    s = settings or get_settings()
    return {
        LeaveType.CASUAL: s.leave_carry_forward_casual,
        LeaveType.SICK: s.leave_carry_forward_sick,
        LeaveType.EARNED: s.leave_carry_forward_earned,
    }[leave_type]


def monthly_accrual(leave_type: LeaveType, settings: Settings | None = None) -> float:
    """Days credited each month for a monthly-accruing type (0 for up-front types)."""
    if leave_type not in ACCRUES_MONTHLY:
        return 0.0
    return round(yearly_quota(leave_type, settings) / 12, 4)


def opening_balances(settings: Settings | None = None) -> dict[str, float]:
    """Column values for a brand-new employee: up-front types in full, accruing types at zero."""
    return {
        BALANCE_COLUMN[t]: (0.0 if t in ACCRUES_MONTHLY else float(yearly_quota(t, settings)))
        for t in LeaveType
    }


def get_balance(row: LeaveBalance, leave_type: LeaveType) -> float:
    """Read the balance of ``leave_type`` from a ``leave_balances`` row."""
    return float(getattr(row, BALANCE_COLUMN[leave_type]))


def holiday_dates(db: Session, start: date, end: date) -> set[date]:
    """Company holidays between ``start`` and ``end`` (inclusive)."""
    return set(db.scalars(select(Holiday.holiday_date).where(Holiday.holiday_date.between(start, end))).all())


def working_days(db: Session, start: date, end: date) -> list[date]:
    """Leave days between ``start`` and ``end``: no Saturdays, Sundays or company holidays."""
    holidays = holiday_dates(db, start, end)
    days = (start + timedelta(days=i) for i in range((end - start).days + 1))
    return [d for d in days if d.weekday() < 5 and d not in holidays]


def is_working_day(db: Session, day: date) -> bool:
    """True if ``day`` is neither weekend nor holiday."""
    return bool(working_days(db, day, day))
