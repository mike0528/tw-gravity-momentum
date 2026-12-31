"""Read-only wide price panel built from ``price_observations`` (P2-C-2 stage 1).

``load_price_panel`` assembles a wide ``(ticker, trade_date)`` table from the
versioned ``price_observations`` table only:

- ``basis`` and ``data_version`` are mandatory (no guessing, no "latest");
- observations are aligned to the official trading calendar stored in
  ``benchmark_series`` (``TAIEX_TOTAL_RETURN`` by default); observation dates
  outside the official calendar never enter the panel;
- calendar dates without an observation keep ``NaN`` (never ``0``, never
  substituted from another basis or from legacy ``daily_prices``);
- multiple rows for the same ``(ticker, trade_date, field)`` (same basis and
  ``data_version``, different ``source``) are merged when all non-NULL values
  are float-exact equal; conflicting non-NULL values raise ``ValueError``;
- the functions only execute SELECT statements and never commit or write.

The legacy ``daily_prices`` table is never read here (no fallback). Existing
``repository.py`` behaviour is untouched; constants and ``validate_iso_date``
are reused from there.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Iterable, Sequence

import pandas as pd

from tw_gm.db.repository import (
    FORBIDDEN_BENCHMARK_SERIES_IDS,
    PRICE_OBSERVATION_BASES,
    PRICE_OBSERVATION_FIELDS,
    TAIEX_TOTAL_RETURN_SERIES_ID,
    validate_iso_date,
)

__all__ = ["official_trading_calendar", "load_price_panel"]

def _validate_series_id(series_id: Any) -> str:
    """Validate a benchmark series id used as the official trading calendar."""
    if not isinstance(series_id, str) or not series_id.strip():
        raise ValueError(f"series_id must be a non-empty string, got {series_id!r}")
    sid = series_id.strip()
    if sid in FORBIDDEN_BENCHMARK_SERIES_IDS:
        raise ValueError(
            f"series_id {sid!r} is a price-only index (ex-dividend) and must not be used "
            "as the official trading calendar"
        )
    return sid


def official_trading_calendar(
    conn: sqlite3.Connection,
    series_id: str = TAIEX_TOTAL_RETURN_SERIES_ID,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[str]:
    """Return sorted distinct ``trade_date`` values from ``benchmark_series``.

    Only ``benchmark_series`` is queried. Price-only index ids (``^TWII``,
    ``TWII``) are rejected with ``ValueError``. ``start_date`` / ``end_date``
    are validated with ``validate_iso_date``; an empty result returns ``[]``.
    """
    sid = _validate_series_id(series_id)
    clauses = ["series_id = ?"]
    params: list[Any] = [sid]
    if start_date is not None:
        clauses.append("trade_date >= ?")
        params.append(validate_iso_date(start_date, what="start_date"))
    if end_date is not None:
        clauses.append("trade_date <= ?")
        params.append(validate_iso_date(end_date, what="end_date"))
    sql = (
        "SELECT DISTINCT trade_date FROM benchmark_series "
        f"WHERE {' AND '.join(clauses)} ORDER BY trade_date ASC"
    )
    rows = conn.execute(sql, params).fetchall()
    return [str(r[0]) for r in rows if r[0] is not None]


def _validate_fields(fields: Any) -> tuple[str, ...]:
    """Return the requested fields in standard ``open/high/low/close`` order."""
    if fields is None or isinstance(fields, (str, bytes)):
        raise ValueError(
            "fields must be a non-empty subset of "
            f"{PRICE_OBSERVATION_FIELDS}, got {fields!r}"
        )
    try:
        requested = list(fields)
    except TypeError as exc:
        raise ValueError(
            f"fields must be an iterable of field names from {PRICE_OBSERVATION_FIELDS}, got {fields!r}"
        ) from exc
    if not requested:
        raise ValueError(f"fields must not be empty; expected a subset of {PRICE_OBSERVATION_FIELDS}")
    seen: set[str] = set()
    for field in requested:
        if not isinstance(field, str) or field not in PRICE_OBSERVATION_FIELDS:
            raise ValueError(
                f"invalid field {field!r}; expected one of {PRICE_OBSERVATION_FIELDS}"
            )
        if field in seen:
            raise ValueError(f"duplicate field {field!r} in fields {requested!r}")
        seen.add(field)
    return tuple(f for f in PRICE_OBSERVATION_FIELDS if f in seen)


def _normalize_tickers(tickers: Any) -> list[str] | None:
    """``None`` stays ``None``; otherwise dedupe + sort the given ticker list."""
    if tickers is None:
        return None
    if isinstance(tickers, str):
        raw: list[Any] = [tickers]
    else:
        try:
            raw = list(tickers)
        except TypeError as exc:
            raise ValueError(f"tickers must be None or an iterable of ticker strings, got {tickers!r}") from exc
    normalized: list[str] = []
    seen: set[str] = set()
    for ticker in raw:
        if not isinstance(ticker, str) or not ticker.strip():
            raise ValueError(f"invalid ticker {ticker!r}; expected a non-empty string")
        text = ticker.strip()
        if text not in seen:
            seen.add(text)
            normalized.append(text)
    return sorted(normalized)


def _empty_panel(
    ordered_fields: Sequence[str], basis: str | None, data_version: str | None
) -> pd.DataFrame:
    columns = ["ticker", "trade_date", *ordered_fields, "basis", "data_version"]
    data: dict[str, pd.Series] = {
        "ticker": pd.Series(dtype="object"),
        "trade_date": pd.Series(dtype="object"),
    }
    for field in ordered_fields:
        data[field] = pd.Series(dtype="float64")
    data["basis"] = pd.Series(dtype="object")
    data["data_version"] = pd.Series(dtype="object")
    return pd.DataFrame(data, columns=columns)


def load_price_panel(
    conn: sqlite3.Connection,
    *,
    basis: str | None = None,
    data_version: str | None = None,
    fields: Iterable[str] = ("open", "high", "low", "close"),
    tickers: Iterable[str] | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    series_id: str = TAIEX_TOTAL_RETURN_SERIES_ID,
) -> pd.DataFrame:
    """Build a read-only wide price panel from ``price_observations``.

    Parameters
    ----------
    conn:
        Open ``sqlite3.Connection``. Only SELECT statements are executed; the
        function never writes or commits.
    basis:
        Mandatory keyword. Must be ``"raw"`` or ``"adjusted"``
        (``repository.PRICE_OBSERVATION_BASES``); ``None`` or anything else
        raises ``ValueError`` (no guessing, no default).
    data_version:
        Mandatory keyword. Must be a non-empty string; no "latest" default.
    fields:
        Non-empty, duplicate-free subset of ``("open", "high", "low", "close")``.
        Output columns follow the standard open/high/low/close order.
    tickers:
        ``None`` -> distinct tickers actually present for this basis +
        ``data_version`` within the date range (sorted). Given -> dedupe + sort.
    start_date / end_date:
        Optional ``YYYY-MM-DD`` bounds. When omitted, the range defaults to the
        min/max ``trade_date`` of the matching observations (within the other
        bound and ticker filter). No observations -> empty DataFrame.
    series_id:
        Benchmark series id used as the official trading calendar.

    The panel grid is ``tickers x official calendar dates`` in
    ``[start_date, end_date]``. Observation dates outside the official calendar
    are excluded. Missing observations and NULL values are ``NaN`` (never 0).
    Conflicting non-NULL values for the same ``(ticker, trade_date, field)``
    raise ``ValueError``.
    """
    if not isinstance(basis, str) or basis not in PRICE_OBSERVATION_BASES:
        raise ValueError(
            f"basis is required and must be one of {PRICE_OBSERVATION_BASES}; got {basis!r} "
            "(no guessing, no default)"
        )
    if not isinstance(data_version, str) or not data_version.strip():
        raise ValueError(
            f"data_version is required and must be a non-empty string; got {data_version!r} "
            "(no default 'latest')"
        )
    dv = data_version.strip()
    ordered_fields = _validate_fields(fields)
    sid = _validate_series_id(series_id)
    start = validate_iso_date(start_date, what="start_date") if start_date is not None else None
    end = validate_iso_date(end_date, what="end_date") if end_date is not None else None
    normalized_tickers = _normalize_tickers(tickers)
    if normalized_tickers is not None and not normalized_tickers:
        return _empty_panel(ordered_fields, basis, dv)

    base_clauses = ["basis = ?", "data_version = ?"]
    base_params: list[Any] = [basis, dv]
    ticker_clause = ""
    ticker_params: list[Any] = []
    if normalized_tickers is not None:
        placeholders = ",".join(["?"] * len(normalized_tickers))
        ticker_clause = f" AND ticker IN ({placeholders})"
        ticker_params = list(normalized_tickers)

    # Resolve default date range from the matching observations (min/max trade_date).
    if start is None or end is None:
        clauses = list(base_clauses)
        params = list(base_params)
        if start is not None:
            clauses.append("trade_date >= ?")
            params.append(start)
        if end is not None:
            clauses.append("trade_date <= ?")
            params.append(end)
        sql = (
            "SELECT MIN(trade_date), MAX(trade_date) FROM price_observations "
            f"WHERE {' AND '.join(clauses)}{ticker_clause}"
        )
        row = conn.execute(sql, params + ticker_params).fetchone()
        if row is None or row[0] is None or row[1] is None:
            return _empty_panel(ordered_fields, basis, dv)
        if start is None:
            start = validate_iso_date(str(row[0]), what="observation trade_date")
        if end is None:
            end = validate_iso_date(str(row[1]), what="observation trade_date")
    assert start is not None and end is not None

    calendar = official_trading_calendar(conn, series_id=sid, start_date=start, end_date=end)
    if not calendar:
        return _empty_panel(ordered_fields, basis, dv)

    if normalized_tickers is None:
        sql = (
            "SELECT DISTINCT ticker FROM price_observations "
            f"WHERE {' AND '.join(base_clauses)} AND trade_date >= ? AND trade_date <= ? "
            "ORDER BY ticker ASC"
        )
        rows = conn.execute(sql, base_params + [start, end]).fetchall()
        panel_tickers = sorted(str(r[0]) for r in rows)
    else:
        panel_tickers = list(normalized_tickers)
    if not panel_tickers:
        return _empty_panel(ordered_fields, basis, dv)

    field_placeholders = ",".join(["?"] * len(ordered_fields))
    clauses = [
        "basis = ?",
        "data_version = ?",
        f"field IN ({field_placeholders})",
        "trade_date >= ?",
        "trade_date <= ?",
        (
            "trade_date IN (SELECT DISTINCT trade_date FROM benchmark_series "
            "WHERE series_id = ? AND trade_date >= ? AND trade_date <= ?)"
        ),
    ]
    params = [basis, dv, *ordered_fields, start, end, sid, start, end]
    if normalized_tickers is not None:
        clauses.append(f"ticker IN ({','.join(['?'] * len(normalized_tickers))})")
        params.extend(normalized_tickers)
    sql = (
        "SELECT ticker, trade_date, field, COUNT(value) AS n_values, "
        "MIN(value) AS min_value, MAX(value) AS max_value "
        f"FROM price_observations WHERE {' AND '.join(clauses)} "
        "GROUP BY ticker, trade_date, field"
    )
    agg_rows = conn.execute(sql, params).fetchall()

    conflicts: list[tuple[str, str, str]] = []
    values_by_field: dict[str, list[tuple[str, str, float]]] = {f: [] for f in ordered_fields}
    for ticker, trade_date, field, n_values, min_value, max_value in agg_rows:
        field_name = str(field)
        if field_name not in values_by_field:
            continue
        if n_values and n_values > 0 and min_value is not None:
            if max_value is not None and min_value != max_value:
                conflicts.append((str(ticker), str(trade_date), field_name))
            else:
                values_by_field[field_name].append((str(ticker), str(trade_date), float(min_value)))
    if conflicts:
        conflicts.sort()
        preview = ", ".join(f"{t}/{d}/{f}" for t, d, f in conflicts[:20])
        suffix = f" (+{len(conflicts) - 20} more)" if len(conflicts) > 20 else ""
        raise ValueError(
            f"conflicting values for basis={basis!r} data_version={dv!r} at "
            f"(ticker, trade_date, field): {preview}{suffix}"
        )

    index = pd.MultiIndex.from_product([panel_tickers, calendar], names=["ticker", "trade_date"])
    data: dict[str, Any] = {
        "ticker": index.get_level_values("ticker").to_numpy(),
        "trade_date": index.get_level_values("trade_date").to_numpy(),
    }
    for field in ordered_fields:
        entries = values_by_field[field]
        if entries:
            pair_index = pd.MultiIndex.from_arrays(
                [[e[0] for e in entries], [e[1] for e in entries]]
            )
            series = pd.Series([e[2] for e in entries], index=pair_index, dtype="float64")
            data[field] = series.reindex(index).to_numpy(dtype="float64")
        else:
            data[field] = pd.Series(index=index, dtype="float64").to_numpy(dtype="float64")
    data["basis"] = basis
    data["data_version"] = dv
    columns = ["ticker", "trade_date", *ordered_fields, "basis", "data_version"]
    return pd.DataFrame(data, columns=columns)
