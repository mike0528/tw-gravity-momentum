"""Point-in-Time (PIT) publication date alignment to eliminate look-ahead bias."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
import pandas as pd


def infer_revenue_publish_date(rev_month: str) -> str:
    """Taiwan monthly revenue must be filed by the 10th of the following month.

    Using the 10th (or next day if conservative) prevents look-ahead leakage.
    Input format: 'YYYY-MM' (e.g. '2025-11').
    """
    year, month = map(int, rev_month.split("-"))
    if month == 12:
        ny, nm = year + 1, 1
    else:
        ny, nm = year, month + 1
    return f"{ny:04d}-{nm:02d}-10"


def infer_financial_publish_date(fiscal_quarter: str) -> str:
    """Map Taiwan statutory filing deadlines to conservative PIT availability dates.

    - Q1: May 15 -> available May 16
    - Q2: Aug 14 -> available Aug 15
    - Q3: Nov 14 -> available Nov 15
    - Q4 (Annual): Mar 31 (next year) -> available Apr 1
    Input format: 'YYYYQ1', 'YYYYQ2', 'YYYYQ3', 'YYYYQ4'.
    """
    year = int(fiscal_quarter[:4])
    q = fiscal_quarter[4:].upper()
    if q == "Q1":
        return f"{year:04d}-05-16"
    if q == "Q2":
        return f"{year:04d}-08-15"
    if q == "Q3":
        return f"{year:04d}-11-15"
    if q == "Q4":
        return f"{year + 1:04d}-04-01"
    raise ValueError(f"Invalid fiscal_quarter: {fiscal_quarter}")


def date_to_fiscal_quarter(dt_str: str) -> str:
    """Convert a financial statement period end date 'YYYY-MM-DD' to 'YYYYQn'."""
    dt = pd.Timestamp(dt_str)
    q = (dt.month - 1) // 3 + 1
    return f"{dt.year:04d}Q{q}"


def filter_pit_latest(
    df: pd.DataFrame,
    as_of_date: str,
    pub_col: str = "publish_date",
    group_col: str = "ticker",
    order_col: str | None = None,
) -> pd.DataFrame:
    """Return only records published on or before `as_of_date`, keeping latest per ticker."""
    if df is None or df.empty:
        return pd.DataFrame(columns=df.columns if df is not None else [])
    eligible = df[df[pub_col] <= as_of_date].copy()
    if eligible.empty:
        return eligible
    sort_cols = [group_col, pub_col]
    if order_col and order_col != pub_col:
        sort_cols.append(order_col)
    eligible = eligible.sort_values(sort_cols)
    return eligible.groupby(group_col, as_index=False).tail(1).reset_index(drop=True)


def trading_offset_date(dates: list[str], start_date: str, offset_days: int) -> str | None:
    """Find the trading date `offset_days` after `start_date` in an ordered trading calendar."""
    try:
        idx = dates.index(start_date)
    except ValueError:
        later = [i for i, d in enumerate(dates) if d >= start_date]
        if not later:
            return None
        idx = later[0]
    target_idx = idx + offset_days
    if 0 <= target_idx < len(dates):
        return dates[target_idx]
    return None


def month_end_date(year: int, month: int) -> str:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, last_day).isoformat()


def subtract_days(iso_date: str, days: int) -> str:
    return (date.fromisoformat(iso_date) - timedelta(days=days)).isoformat()
