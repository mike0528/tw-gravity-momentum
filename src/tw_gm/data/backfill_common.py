"""Shared offline helpers for the P2 data backfill modules.

Task TASK-20261226-007 (P2 階段-B). This module contains only pure helpers
(date validation, month iteration, numeric cell parsing, +08:00 timestamps);
it never touches the network, the database, ``.env`` or the legacy workspace.

Conventions
-----------
- Dates are strict ``YYYY-MM-DD`` strings (validated through
  :func:`tw_gm.db.repository.validate_iso_date`).
- Timestamps (``fetched_at``) are ISO-8601 strings with a ``+08:00`` offset.
- A missing source cell becomes ``None`` (SQL NULL) -- never ``0``. Only an
  explicit non-numeric token raises, so a format change is never silently
  turned into "missing".
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

from tw_gm.db.repository import validate_iso_date

TAIPEI_TZ = dt.timezone(dt.timedelta(hours=8))

#: Tokens that the official sources use for "no observation". They become NULL.
MISSING_TOKENS: frozenset[str] = frozenset(
    {"", "--", "---", "N/A", "n/a", "NA", "null", "None", "nan", "除權息", "X"}
)

__all__ = [
    "MISSING_TOKENS",
    "TAIPEI_TZ",
    "default_data_version",
    "month_spans",
    "normalize_header",
    "now_taipei_iso",
    "parse_numeric_cell",
    "taipei_today",
    "validate_fetched_at",
]


def now_taipei_iso() -> str:
    """Current time as an ISO-8601 ``+08:00`` timestamp (seconds precision)."""
    return dt.datetime.now(TAIPEI_TZ).isoformat(timespec="seconds")


def taipei_today() -> str:
    """Today's date in Taipei (``YYYY-MM-DD``)."""
    return dt.datetime.now(TAIPEI_TZ).date().isoformat()


def default_data_version(prefix: str, *, today: str | None = None) -> str:
    """Default data version, e.g. ``backfill-20261227`` / ``twse_mfi94u-20261227``."""
    day = validate_iso_date(today or taipei_today(), what="today")
    return f"{prefix}-{day.replace('-', '')}"


def month_spans(start_date: str, end_date: str) -> list[tuple[int, int]]:
    """List ``(year, month)`` pairs covering ``[start_date, end_date]`` inclusively."""
    start = dt.date.fromisoformat(validate_iso_date(start_date, what="start_date"))
    end = dt.date.fromisoformat(validate_iso_date(end_date, what="end_date"))
    if start > end:
        raise ValueError(f"start_date {start.isoformat()} is after end_date {end.isoformat()}")
    months: list[tuple[int, int]] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append((year, month))
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1
    return months


def normalize_header(value: Any) -> str:
    """Normalise a source column header: drop all whitespace (incl. U+3000)."""
    return "".join(str(value).split())


def parse_numeric_cell(raw: Any, *, what: str) -> tuple[float | None, bool]:
    """Parse one source cell into ``(value, is_missing)``.

    Missing tokens (empty, ``--``, ``N/A`` ...) return ``(None, True)``; they are
    never coerced to ``0``. Anything else must be a finite number (commas are
    allowed) or a ``ValueError`` is raised -- a malformed cell is a source
    format problem, not a missing value.
    """
    if raw is None:
        return None, True
    if isinstance(raw, bool):
        raise ValueError(f"{what}: boolean is not a numeric cell ({raw!r})")
    if isinstance(raw, (int, float)):
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError(f"{what}: non-finite number ({raw!r})")
        return value, False
    text = str(raw).strip().replace(",", "")
    if text in MISSING_TOKENS:
        return None, True
    try:
        value = float(text)
    except ValueError as exc:
        raise ValueError(f"{what}: non-numeric value {raw!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"{what}: non-finite number ({raw!r})")
    return value, False


def validate_fetched_at(value: Any) -> str:
    """Validate a ``+08:00`` ISO-8601 timestamp string and return it stripped."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"fetched_at must be a non-empty +08:00 timestamp, got {value!r}")
    text = value.strip()
    if not text.endswith("+08:00"):
        raise ValueError(f"fetched_at must carry the +08:00 offset, got {value!r}")
    try:
        dt.datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"fetched_at is not a valid ISO-8601 timestamp: {value!r}") from exc
    return text
