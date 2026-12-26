"""Coverage inventory: per-table, per-field data availability for the local SQLite DB.

``generate_coverage(conn)`` returns a list of row dicts with the fixed columns
``table_name,ticker_or_series,field,first_date,last_date,row_count,non_null_count,coverage_pct,status,note``.

Rules
-----
- ``coverage_pct = non_null_count / row_count * 100`` (rounded to 2 decimals).
  When ``row_count`` is 0 the value is left empty and the ``note`` says so.
- ``status`` is one of ``OK`` / ``PARTIAL`` / ``EMPTY`` / ``MISSING``:
  ``row_count == 0`` -> ``MISSING``; ``non_null_count == 0`` -> ``EMPTY``;
  ``non_null_count == row_count`` -> ``OK``; otherwise ``PARTIAL``.
- Default values are not observations: ``daily_chips.day_trade_ratio`` and
  ``daily_chips.gov_bank_est_net`` only count rows that are non-NULL **and** not 0
  (the schema default is 0.0), so all-default columns are reported as ``EMPTY``.
- Legacy ``daily_prices`` is reported as-is; its price columns have an unknown
  raw/adjusted basis (noted in the ``note`` column).
- ``price_observations`` is grouped by ``(ticker, field, basis, source, data_version)``
  with the grouping metadata written in ``note``; missing field/basis combinations
  inside a present group are reported as ``MISSING``.
- ``benchmark_series`` is grouped by ``(series_id, source, data_version)`` and the
  expected total-return series ``TAIEX_TOTAL_RETURN`` is reported ``MISSING`` when
  absent (``^TWII`` price index is never a substitute).

The module is offline and read-only: it only runs SELECT queries.
"""

from __future__ import annotations

import csv
import sqlite3
from dataclasses import dataclass, field as dataclass_field
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

from tw_gm.db.repository import (
    PRICE_OBSERVATION_FIELDS,
    TAIEX_TOTAL_RETURN_SERIES_ID,
)

COVERAGE_COLUMNS: tuple[str, ...] = (
    "table_name",
    "ticker_or_series",
    "field",
    "first_date",
    "last_date",
    "row_count",
    "non_null_count",
    "coverage_pct",
    "status",
    "note",
)

STATUS_OK = "OK"
STATUS_PARTIAL = "PARTIAL"
STATUS_EMPTY = "EMPTY"
STATUS_MISSING = "MISSING"

#: Benchmark series that should exist for a complete market benchmark; reported
#: ``MISSING`` when the table has no rows for them.
EXPECTED_BENCHMARK_SERIES: tuple[str, ...] = (TAIEX_TOTAL_RETURN_SERIES_ID,)

_EMPTY_PCT_NOTE = "row_count=0（無資料列），coverage_pct 未定義"


@dataclass(frozen=True)
class FieldSpec:
    name: str
    #: Value that means "not observed" for this column (e.g. schema DEFAULT 0.0).
    default_sentinel: float | None = None
    note: str = ""


@dataclass(frozen=True)
class TickerTableSpec:
    table: str
    key_col: str
    date_col: str
    fields: tuple[FieldSpec, ...] = dataclass_field(default_factory=tuple)


_PRICE_BASIS_NOTE = "舊 daily_prices 未區分 raw/adjusted（basis unknown）"
_CHIPS_DEFAULT_NOTE = "DEFAULT 0 不計為觀測值（僅計非 NULL 且非 0）"

TICKER_TABLE_SPECS: tuple[TickerTableSpec, ...] = (
    TickerTableSpec(
        table="daily_prices",
        key_col="ticker",
        date_col="trade_date",
        fields=(
            FieldSpec("open", note=_PRICE_BASIS_NOTE),
            FieldSpec("high", note=_PRICE_BASIS_NOTE),
            FieldSpec("low", note=_PRICE_BASIS_NOTE),
            FieldSpec("close", note=_PRICE_BASIS_NOTE),
            FieldSpec("volume"),
            FieldSpec("turnover_twd"),
            FieldSpec("pe_ratio"),
            FieldSpec("pb_ratio"),
            FieldSpec("dividend_yield"),
        ),
    ),
    TickerTableSpec(
        table="daily_chips",
        key_col="ticker",
        date_col="trade_date",
        fields=(
            FieldSpec("foreign_net"),
            FieldSpec("trust_net"),
            FieldSpec("dealer_net"),
            FieldSpec("margin_balance"),
            FieldSpec("margin_change"),
            FieldSpec("short_balance"),
            FieldSpec("day_trade_ratio", default_sentinel=0.0, note=_CHIPS_DEFAULT_NOTE),
            FieldSpec("gov_bank_est_net", default_sentinel=0.0, note=_CHIPS_DEFAULT_NOTE),
        ),
    ),
    TickerTableSpec(
        table="monthly_revenues",
        key_col="ticker",
        date_col="rev_month",
        fields=(
            FieldSpec("revenue"),
            FieldSpec("yoy_pct"),
            FieldSpec("mom_pct"),
        ),
    ),
    TickerTableSpec(
        table="quarterly_financials",
        key_col="ticker",
        date_col="fiscal_quarter",
        fields=(
            FieldSpec("eps"),
            FieldSpec("bvps"),
            FieldSpec("gross_margin"),
            FieldSpec("op_margin"),
            FieldSpec("net_margin"),
            FieldSpec("roe"),
            FieldSpec("asset_turnover"),
            FieldSpec("equity_multiplier"),
            FieldSpec("fcf_per_share"),
            FieldSpec("debt_ratio"),
        ),
    ),
)

_MACRO_NOTE_BY_SERIES = {
    "^TWII": "價格指數（不含股利），非含息報酬指數；不得替代 TAIEX_TOTAL_RETURN",
}


def _status(row_count: int, non_null_count: int) -> str:
    if row_count <= 0:
        return STATUS_MISSING
    if non_null_count <= 0:
        return STATUS_EMPTY
    if non_null_count >= row_count:
        return STATUS_OK
    return STATUS_PARTIAL


def _make_row(
    *,
    table_name: str,
    ticker_or_series: str,
    field: str,
    first_date: Any,
    last_date: Any,
    row_count: int,
    non_null_count: int,
    note: str = "",
) -> dict[str, Any]:
    row_count = int(row_count or 0)
    non_null_count = int(non_null_count or 0)
    if row_count > 0:
        coverage_pct: Any = round(non_null_count / row_count * 100.0, 2)
    else:
        coverage_pct = ""
    notes = [n for n in (note, _EMPTY_PCT_NOTE if row_count == 0 else "") if n]
    return {
        "table_name": table_name,
        "ticker_or_series": ticker_or_series,
        "field": field,
        "first_date": "" if first_date is None else str(first_date),
        "last_date": "" if last_date is None else str(last_date),
        "row_count": row_count,
        "non_null_count": non_null_count,
        "coverage_pct": coverage_pct,
        "status": _status(row_count, non_null_count),
        "note": "；".join(notes),
    }


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    cur = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ? LIMIT 1",
        (table,),
    )
    return cur.fetchone() is not None


def _table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def _missing_table_row(table_name: str, *, note: str) -> dict[str, Any]:
    return _make_row(
        table_name=table_name,
        ticker_or_series="",
        field="",
        first_date="",
        last_date="",
        row_count=0,
        non_null_count=0,
        note=note,
    )


def _observed_condition(name: str, sentinel: float | None) -> str:
    if sentinel is None:
        return f"{name} IS NOT NULL"
    return f"{name} IS NOT NULL AND {name} != {sentinel!r}"


def _coverage_for_ticker_table(conn: sqlite3.Connection, spec: TickerTableSpec) -> list[dict[str, Any]]:
    if not _table_exists(conn, spec.table):
        return [_missing_table_row(spec.table, note="table not found in database")]

    existing_cols = set(_table_columns(conn, spec.table))
    present_fields = [f for f in spec.fields if f.name in existing_cols]
    absent_fields = [f for f in spec.fields if f.name not in existing_cols]

    tickers: set[str] = set()
    if _table_exists(conn, "universe_stocks"):
        for (t,) in conn.execute("SELECT DISTINCT ticker FROM universe_stocks").fetchall():
            if t is not None:
                tickers.add(str(t))
    for (t,) in conn.execute(f"SELECT DISTINCT {spec.key_col} FROM {spec.table}").fetchall():
        if t is not None:
            tickers.add(str(t))
    if not tickers:
        return [
            _missing_table_row(
                spec.table,
                note="table has no rows（無 tickers，universe_stocks 亦無資料）",
            )
        ]

    select_parts = ["COUNT(*)"]
    for i, f in enumerate(present_fields):
        cond = _observed_condition(f.name, f.default_sentinel)
        select_parts.append(f"SUM(CASE WHEN {cond} THEN 1 ELSE 0 END)")
        select_parts.append(f"MIN(CASE WHEN {cond} THEN {spec.date_col} END)")
        select_parts.append(f"MAX(CASE WHEN {cond} THEN {spec.date_col} END)")
    sql = (
        f"SELECT {', '.join(select_parts)} FROM {spec.table} WHERE {spec.key_col} = ?"
    )

    out: list[dict[str, Any]] = []
    for ticker in sorted(tickers):
        stats = conn.execute(sql, (ticker,)).fetchone()
        row_count = int(stats[0] or 0)
        for i, f in enumerate(present_fields):
            base = 1 + i * 3
            out.append(
                _make_row(
                    table_name=spec.table,
                    ticker_or_series=ticker,
                    field=f.name,
                    first_date=stats[base + 1],
                    last_date=stats[base + 2],
                    row_count=row_count,
                    non_null_count=int(stats[base] or 0),
                    note=f.note,
                )
            )
        for f in absent_fields:
            out.append(
                _make_row(
                    table_name=spec.table,
                    ticker_or_series=ticker,
                    field=f.name,
                    first_date="",
                    last_date="",
                    row_count=row_count,
                    non_null_count=0,
                    note="欄位不存在於 schema",
                )
            )
    return out


def _coverage_for_price_observations(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    table = "price_observations"
    if not _table_exists(conn, table):
        return [_missing_table_row(table, note="table not found in database")]

    groups = conn.execute(
        "SELECT DISTINCT ticker, basis, source, data_version FROM price_observations "
        "ORDER BY ticker, basis, source, data_version"
    ).fetchall()
    if not groups:
        return [_missing_table_row(table, note="table has no rows（尚無價格觀測）")]

    sql = (
        "SELECT COUNT(*), "
        "SUM(CASE WHEN value IS NOT NULL THEN 1 ELSE 0 END), "
        "MIN(CASE WHEN value IS NOT NULL THEN trade_date END), "
        "MAX(CASE WHEN value IS NOT NULL THEN trade_date END) "
        "FROM price_observations "
        "WHERE ticker = ? AND field = ? AND basis = ? AND source = ? AND data_version = ?"
    )
    out: list[dict[str, Any]] = []
    for ticker, basis, source, data_version in groups:
        meta = f"basis={basis}; source={source}; data_version={data_version}"
        for fld in PRICE_OBSERVATION_FIELDS:
            stats = conn.execute(sql, (ticker, fld, basis, source, data_version)).fetchone()
            row_count = int(stats[0] or 0)
            out.append(
                _make_row(
                    table_name=table,
                    ticker_or_series=str(ticker),
                    field=fld,
                    first_date=stats[2],
                    last_date=stats[3],
                    row_count=row_count,
                    non_null_count=int(stats[1] or 0),
                    note=meta,
                )
            )
    return out


def _coverage_for_benchmark_series(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    table = "benchmark_series"
    if not _table_exists(conn, table):
        return [_missing_table_row(table, note="table not found in database")]

    groups = conn.execute(
        "SELECT DISTINCT series_id, source, data_version FROM benchmark_series "
        "ORDER BY series_id, source, data_version"
    ).fetchall()
    sql = (
        "SELECT COUNT(*), "
        "SUM(CASE WHEN value IS NOT NULL THEN 1 ELSE 0 END), "
        "MIN(CASE WHEN value IS NOT NULL THEN trade_date END), "
        "MAX(CASE WHEN value IS NOT NULL THEN trade_date END) "
        "FROM benchmark_series WHERE series_id = ? AND source = ? AND data_version = ?"
    )
    out: list[dict[str, Any]] = []
    present_series: set[str] = set()
    for series_id, source, data_version in groups:
        present_series.add(str(series_id))
        stats = conn.execute(sql, (series_id, source, data_version)).fetchone()
        out.append(
            _make_row(
                table_name=table,
                ticker_or_series=str(series_id),
                field="value",
                first_date=stats[2],
                last_date=stats[3],
                row_count=int(stats[0] or 0),
                non_null_count=int(stats[1] or 0),
                note=f"source={source}; data_version={data_version}",
            )
        )
    for expected in EXPECTED_BENCHMARK_SERIES:
        if expected not in present_series:
            out.append(
                _make_row(
                    table_name=table,
                    ticker_or_series=expected,
                    field="value",
                    first_date="",
                    last_date="",
                    row_count=0,
                    non_null_count=0,
                    note="預期基準序列尚未載入；不得以 ^TWII 價格指數替代",
                )
            )
    if not out:
        out.append(_missing_table_row(table, note="table has no rows"))
    return out


def _coverage_for_macro_series(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    table = "macro_series"
    if not _table_exists(conn, table):
        return [_missing_table_row(table, note="table not found in database")]

    series_ids = [
        str(r[0])
        for r in conn.execute("SELECT DISTINCT series_id FROM macro_series ORDER BY series_id").fetchall()
        if r[0] is not None
    ]
    if not series_ids:
        return [_missing_table_row(table, note="table has no rows")]

    sql = (
        "SELECT COUNT(*), "
        "SUM(CASE WHEN value IS NOT NULL THEN 1 ELSE 0 END), "
        "MIN(CASE WHEN value IS NOT NULL THEN trade_date END), "
        "MAX(CASE WHEN value IS NOT NULL THEN trade_date END) "
        "FROM macro_series WHERE series_id = ?"
    )
    out: list[dict[str, Any]] = []
    for series_id in series_ids:
        stats = conn.execute(sql, (series_id,)).fetchone()
        out.append(
            _make_row(
                table_name=table,
                ticker_or_series=series_id,
                field="value",
                first_date=stats[2],
                last_date=stats[3],
                row_count=int(stats[0] or 0),
                non_null_count=int(stats[1] or 0),
                note=_MACRO_NOTE_BY_SERIES.get(series_id, ""),
            )
        )
    return out


def generate_coverage(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return the coverage inventory rows for an open SQLite connection (read-only queries)."""
    rows: list[dict[str, Any]] = []
    for spec in TICKER_TABLE_SPECS:
        rows.extend(_coverage_for_ticker_table(conn, spec))
    rows.extend(_coverage_for_price_observations(conn))
    rows.extend(_coverage_for_benchmark_series(conn))
    rows.extend(_coverage_for_macro_series(conn))
    return rows


def collect_coverage(db_path: str | Path) -> list[dict[str, Any]]:
    """Open a local SQLite file read-only and return coverage rows (never writes the DB)."""
    path = Path(db_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"database not found: {path}")
    uri = f"file:{quote(str(path.resolve()))}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        return generate_coverage(conn)
    finally:
        conn.close()


def summarize_coverage(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Count statuses per table (for CLI output / logs)."""
    summary: dict[str, dict[str, int]] = {}
    for row in rows:
        table = str(row.get("table_name", ""))
        status = str(row.get("status", ""))
        per_table = summary.setdefault(table, {STATUS_OK: 0, STATUS_PARTIAL: 0, STATUS_EMPTY: 0, STATUS_MISSING: 0})
        per_table[status] = per_table.get(status, 0) + 1
    return summary


def write_coverage_csv(rows: Iterable[dict[str, Any]], out_path: str | Path) -> Path:
    """Write coverage rows to CSV with the fixed column order (UTF-8, LF)."""
    out = Path(out_path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(COVERAGE_COLUMNS), lineterminator="\n", extrasaction="raise")
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in COVERAGE_COLUMNS})
    return out
