"""Official TAIEX Total Return Index (發行量加權股價報酬指數) source for P2.

Task TASK-20261226-007 (SPEC §3.2). Source verified on 2026-12-27 (details and
limits in ``docs/P2_DATA_SOURCES.md``):

    GET https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U?response=json&date=YYYYMM01
    -> {"stat": "OK", "title": "115年12月 發行量加權股價報酬指數",
        "fields": ["日　期", "發行量加權股價報酬指數"],
        "data": [["115/12/01", "96,064.46"], ...]}

One request returns one calendar month of daily values (ROC dates, comma
formatted numbers). The official history starts at ROC 92/01 (2003-01); earlier
months are rejected by TWSE ("查詢日期小於92年1月，請重新查詢!").

Rules (SPEC §3.2, §7)
---------------------
- ``series_id`` is fixed to ``TAIEX_TOTAL_RETURN``. The price-only ``^TWII`` /
  ``TWII`` index (ex-dividend) is rejected and is never fetched, stored or used
  as a substitute.
- Missing values stay ``None`` (SQL NULL) and are flagged; they are never 0.
- ``data_version`` and ``fetched_at`` (+08:00) are explicit; re-running the same
  data version is an idempotent upsert through the existing
  :meth:`tw_gm.db.repository.MarketRepository.upsert_benchmark_series`
  (``benchmark_series`` table only; ``daily_prices`` / ``forward_ledger`` are
  never touched).
- One request per calendar month, with a polite sleep between requests.
- Dry-run fetches/parses/validates but writes nothing to the database (and does
  not create or open the database file).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Iterable

from tw_gm.data.backfill_common import (
    default_data_version,
    month_spans,
    normalize_header,
    now_taipei_iso,
    parse_numeric_cell,
    taipei_today,
    validate_fetched_at,
)
from tw_gm.data.base import build_session, polite_sleep, roc_to_iso_date
from tw_gm.db.repository import (
    FORBIDDEN_BENCHMARK_SERIES_IDS,
    TAIEX_TOTAL_RETURN_SERIES_ID,
    MarketRepository,
    validate_iso_date,
)

#: Source code stored in ``benchmark_series.source`` (documented in P2_DATA_SOURCES.md).
BENCHMARK_SOURCE = "twse_taiex_total_return"
#: Verified official endpoint (monthly history of 發行量加權股價報酬指數).
TWSE_MFI94U_URL = "https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U"
#: Official column name of the total-return index in the MFI94U response.
TOTAL_RETURN_FIELD = "發行量加權股價報酬指數"
#: Earliest month served by TWSE MFI94U: ROC 92/01 = 2003-01.
EARLIEST_START_DATE = "2003-01-01"
DEFAULT_SLEEP_SEC = 0.8
DEFAULT_TIMEOUT_SEC = 30
QUALITY_MISSING_SOURCE_VALUE = "missing_source_value"

__all__ = [
    "BENCHMARK_SOURCE",
    "DEFAULT_SLEEP_SEC",
    "DEFAULT_TIMEOUT_SEC",
    "EARLIEST_START_DATE",
    "TAIEX_TOTAL_RETURN_SERIES_ID",
    "TOTAL_RETURN_FIELD",
    "TWSE_MFI94U_URL",
    "TotalReturnSourceError",
    "backfill_benchmark",
    "build_benchmark_rows",
    "fetch_mfi94u_month",
    "fetch_taiex_total_return",
    "parse_mfi94u_month",
    "validate_benchmark_series_id",
]


class TotalReturnSourceError(ValueError):
    """Raised when the official total-return source fails or is malformed."""


def validate_benchmark_series_id(series_id: Any) -> str:
    """Validate the benchmark series id: only ``TAIEX_TOTAL_RETURN`` is accepted.

    ``^TWII`` / ``TWII`` (price index, ex-dividend) raise ``ValueError``; any
    other id is rejected too because the official MFI94U source is exactly the
    TAIEX total-return index and nothing else.
    """
    if not isinstance(series_id, str) or not series_id.strip():
        raise ValueError(f"series_id must be a non-empty string, got {series_id!r}")
    sid = series_id.strip()
    if sid in FORBIDDEN_BENCHMARK_SERIES_IDS:
        raise ValueError(
            f"series_id {sid!r} is a price-only index (ex-dividend); it must not be stored "
            "as TAIEX_TOTAL_RETURN or any total-return benchmark series"
        )
    if sid != TAIEX_TOTAL_RETURN_SERIES_ID:
        raise ValueError(
            f"series_id {sid!r} is not supported by the official MFI94U source; "
            f"only {TAIEX_TOTAL_RETURN_SERIES_ID!r} is allowed"
        )
    return sid


def parse_mfi94u_month(payload: Any, *, year: int, month: int) -> list[dict[str, Any]]:
    """Parse one month of the official MFI94U response into normalised rows.

    Returns rows ``{"trade_date": "YYYY-MM-DD", "value": float|None,
    "quality_flags": [..]}`` sorted by ``trade_date``. Raises
    :class:`TotalReturnSourceError` for a non-``OK`` stat, missing columns,
    malformed rows, invalid/impossible/out-of-month dates, duplicate dates or
    non-numeric values (never silently drops or coerces to 0).
    """
    ym = f"{year:04d}-{month:02d}"
    if not isinstance(payload, dict):
        raise TotalReturnSourceError(f"{ym}: unexpected payload type {type(payload).__name__}")
    stat = str(payload.get("stat", "")).strip()
    if stat != "OK":
        raise TotalReturnSourceError(f"{ym}: TWSE returned stat={stat!r} (expected 'OK')")
    fields = payload.get("fields")
    data = payload.get("data")
    if not isinstance(fields, list) or not isinstance(data, list):
        raise TotalReturnSourceError(f"{ym}: payload is missing 'fields'/'data' lists")
    norm = [normalize_header(f) for f in fields]
    if "日期" not in norm:
        raise TotalReturnSourceError(f"{ym}: missing date column '日期' in fields {fields!r}")
    if TOTAL_RETURN_FIELD not in norm:
        raise TotalReturnSourceError(
            f"{ym}: missing total-return column {TOTAL_RETURN_FIELD!r} in fields {fields!r}"
        )
    date_idx = norm.index("日期")
    value_idx = norm.index(TOTAL_RETURN_FIELD)

    rows: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for i, raw in enumerate(data):
        if not isinstance(raw, (list, tuple)) or len(raw) <= max(date_idx, value_idx):
            raise TotalReturnSourceError(f"{ym}: row {i} is malformed: {raw!r}")
        raw_date = str(raw[date_idx]).strip()
        if not raw_date:
            raise TotalReturnSourceError(f"{ym}: row {i} has an empty date")
        try:
            trade_date = validate_iso_date(roc_to_iso_date(raw_date), what=f"{ym} row {i} date")
        except ValueError as exc:
            raise TotalReturnSourceError(f"{ym}: row {i} invalid date {raw_date!r}: {exc}") from exc
        if trade_date[:7] != ym:
            raise TotalReturnSourceError(
                f"{ym}: row {i} date {trade_date} is outside the requested month"
            )
        if trade_date in seen:
            raise TotalReturnSourceError(
                f"{ym}: duplicate trade_date {trade_date} (rows {seen[trade_date]} and {i})"
            )
        seen[trade_date] = i
        try:
            value, missing = parse_numeric_cell(raw[value_idx], what=f"{ym} row {i} value")
        except ValueError as exc:
            raise TotalReturnSourceError(f"{ym}: {exc}") from exc
        flags = [QUALITY_MISSING_SOURCE_VALUE] if missing else []
        rows.append({"trade_date": trade_date, "value": value, "quality_flags": flags})
    rows.sort(key=lambda r: r["trade_date"])
    return rows


def fetch_mfi94u_month(
    session: Any, year: int, month: int, *, timeout_sec: int = DEFAULT_TIMEOUT_SEC
) -> Any:
    """Fetch the raw MFI94U JSON payload for one calendar month."""
    params = {"response": "json", "date": f"{year:04d}{month:02d}01"}
    try:
        resp = session.get(TWSE_MFI94U_URL, params=params, timeout=timeout_sec)
        resp.raise_for_status()
    except Exception as exc:  # requests.RequestException and friends
        raise TotalReturnSourceError(
            f"{year:04d}-{month:02d}: TWSE MFI94U request failed: {type(exc).__name__}: {exc}"
        ) from exc
    try:
        return resp.json()
    except ValueError as exc:
        raise TotalReturnSourceError(f"{year:04d}-{month:02d}: TWSE MFI94U response is not JSON") from exc


def fetch_taiex_total_return(
    start_date: str,
    end_date: str,
    *,
    session: Any | None = None,
    sleep_sec: float = DEFAULT_SLEEP_SEC,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
    """Fetch the official daily total-return series for ``[start_date, end_date]``.

    Returns ``(rows, errors, meta)``. Rows are filtered to the requested date
    range and sorted; one failed month is recorded in ``errors`` and does not
    stop the other months. Nothing is written to any database here.
    """
    start = validate_iso_date(start_date, what="start_date")
    end = validate_iso_date(end_date, what="end_date")
    if start < EARLIEST_START_DATE:
        raise ValueError(
            f"start_date {start} is before the earliest official MFI94U month "
            f"({EARLIEST_START_DATE}, ROC 92/01)"
        )
    months = month_spans(start, end)
    sess = session if session is not None else build_session(timeout_sec=timeout_sec)

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: dict[str, str] = {}
    months_ok = 0
    months_failed = 0
    for year, month in months:
        polite_sleep(sleep_sec)
        try:
            payload = fetch_mfi94u_month(sess, year, month, timeout_sec=timeout_sec)
            parsed = parse_mfi94u_month(payload, year=year, month=month)
        except TotalReturnSourceError as exc:
            errors.append(str(exc))
            months_failed += 1
            continue
        except Exception as exc:  # defensive: one failed month never aborts the run
            errors.append(f"{year:04d}-{month:02d}: unexpected error {type(exc).__name__}: {exc}")
            months_failed += 1
            continue
        months_ok += 1
        for row in parsed:
            trade_date = row["trade_date"]
            if trade_date < start or trade_date > end:
                continue
            if trade_date in seen:
                errors.append(
                    f"duplicate trade_date {trade_date} returned in months {seen[trade_date]} "
                    f"and {year:04d}-{month:02d}"
                )
                continue
            seen[trade_date] = f"{year:04d}-{month:02d}"
            rows.append(row)
    rows.sort(key=lambda r: r["trade_date"])
    meta = {
        "months_requested": len(months),
        "months_ok": months_ok,
        "months_failed": months_failed,
        "requested_start": start,
        "requested_end": end,
    }
    return rows, errors, meta


def build_benchmark_rows(
    parsed_rows: Iterable[dict[str, Any]],
    *,
    data_version: str,
    fetched_at: str,
    source: str = BENCHMARK_SOURCE,
    series_id: str = TAIEX_TOTAL_RETURN_SERIES_ID,
) -> list[dict[str, Any]]:
    """Turn parsed total-return rows into ``benchmark_series`` upsert rows.

    Validates the series id (``^TWII`` / ``TWII`` rejected), the source,
    ``data_version`` and the ``+08:00`` ``fetched_at`` timestamp. ``value``
    stays ``None`` when the source cell was missing; it is never set to 0.
    """
    sid = validate_benchmark_series_id(series_id)
    if not isinstance(source, str) or not source.strip():
        raise ValueError(f"source must be a non-empty string, got {source!r}")
    if not isinstance(data_version, str) or not data_version.strip():
        raise ValueError(f"data_version must be a non-empty string, got {data_version!r}")
    fetched = validate_fetched_at(fetched_at)
    out: list[dict[str, Any]] = []
    for i, row in enumerate(parsed_rows):
        trade_date = validate_iso_date(row.get("trade_date"), what=f"row {i} trade_date")
        value = row.get("value")
        if value is not None:
            if isinstance(value, bool):
                raise ValueError(f"row {i} ({trade_date}): boolean value is not a price index value")
            try:
                value = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"row {i} ({trade_date}): non-numeric value {value!r}") from exc
            if not math.isfinite(value):
                raise ValueError(f"row {i} ({trade_date}): non-finite value {value!r}")
        flags = row.get("quality_flags") or []
        if not isinstance(flags, (list, tuple)):
            raise ValueError(f"row {i} ({trade_date}): quality_flags must be a list, got {flags!r}")
        out.append(
            {
                "series_id": sid,
                "trade_date": trade_date,
                "value": value,
                "source": source.strip(),
                "data_version": data_version.strip(),
                "fetched_at": fetched,
                "quality_flags_json": json.dumps(list(flags), ensure_ascii=False),
            }
        )
    out.sort(key=lambda r: r["trade_date"])
    return out


def backfill_benchmark(
    db_path: str | Path,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    dry_run: bool = False,
    data_version: str | None = None,
    fetched_at: str | None = None,
    series_id: str = TAIEX_TOTAL_RETURN_SERIES_ID,
    session: Any | None = None,
    sleep_sec: float = DEFAULT_SLEEP_SEC,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    report_out: str | Path | None = None,
) -> dict[str, Any]:
    """Fetch the official TAIEX total-return series and upsert it to ``benchmark_series``.

    Returns the JSON-serialisable report required by SPEC §3.2 (``ok``,
    ``mode``, ``source``, ``series_id``, ``rows_fetched``, ``rows_written``,
    ``date_range``, ``errors``, ``dry_run``, ``report_out`` plus extras).
    With ``dry_run=True`` the database is neither opened nor written.
    """
    sid = validate_benchmark_series_id(series_id)
    start = validate_iso_date(start_date or EARLIEST_START_DATE, what="start_date")
    end = validate_iso_date(end_date or taipei_today(), what="end_date")
    if start > end:
        raise ValueError(f"start_date {start} is after end_date {end}")
    if start < EARLIEST_START_DATE:
        raise ValueError(
            f"start_date {start} is before the earliest official MFI94U month ({EARLIEST_START_DATE})"
        )
    fetched = validate_fetched_at(fetched_at) if fetched_at else now_taipei_iso()
    version = (data_version or "").strip() or default_data_version("twse_mfi94u", today=fetched[:10])
    db = Path(db_path)
    report: dict[str, Any] = {
        "ok": False,
        "status": "FAILED",
        "mode": "benchmark",
        "db": str(db),
        "source": BENCHMARK_SOURCE,
        "series_id": sid,
        "data_version": version,
        "fetched_at": fetched,
        "dry_run": bool(dry_run),
        "requested_start": start,
        "requested_end": end,
        "rows_fetched": 0,
        "rows_written": 0,
        "date_range": {"start": None, "end": None},
        "months_requested": 0,
        "months_ok": 0,
        "months_failed": 0,
        "errors": [],
        "notes": [],
        "report_out": str(report_out) if report_out else None,
    }

    if not dry_run and not db.is_file():
        report["errors"].append(f"db_missing: database file not found: {db}")
        return report

    rows, errors, meta = fetch_taiex_total_return(
        start, end, session=session, sleep_sec=sleep_sec, timeout_sec=timeout_sec
    )
    report["errors"].extend(errors)
    report["months_requested"] = meta["months_requested"]
    report["months_ok"] = meta["months_ok"]
    report["months_failed"] = meta["months_failed"]
    report["rows_fetched"] = len(rows)

    built: list[dict[str, Any]] = []
    try:
        built = build_benchmark_rows(rows, data_version=version, fetched_at=fetched, series_id=sid)
    except ValueError as exc:
        report["errors"].append(f"row_build_failed: {exc}")
    if built:
        dates = [r["trade_date"] for r in built]
        report["date_range"] = {"start": dates[0], "end": dates[-1]}
    elif not report["errors"]:
        report["notes"].append(f"no_rows_in_range: TWSE MFI94U returned no rows between {start} and {end}")

    if dry_run:
        report["rows_written"] = 0
    elif built:
        try:
            repo = MarketRepository(db)
            report["rows_written"] = repo.upsert_benchmark_series(built)
        except Exception as exc:  # sqlite / repository validation failure
            report["errors"].append(f"db_write_failed: {type(exc).__name__}: {exc}")
            report["rows_written"] = 0

    report["ok"] = not report["errors"]
    if report["ok"]:
        report["status"] = "OK"
    elif report["rows_written"] > 0 or (dry_run and report["rows_fetched"] > 0):
        report["status"] = "PARTIAL"
    else:
        report["status"] = "FAILED"
    return report
