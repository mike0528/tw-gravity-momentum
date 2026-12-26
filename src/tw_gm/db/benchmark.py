"""Benchmark series helpers: normalised CSV parsing and storage (offline only).

This module never touches the network. It parses a *normalised* CSV file
(``trade_date`` in ``YYYY-MM-DD`` plus ``value``) and stores it into the
``benchmark_series`` table through :class:`~tw_gm.db.repository.MarketRepository`.

Series convention
-----------------
- ``TAIEX_TOTAL_RETURN``: 臺灣證券交易所發行量加權股價報酬指數（含息）。
- ``^TWII`` / ``TWII`` (price index, ex-dividend) are rejected: they must never be
  stored as, or mixed into, a total-return benchmark series.

Actual historical backfill from official sources is out of scope for this module;
it only defines the storage contract.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from tw_gm.db.repository import (
    FORBIDDEN_BENCHMARK_SERIES_IDS,
    TAIEX_TOTAL_RETURN_SERIES_ID,
    MarketRepository,
    validate_iso_date,
)

BENCHMARK_CSV_REQUIRED_COLUMNS: tuple[str, ...] = ("trade_date", "value")

__all__ = [
    "BENCHMARK_CSV_REQUIRED_COLUMNS",
    "BenchmarkCsvError",
    "TAIEX_TOTAL_RETURN_SERIES_ID",
    "load_benchmark_series",
    "parse_benchmark_csv",
    "upsert_benchmark_series",
]


class BenchmarkCsvError(ValueError):
    """Raised when a benchmark CSV is malformed (missing column, bad date, duplicate...)."""


def _validate_series_id(series_id: Any) -> str:
    if not isinstance(series_id, str) or not series_id.strip():
        raise ValueError("series_id must be a non-empty string")
    series_id = series_id.strip()
    if series_id in FORBIDDEN_BENCHMARK_SERIES_IDS:
        raise ValueError(
            f"series_id {series_id!r} is a price-only index (ex-dividend); "
            "it must not be used for benchmark_series or as a total-return series"
        )
    return series_id


def _parse_value(raw: str, *, line_no: int, trade_date: str) -> float | None:
    text = (raw or "").strip()
    if text == "":
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise BenchmarkCsvError(
            f"line {line_no} ({trade_date}): value {raw!r} is not numeric and not empty; "
            "missing values must be left empty (stored as NULL, never 0)"
        ) from exc


def parse_benchmark_csv(
    path: str | Path,
    series_id: str,
    source: str,
    data_version: str,
    fetched_at: str,
) -> list[dict[str, Any]]:
    """Parse a normalised benchmark CSV into rows ready for ``upsert_benchmark_series``.

    The CSV must contain at least ``trade_date`` (``YYYY-MM-DD``) and ``value``
    columns. Extra columns are ignored. An empty ``value`` cell becomes ``None``
    (SQL NULL); it is never replaced by 0. Malformed input raises
    :class:`BenchmarkCsvError` (a ``ValueError``) instead of silently dropping or
    overwriting rows:

    - missing required column(s)
    - invalid / impossible ``trade_date``
    - non-numeric ``value``
    - duplicated ``trade_date``

    Returns rows sorted by ``trade_date``.
    """
    series_id = _validate_series_id(series_id)
    for name, value in (("source", source), ("data_version", data_version), ("fetched_at", fetched_at)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a non-empty string")

    csv_path = Path(path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"benchmark CSV not found: {csv_path}")

    rows: list[dict[str, Any]] = []
    seen_dates: dict[str, int] = {}
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames
        if not header:
            raise BenchmarkCsvError(f"{csv_path.name}: empty CSV (missing header row)")
        header_norm = [(h or "").strip() for h in header]
        missing = [c for c in BENCHMARK_CSV_REQUIRED_COLUMNS if c not in header_norm]
        if missing:
            raise BenchmarkCsvError(
                f"{csv_path.name}: missing required column(s) {missing}; expected at least {list(BENCHMARK_CSV_REQUIRED_COLUMNS)}"
            )
        # Map stripped header names back to the raw header keys (tolerates stray spaces).
        key_by_norm = {norm: raw for norm, raw in zip(header_norm, header)}

        for raw_row in reader:
            line_no = reader.line_num
            raw_date = raw_row.get(key_by_norm["trade_date"])
            if raw_date is None or not str(raw_date).strip():
                raise BenchmarkCsvError(f"line {line_no}: trade_date is empty")
            try:
                trade_date = validate_iso_date(str(raw_date).strip(), what=f"line {line_no} trade_date")
            except ValueError as exc:
                raise BenchmarkCsvError(str(exc)) from exc
            if trade_date in seen_dates:
                raise BenchmarkCsvError(
                    f"line {line_no}: duplicate trade_date {trade_date} (first seen on line {seen_dates[trade_date]}); "
                    "refusing to silently overwrite"
                )
            seen_dates[trade_date] = line_no
            value = _parse_value(raw_row.get(key_by_norm["value"]) or "", line_no=line_no, trade_date=trade_date)
            rows.append(
                {
                    "series_id": series_id,
                    "trade_date": trade_date,
                    "value": value,
                    "source": source.strip(),
                    "data_version": data_version.strip(),
                    "fetched_at": fetched_at.strip(),
                    "quality_flags_json": "[]",
                }
            )

    rows.sort(key=lambda r: r["trade_date"])
    return rows


def upsert_benchmark_series(repo: MarketRepository, rows: Iterable[dict[str, Any]] | pd.DataFrame) -> int:
    """Write parsed benchmark rows into ``benchmark_series`` (delegates to the repository)."""
    return repo.upsert_benchmark_series(rows)


def load_benchmark_series(
    repo: MarketRepository,
    series_id: str,
    start_date: str | None = None,
    end_date: str | None = None,
    source: str | None = None,
    data_version: str | None = None,
) -> pd.DataFrame:
    """Read one benchmark series from ``benchmark_series`` (delegates to the repository)."""
    return repo.load_benchmark_series(
        series_id=series_id,
        start_date=start_date,
        end_date=end_date,
        source=source,
        data_version=data_version,
    )
