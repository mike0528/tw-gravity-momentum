"""HTTP helper with polite rate-limiting, retries, and numeric parsing."""

from __future__ import annotations

import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def build_session(timeout_sec: int = 15) -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=0.6,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "POST"]),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
        }
    )
    session._default_timeout = timeout_sec  # type: ignore[attr-defined]
    return session


def parse_tw_number(val: Any) -> float | None:
    """Parse Taiwan formatted numeric strings (commas, '--', 'N/A', parentheses)."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").replace("%", "")
    if not s or s in {"--", "---", "N/A", "nan", "None", "除權息", "X"}:
        return None
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        return float(s)
    except ValueError:
        return None


def roc_to_iso_date(roc_str: str) -> str:
    """Convert ROC date like '113/05/20' or '1130520' to '2024-05-20'."""
    s = str(roc_str).strip()
    if "/" in s:
        parts = s.split("/")
        if len(parts) == 3:
            year = int(parts[0]) + 1911
            return f"{year:04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    if len(s) == 7 and s.isdigit():
        year = int(s[:3]) + 1911
        return f"{year:04d}-{int(s[3:5]):02d}-{int(s[5:7]):02d}"
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


def polite_sleep(seconds: float) -> None:
    if seconds > 0:
        time.sleep(seconds)
