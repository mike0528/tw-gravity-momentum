"""Read-only comparison of legacy ``daily_prices`` against P2 raw/adjusted prices.

Task TASK-20261230-001 (P2-C-2 stage 1). The module is offline and read-only:
the DB is opened with ``file:...?mode=ro&immutable=1`` and only SELECT queries
are executed. It never writes the DB, the ledger or any product table; the only
outputs are report artefacts written under ``--out-dir``.

Report sections (SPEC §3.1 item 2):

1. overview (counts per table)
2. calendar differences (daily_prices vs official ``benchmark_series`` calendar)
3. ``2026-10-23`` anomaly
4. ``2025-08-01`` missing rows
5. ``daily_prices`` vs raw / adjusted comparison (close + open/high/low summary)
6. 2330 ex-dividend samples (``2026-12-01``, ``2026-12-09``)
7. raw ``value IS NULL`` summary
8. coverage summary against the official calendar
9. limitations and conclusions (no strategy conclusion)
"""

from __future__ import annotations

import csv
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence
from urllib.parse import quote
from zoneinfo import ZoneInfo

from tw_gm.data.price_panel import official_trading_calendar
from tw_gm.db.repository import (
    PRICE_OBSERVATION_FIELDS,
    TAIEX_TOTAL_RETURN_SERIES_ID,
)

__all__ = [
    "DEFAULT_DATA_VERSION",
    "DEFAULT_SERIES_ID",
    "DEFAULT_SAMPLE_LIMIT",
    "DEFAULT_OUT_DIR",
    "EQUAL_TOLERANCE",
    "ANOMALY_DATE",
    "MISSING_DATE",
    "connect_readonly",
    "build_comparison",
    "render_report",
    "run_comparison",
]

DEFAULT_DATA_VERSION = "backfill-20261227"
DEFAULT_SERIES_ID = TAIEX_TOTAL_RETURN_SERIES_ID
DEFAULT_SAMPLE_LIMIT = 20
DEFAULT_OUT_DIR = "reports/price_comparison"

EQUAL_TOLERANCE = 1e-9

ANOMALY_DATE = "2026-10-23"
MISSING_DATE = "2025-08-01"
EX_DIVIDEND_TICKER = "2330"
EX_DIVIDEND_DATES: tuple[str, ...] = ("2026-12-01", "2026-12-09")
EX_DIVIDEND_RECOMBINE_FROM = "2026-12-10"

SUMMARY_FILE = "comparison_summary.json"
REPORT_FILE = "PRICE_COMPARISON_REPORT.md"
CSV_MISMATCH_RAW = "mismatches_daily_vs_raw_close.csv"
CSV_MISMATCH_ADJUSTED = "mismatches_daily_vs_adjusted_close.csv"
CSV_CALENDAR_DIFF = "calendar_diff.csv"
CSV_NULL_RAW = "null_raw_summary.csv"

MISMATCH_COLUMNS: tuple[str, ...] = (
    "ticker",
    "trade_date",
    "daily_close",
    "observation_close",
    "observation_close_max",
    "n_values",
    "abs_diff",
)
CALENDAR_DIFF_COLUMNS: tuple[str, ...] = ("category", "trade_date", "rows")
NULL_RAW_COLUMNS: tuple[str, ...] = (
    "category",
    "key",
    "null_rows",
    "date_count",
    "ticker_count",
    "first_date",
    "last_date",
)

#: Reference numbers from ``TASK-20261229-002/evidence/RAW_GAP_REPORT.md``.
#: That report classified the 89 raw rerun target tickers (a subset of 250).
RAW_GAP_REPORT_REFERENCE: dict[str, Any] = {
    "source": "ai-factory/tasks/tw-gravity-momentum/TASK-20261229-002/evidence/RAW_GAP_REPORT.md",
    "scope": "89 raw rerun target tickers (subset of the 250 core tickers)",
    "complete": 29,
    "pre_listing_only": 45,
    "in_range_gaps": 15,
    "in_range_gap_ticker_days": 236,
}


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------


def connect_readonly(db_path: str | Path) -> sqlite3.Connection:
    """Open ``db_path`` read-only via ``mode=ro&immutable=1`` (no sidecars)."""
    path = Path(db_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"database not found: {path}")
    uri = f"file:{quote(str(path.resolve()))}?mode=ro&immutable=1"
    return sqlite3.connect(uri, uri=True)


# ---------------------------------------------------------------------------
# Section 1: overview
# ---------------------------------------------------------------------------


def _overview(
    conn: sqlite3.Connection, data_version: str, series_id: str, official_dates: Sequence[str]
) -> dict[str, Any]:
    daily = conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT ticker), MIN(trade_date), MAX(trade_date) FROM daily_prices"
    ).fetchone()
    daily_prices = {
        "row_count": int(daily[0] or 0),
        "ticker_count": int(daily[1] or 0),
        "first_date": daily[2],
        "last_date": daily[3],
    }

    obs_rows = conn.execute(
        "SELECT basis, source, data_version, adjustment_method, "
        "COUNT(*), COUNT(DISTINCT ticker), MIN(trade_date), MAX(trade_date), "
        "SUM(CASE WHEN value IS NULL THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN available_at IS NOT NULL THEN 1 ELSE 0 END) "
        "FROM price_observations "
        "GROUP BY basis, source, data_version, adjustment_method "
        "ORDER BY basis, source, data_version, adjustment_method"
    ).fetchall()
    observations = [
        {
            "basis": str(r[0]),
            "source": str(r[1]),
            "data_version": str(r[2]),
            "adjustment_method": str(r[3]),
            "row_count": int(r[4] or 0),
            "ticker_count": int(r[5] or 0),
            "first_date": r[6],
            "last_date": r[7],
            "null_value_count": int(r[8] or 0),
            "available_at_non_null_count": int(r[9] or 0),
        }
        for r in obs_rows
    ]
    available_at_total = sum(r["available_at_non_null_count"] for r in observations)

    selected = conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT ticker), MIN(trade_date), MAX(trade_date), "
        "SUM(CASE WHEN value IS NULL THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN available_at IS NOT NULL THEN 1 ELSE 0 END) "
        "FROM price_observations WHERE data_version = ?",
        (data_version,),
    ).fetchone()
    selected_observations = {
        "data_version": data_version,
        "row_count": int(selected[0] or 0),
        "ticker_count": int(selected[1] or 0),
        "first_date": selected[2],
        "last_date": selected[3],
        "null_value_count": int(selected[4] or 0),
        "available_at_non_null_count": int(selected[5] or 0),
    }

    bench_rows = conn.execute(
        "SELECT series_id, source, data_version, COUNT(*), MIN(trade_date), MAX(trade_date), "
        "SUM(CASE WHEN value IS NULL THEN 1 ELSE 0 END) "
        "FROM benchmark_series "
        "GROUP BY series_id, source, data_version "
        "ORDER BY series_id, source, data_version"
    ).fetchall()
    benchmark = [
        {
            "series_id": str(r[0]),
            "source": str(r[1]),
            "data_version": str(r[2]),
            "row_count": int(r[3] or 0),
            "first_date": r[4],
            "last_date": r[5],
            "null_value_count": int(r[6] or 0),
        }
        for r in bench_rows
    ]

    bench_sel = conn.execute(
        "SELECT COUNT(*), SUM(CASE WHEN value IS NULL THEN 1 ELSE 0 END) "
        "FROM benchmark_series WHERE series_id = ?",
        (series_id,),
    ).fetchone()
    benchmark_selected = {
        "series_id": series_id,
        "row_count": int(bench_sel[0] or 0),
        "null_value_count": int(bench_sel[1] or 0),
        "date_count": len(official_dates),
        "first_date": official_dates[0] if official_dates else None,
        "last_date": official_dates[-1] if official_dates else None,
    }

    return {
        "daily_prices": daily_prices,
        "price_observations": observations,
        "price_observations_available_at_non_null_total": available_at_total,
        "price_observations_selected_version": selected_observations,
        "benchmark_series": benchmark,
        "benchmark_selected_series": benchmark_selected,
    }


def _distinct_tickers(conn: sqlite3.Connection, table_sql: str, params: Sequence[Any]) -> set[str]:
    return {str(r[0]) for r in conn.execute(table_sql, params).fetchall()}


def _ticker_sets(conn: sqlite3.Connection, data_version: str, daily_tickers: set[str]) -> dict[str, Any]:
    raw_tickers = _distinct_tickers(
        conn,
        "SELECT DISTINCT ticker FROM price_observations WHERE basis = 'raw' AND data_version = ?",
        (data_version,),
    )
    adj_tickers = _distinct_tickers(
        conn,
        "SELECT DISTINCT ticker FROM price_observations WHERE basis = 'adjusted' AND data_version = ?",
        (data_version,),
    )
    return {
        "daily_prices_count": len(daily_tickers),
        "raw_count": len(raw_tickers),
        "adjusted_count": len(adj_tickers),
        "daily_raw_common_count": len(daily_tickers & raw_tickers),
        "daily_only_vs_raw": sorted(daily_tickers - raw_tickers),
        "raw_only_vs_daily": sorted(raw_tickers - daily_tickers),
        "daily_adjusted_common_count": len(daily_tickers & adj_tickers),
        "daily_only_vs_adjusted": sorted(daily_tickers - adj_tickers),
        "adjusted_only_vs_daily": sorted(adj_tickers - daily_tickers),
        "raw_adjusted_common_count": len(raw_tickers & adj_tickers),
        "raw_only_vs_adjusted": sorted(raw_tickers - adj_tickers),
        "adjusted_only_vs_raw": sorted(adj_tickers - raw_tickers),
    }


# ---------------------------------------------------------------------------
# Section 2: calendar differences
# ---------------------------------------------------------------------------


def _count_rows_on_dates(
    conn: sqlite3.Connection, basis: str, data_version: str, dates: Sequence[str]
) -> dict[str, int]:
    out: dict[str, int] = {}
    dates = list(dates)
    for i in range(0, len(dates), 500):
        chunk = dates[i : i + 500]
        placeholders = ",".join(["?"] * len(chunk))
        rows = conn.execute(
            "SELECT trade_date, COUNT(*) FROM price_observations "
            f"WHERE basis = ? AND data_version = ? AND trade_date IN ({placeholders}) "
            "GROUP BY trade_date",
            [basis, data_version, *chunk],
        ).fetchall()
        for d, n in rows:
            out[str(d)] = int(n or 0)
    return out


def _distinct_observation_dates(conn: sqlite3.Connection, basis: str, data_version: str) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT trade_date FROM price_observations "
        "WHERE basis = ? AND data_version = ? ORDER BY trade_date ASC",
        (basis, data_version),
    ).fetchall()
    return [str(r[0]) for r in rows]


def _calendar_section(
    conn: sqlite3.Connection,
    data_version: str,
    series_id: str,
    official_dates: Sequence[str],
    official_set: set[str],
    daily_by_date: dict[str, int],
) -> dict[str, Any]:
    daily_dates = sorted(daily_by_date)
    official_min = official_dates[0] if official_dates else None
    official_max = official_dates[-1] if official_dates else None
    daily_min = daily_dates[0] if daily_dates else None
    daily_max = daily_dates[-1] if daily_dates else None
    if daily_min and official_min and daily_max and official_max:
        overlap_start = max(daily_min, official_min)
        overlap_end = min(daily_max, official_max)
    else:
        overlap_start = overlap_end = None

    daily_only_in_overlap: list[dict[str, Any]] = []
    official_missing_in_daily: list[str] = []
    if overlap_start is not None and overlap_end is not None:
        for d in daily_dates:
            if overlap_start <= d <= overlap_end and d not in official_set:
                daily_only_in_overlap.append({"trade_date": d, "daily_rows": daily_by_date[d]})
        for d in official_dates:
            if overlap_start <= d <= overlap_end and d not in daily_by_date:
                official_missing_in_daily.append(d)

    daily_after_official_max: list[dict[str, Any]] = []
    daily_before_official_min: list[dict[str, Any]] = []
    for d in daily_dates:
        if official_max is not None and d > official_max:
            daily_after_official_max.append({"trade_date": d, "daily_rows": daily_by_date[d]})
        if official_min is not None and d < official_min:
            daily_before_official_min.append({"trade_date": d, "daily_rows": daily_by_date[d]})

    raw_dates = _distinct_observation_dates(conn, "raw", data_version)
    adjusted_dates = _distinct_observation_dates(conn, "adjusted", data_version)
    raw_non_official = [d for d in raw_dates if d not in official_set]
    adjusted_non_official = [d for d in adjusted_dates if d not in official_set]
    raw_counts = _count_rows_on_dates(conn, "raw", data_version, raw_non_official)
    adjusted_counts = _count_rows_on_dates(conn, "adjusted", data_version, adjusted_non_official)

    return {
        "daily_prices": {
            "first_date": daily_min,
            "last_date": daily_max,
            "date_count": len(daily_dates),
        },
        "official": {
            "series_id": series_id,
            "first_date": official_min,
            "last_date": official_max,
            "date_count": len(official_dates),
        },
        "overlap": {"start_date": overlap_start, "end_date": overlap_end},
        "daily_only_dates_in_overlap": daily_only_in_overlap,
        "official_dates_missing_in_daily": official_missing_in_daily,
        "daily_dates_after_official_max": daily_after_official_max,
        "daily_dates_before_official_min": daily_before_official_min,
        "raw_date_count": len(raw_dates),
        "adjusted_date_count": len(adjusted_dates),
        "raw_non_official_dates": [
            {"trade_date": d, "row_count": raw_counts.get(d, 0)} for d in raw_non_official
        ],
        "adjusted_non_official_dates": [
            {"trade_date": d, "row_count": adjusted_counts.get(d, 0)} for d in adjusted_non_official
        ],
    }


# ---------------------------------------------------------------------------
# Section 3 / 4: 2026-10-23 anomaly and 2025-08-01 missing rows
# ---------------------------------------------------------------------------


def _daily_prices_on_date(conn: sqlite3.Connection, date: str) -> dict[str, int]:
    row = conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT ticker), "
        "SUM(CASE WHEN volume = 0 THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN volume IS NULL THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN turnover_twd = 0 THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN open IS NOT NULL AND open = high AND high = low AND low = close THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN pe_ratio IS NOT NULL THEN 1 ELSE 0 END) "
        "FROM daily_prices WHERE trade_date = ?",
        (date,),
    ).fetchone()
    total = int(row[0] or 0)
    pe_non_null = int(row[6] or 0)
    return {
        "row_count": total,
        "ticker_count": int(row[1] or 0),
        "volume_zero_rows": int(row[2] or 0),
        "volume_null_rows": int(row[3] or 0),
        "turnover_zero_rows": int(row[4] or 0),
        "ohlc_all_equal_rows": int(row[5] or 0),
        "pe_ratio_non_null_rows": pe_non_null,
        "pe_ratio_null_rows": total - pe_non_null,
    }


def _prev_day_close_equal(conn: sqlite3.Connection, date: str) -> dict[str, int]:
    row = conn.execute(
        "WITH prev AS ("
        "  SELECT ticker, MAX(trade_date) AS prev_date FROM daily_prices "
        "  WHERE trade_date < ? GROUP BY ticker"
        ") "
        "SELECT COUNT(*), SUM(CASE WHEN d.close = d2.close THEN 1 ELSE 0 END) "
        "FROM daily_prices d "
        "JOIN prev p ON p.ticker = d.ticker "
        "JOIN daily_prices d2 ON d2.ticker = d.ticker AND d2.trade_date = p.prev_date "
        "WHERE d.trade_date = ?",
        (date, date),
    ).fetchone()
    compared = int(row[0] or 0)
    equal = int(row[1] or 0)
    return {"compared_rows": compared, "equal_rows": equal}


def _observations_on_date(conn: sqlite3.Connection, date: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT basis, data_version, COUNT(*), COUNT(DISTINCT ticker), "
        "SUM(CASE WHEN value IS NULL THEN 1 ELSE 0 END) "
        "FROM price_observations WHERE trade_date = ? "
        "GROUP BY basis, data_version ORDER BY basis, data_version",
        (date,),
    ).fetchall()
    return [
        {
            "basis": str(r[0]),
            "data_version": str(r[1]),
            "row_count": int(r[2] or 0),
            "ticker_count": int(r[3] or 0),
            "null_rows": int(r[4] or 0),
        }
        for r in rows
    ]


def _selected_basis_rows(obs_all: list[dict[str, Any]], data_version: str) -> list[dict[str, Any]]:
    """Selected data_version rows with explicit raw/adjusted zero rows when absent."""
    selected = {r["basis"]: r for r in obs_all if r["data_version"] == data_version}
    rows: list[dict[str, Any]] = []
    for basis in ("raw", "adjusted"):
        rows.append(
            selected.pop(
                basis,
                {
                    "basis": basis,
                    "data_version": data_version,
                    "row_count": 0,
                    "ticker_count": 0,
                    "null_rows": 0,
                },
            )
        )
    for basis in sorted(selected):
        rows.append(selected[basis])
    return rows


def _flat_by_basis(conn: sqlite3.Connection, date: str, data_version: str) -> dict[str, dict[str, int]]:
    rows = conn.execute(
        "SELECT basis, ticker, field, value FROM price_observations "
        "WHERE trade_date = ? AND data_version = ?",
        (date, data_version),
    ).fetchall()
    per: dict[str, dict[str, dict[str, Any]]] = {}
    for basis, ticker, field, value in rows:
        per.setdefault(str(basis), {}).setdefault(str(ticker), {})[str(field)] = value
    out: dict[str, dict[str, int]] = {}
    for basis in sorted(per):
        tickers = per[basis]
        all_four = 0
        flat = 0
        closes: set[Any] = set()
        for fields in tickers.values():
            values = [fields.get(f) for f in PRICE_OBSERVATION_FIELDS]
            if any(v is None for v in values):
                continue
            all_four += 1
            if len(set(values)) == 1:
                flat += 1
            closes.add(fields.get("close"))
        out[basis] = {
            "ticker_count": len(tickers),
            "tickers_with_all_four_fields": all_four,
            "tickers_ohlc_all_equal": flat,
            "distinct_close_values": len(closes),
        }
    return out


def _benchmark_rows_on_date(conn: sqlite3.Connection, series_id: str, date: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM benchmark_series WHERE series_id = ? AND trade_date = ?",
        (series_id, date),
    ).fetchone()
    return int(row[0] or 0)


def _anomaly_section(
    conn: sqlite3.Connection, data_version: str, series_id: str, official_set: set[str]
) -> dict[str, Any]:
    date = ANOMALY_DATE
    is_official = date in official_set
    daily = _daily_prices_on_date(conn, date)
    prev = _prev_day_close_equal(conn, date)
    daily["close_equals_prev_day_close_rows"] = prev["equal_rows"]
    daily["prev_day_close_compared_rows"] = prev["compared_rows"]

    obs_all = _observations_on_date(conn, date)
    selected = _selected_basis_rows(obs_all, data_version)
    other_rows = sum(r["row_count"] for r in obs_all if r["data_version"] != data_version)
    by_basis = {r["basis"]: r for r in selected}
    raw_info = by_basis.get("raw", {"row_count": 0, "ticker_count": 0, "null_rows": 0})
    adj_info = by_basis.get("adjusted", {"row_count": 0, "ticker_count": 0, "null_rows": 0})
    flat = _flat_by_basis(conn, date, data_version)
    raw_flat = flat.get("raw", {"ticker_count": 0, "tickers_with_all_four_fields": 0, "tickers_ohlc_all_equal": 0, "distinct_close_values": 0})
    adj_flat = flat.get("adjusted", {"ticker_count": 0, "tickers_with_all_four_fields": 0, "tickers_ohlc_all_equal": 0, "distinct_close_values": 0})
    bench_rows = _benchmark_rows_on_date(conn, series_id, date)

    parts: list[str] = []
    parts.append(f"{date} 不在官方日曆（非交易日）。" if not is_official else f"{date} 為官方交易日。")
    parts.append(
        f"daily_prices {daily['row_count']} 列（volume=0 {daily['volume_zero_rows']} 列、"
        f"OHLC 全等 {daily['ohlc_all_equal_rows']} 列、"
        f"close 等於前一交易日同檔收盤 {daily['close_equals_prev_day_close_rows']}/"
        f"{daily['prev_day_close_compared_rows']} 列、pe_ratio 非 NULL {daily['pe_ratio_non_null_rows']} 列）。"
    )
    parts.append(
        f"price_observations（data_version={data_version}）：raw {raw_info['row_count']} 列、"
        f"adjusted {adj_info['row_count']} 列（{adj_flat['tickers_with_all_four_fields']} 檔四欄齊全，"
        f"其中 OHLC 全等 {adj_flat['tickers_ohlc_all_equal']} 檔）。benchmark_series {bench_rows} 列。"
    )
    if not is_official and raw_info["row_count"] == 0:
        parts.append("結論：非交易日；raw 正確無列；adjusted 有平坦列（需以官方日曆排除）。")
    elif not is_official:
        parts.append("結論：非交易日；raw 與 adjusted 皆有列，需以官方日曆排除。")
    else:
        parts.append("結論：此日期在官方日曆內，非颱風休市異常。")

    return {
        "date": date,
        "is_official_trading_day": is_official,
        "daily_prices": daily,
        "price_observations_by_basis": selected,
        "price_observations_other_version_rows": other_rows,
        "price_observations_flat": {"raw": raw_flat, "adjusted": adj_flat},
        "benchmark_series_rows": bench_rows,
        "conclusion": " ".join(parts),
    }


def _missing_date_section(
    conn: sqlite3.Connection, data_version: str, series_id: str, official_set: set[str]
) -> dict[str, Any]:
    date = MISSING_DATE
    is_official = date in official_set
    daily = _daily_prices_on_date(conn, date)
    obs_all = _observations_on_date(conn, date)
    selected = _selected_basis_rows(obs_all, data_version)
    by_basis = {r["basis"]: r for r in selected}
    raw_info = by_basis["raw"]
    adj_info = by_basis["adjusted"]
    bench_rows = _benchmark_rows_on_date(conn, series_id, date)

    conclusion = (
        f"{date} {'為官方交易日' if is_official else '不在官方日曆'}；"
        f"daily_prices {daily['row_count']} 列（缺列）；"
        f"raw {raw_info['row_count']} 列（{raw_info['ticker_count']} 檔，有部分列）；"
        f"adjusted {adj_info['row_count']} 列；benchmark_series {bench_rows} 列。"
    )
    return {
        "date": date,
        "is_official_trading_day": is_official,
        "daily_prices": daily,
        "price_observations_by_basis": selected,
        "benchmark_series_rows": bench_rows,
        "conclusion": conclusion,
    }


# ---------------------------------------------------------------------------
# Section 5: daily_prices vs raw / adjusted comparison
# ---------------------------------------------------------------------------


def _compare_basis(
    conn: sqlite3.Connection, basis: str, data_version: str, sample_limit: int
) -> dict[str, Any]:
    rows = conn.execute(
        """
        WITH obs AS (
            SELECT ticker, trade_date, field,
                   COUNT(value) AS n_values,
                   MIN(value) AS min_value,
                   MAX(value) AS max_value
            FROM price_observations
            WHERE basis = ? AND data_version = ?
            GROUP BY ticker, trade_date, field
        ),
        joined AS (
            SELECT o.field AS field,
                   substr(o.trade_date, 1, 4) AS year,
                   o.n_values AS n_values,
                   o.min_value AS obs_value,
                   o.max_value AS obs_value_max,
                   CASE o.field
                       WHEN 'open' THEN d.open
                       WHEN 'high' THEN d.high
                       WHEN 'low' THEN d.low
                       ELSE d.close
                   END AS daily_value
            FROM obs o
            JOIN daily_prices d ON d.ticker = o.ticker AND d.trade_date = o.trade_date
        )
        SELECT field, year,
               COUNT(*) AS common,
               SUM(CASE WHEN n_values = 0 OR daily_value IS NULL THEN 1 ELSE 0 END) AS null_count,
               SUM(CASE WHEN n_values > 0 AND daily_value IS NOT NULL
                        AND ABS(daily_value - obs_value) <= ? THEN 1 ELSE 0 END) AS equal_count,
               SUM(CASE WHEN n_values > 0 AND daily_value IS NOT NULL
                        AND ABS(daily_value - obs_value) > ? THEN 1 ELSE 0 END) AS diff_count,
               SUM(CASE WHEN n_values > 0 AND obs_value IS NOT NULL
                        AND obs_value_max IS NOT NULL AND obs_value != obs_value_max
                        THEN 1 ELSE 0 END) AS conflict_count
        FROM joined
        GROUP BY field, year
        ORDER BY field, year
        """,
        (basis, data_version, EQUAL_TOLERANCE, EQUAL_TOLERANCE),
    ).fetchall()

    fields: dict[str, dict[str, int]] = {
        f: {"common": 0, "equal": 0, "diff": 0, "null": 0, "conflict": 0} for f in PRICE_OBSERVATION_FIELDS
    }
    close_by_year: list[dict[str, Any]] = []
    for field, year, common, null_count, equal_count, diff_count, conflict_count in rows:
        name = str(field)
        if name not in fields:
            continue
        record = {
            "common": int(common or 0),
            "equal": int(equal_count or 0),
            "diff": int(diff_count or 0),
            "null": int(null_count or 0),
            "conflict": int(conflict_count or 0),
        }
        for key, value in record.items():
            fields[name][key] += value
        if name == "close":
            close_by_year.append({"year": str(year), **record})

    sample_rows = conn.execute(
        """
        WITH obs AS (
            SELECT ticker, trade_date,
                   COUNT(value) AS n_values,
                   MIN(value) AS min_value,
                   MAX(value) AS max_value
            FROM price_observations
            WHERE basis = ? AND data_version = ? AND field = 'close'
            GROUP BY ticker, trade_date
        )
        SELECT o.ticker, o.trade_date, d.close AS daily_close,
               o.min_value AS observation_close,
               o.max_value AS observation_close_max,
               o.n_values,
               ABS(d.close - o.min_value) AS abs_diff
        FROM obs o
        JOIN daily_prices d ON d.ticker = o.ticker AND d.trade_date = o.trade_date
        WHERE o.n_values > 0 AND o.min_value IS NOT NULL
          AND ABS(d.close - o.min_value) > ?
        ORDER BY o.ticker ASC, o.trade_date ASC
        LIMIT ?
        """,
        (basis, data_version, EQUAL_TOLERANCE, sample_limit),
    ).fetchall()
    samples = [
        {
            "ticker": str(r[0]),
            "trade_date": str(r[1]),
            "daily_close": float(r[2]),
            "observation_close": float(r[3]),
            "observation_close_max": float(r[4]) if r[4] is not None else None,
            "n_values": int(r[5] or 0),
            "abs_diff": float(r[6]),
        }
        for r in sample_rows
    ]

    return {
        "basis": basis,
        "fields": fields,
        "close_by_year": close_by_year,
        "close_samples": samples,
        "close_diff_count": fields["close"]["diff"],
    }


# ---------------------------------------------------------------------------
# Section 6: 2330 ex-dividend samples
# ---------------------------------------------------------------------------


def _ex_dividend_section(conn: sqlite3.Connection, data_version: str) -> dict[str, Any]:
    ticker = EX_DIVIDEND_TICKER
    dates = list(EX_DIVIDEND_DATES)
    daily_rows = conn.execute(
        "SELECT trade_date, open, high, low, close, volume, pe_ratio FROM daily_prices "
        "WHERE ticker = ? AND trade_date IN (?, ?) ORDER BY trade_date",
        (ticker, *dates),
    ).fetchall()
    daily = [
        {
            "trade_date": str(r[0]),
            "open": r[1],
            "high": r[2],
            "low": r[3],
            "close": r[4],
            "volume": r[5],
            "pe_ratio": r[6],
        }
        for r in daily_rows
    ]
    obs_rows = conn.execute(
        "SELECT trade_date, basis, field, value, source, adjustment_method, data_version "
        "FROM price_observations WHERE ticker = ? AND trade_date IN (?, ?) AND data_version = ? "
        "ORDER BY trade_date, basis, field, source",
        (ticker, *dates, data_version),
    ).fetchall()
    observations = [
        {
            "trade_date": str(r[0]),
            "basis": str(r[1]),
            "field": str(r[2]),
            "value": r[3],
            "source": str(r[4]),
            "adjustment_method": str(r[5]),
            "data_version": str(r[6]),
        }
        for r in obs_rows
    ]

    cmp_rows = conn.execute(
        """
        WITH raw AS (
            SELECT trade_date, MIN(value) AS raw_close FROM price_observations
            WHERE ticker = ? AND basis = 'raw' AND field = 'close' AND data_version = ?
            GROUP BY trade_date
        ),
        adj AS (
            SELECT trade_date, MIN(value) AS adjusted_close FROM price_observations
            WHERE ticker = ? AND basis = 'adjusted' AND field = 'close' AND data_version = ?
            GROUP BY trade_date
        )
        SELECT r.trade_date, r.raw_close, a.adjusted_close
        FROM raw r JOIN adj a ON a.trade_date = r.trade_date
        ORDER BY r.trade_date
        """,
        (ticker, data_version, ticker, data_version),
    ).fetchall()
    from_dates: list[tuple[str, Any, Any]] = []
    last_diff_date: str | None = None
    for d, raw_close, adjusted_close in cmp_rows:
        date = str(d)
        if raw_close is not None and adjusted_close is not None and raw_close != adjusted_close:
            last_diff_date = date
        if date >= EX_DIVIDEND_RECOMBINE_FROM:
            from_dates.append((date, raw_close, adjusted_close))
    equal_from = sum(
        1 for _, rv, av in from_dates if rv is not None and av is not None and rv == av
    )
    diff_from = len(from_dates) - equal_from
    recombine = {
        "from_date": EX_DIVIDEND_RECOMBINE_FROM,
        "compared_dates": len(from_dates),
        "equal_dates": equal_from,
        "diff_dates": diff_from,
        "all_equal": bool(from_dates) and diff_from == 0,
        "last_diff_date": last_diff_date,
    }
    note = (
        f"`{ticker}` 自 {EX_DIVIDEND_RECOMBINE_FROM} 起 raw 與 adjusted 的 close 完全相同"
        f"（{equal_from}/{len(from_dates)} 日），無法由數值區分口徑；"
        f"最後一個 raw != adjusted 的日期為 {last_diff_date}。"
    )
    return {
        "ticker": ticker,
        "dates": dates,
        "daily_prices": daily,
        "price_observations": observations,
        "recombine": recombine,
        "note": note,
    }


# ---------------------------------------------------------------------------
# Section 7: raw value IS NULL summary
# ---------------------------------------------------------------------------


def _null_raw_section(conn: sqlite3.Connection, data_version: str, sample_limit: int) -> dict[str, Any]:
    by_source_rows = conn.execute(
        "SELECT source, COUNT(*), COUNT(DISTINCT ticker), COUNT(DISTINCT trade_date), "
        "MIN(trade_date), MAX(trade_date) "
        "FROM price_observations WHERE basis = 'raw' AND data_version = ? AND value IS NULL "
        "GROUP BY source ORDER BY COUNT(*) DESC, source ASC",
        (data_version,),
    ).fetchall()
    by_source = [
        {
            "source": str(r[0]),
            "null_rows": int(r[1] or 0),
            "ticker_count": int(r[2] or 0),
            "date_count": int(r[3] or 0),
            "first_date": r[4],
            "last_date": r[5],
        }
        for r in by_source_rows
    ]
    total = sum(r["null_rows"] for r in by_source)
    top_rows = conn.execute(
        "SELECT ticker, source, COUNT(*), COUNT(DISTINCT trade_date), MIN(trade_date), MAX(trade_date) "
        "FROM price_observations WHERE basis = 'raw' AND data_version = ? AND value IS NULL "
        "GROUP BY ticker, source ORDER BY COUNT(*) DESC, ticker ASC LIMIT ?",
        (data_version, sample_limit),
    ).fetchall()
    top_tickers = [
        {
            "ticker": str(r[0]),
            "source": str(r[1]),
            "null_rows": int(r[2] or 0),
            "date_count": int(r[3] or 0),
            "first_date": r[4],
            "last_date": r[5],
        }
        for r in top_rows
    ]
    return {
        "total": total,
        "by_source": by_source,
        "top_tickers": top_tickers,
        "top_tickers_limit": sample_limit,
        "note": "value IS NULL 如實保留、不填 0、不替代來源",
    }


# ---------------------------------------------------------------------------
# Section 8: coverage summary
# ---------------------------------------------------------------------------


def _coverage_for_basis(
    conn: sqlite3.Connection,
    basis: str,
    data_version: str,
    official_dates: Sequence[str],
    official_set: set[str],
) -> dict[str, Any]:
    calendar_days = len(official_dates)
    calendar_index = {d: i for i, d in enumerate(official_dates)}
    per_ticker: dict[str, list[Any]] = {}
    cursor = conn.execute(
        "SELECT ticker, trade_date FROM price_observations "
        "WHERE basis = ? AND data_version = ? "
        "GROUP BY ticker, trade_date ORDER BY ticker, trade_date",
        (basis, data_version),
    )
    for ticker, trade_date in cursor:
        key = str(ticker)
        date = str(trade_date)
        entry = per_ticker.get(key)
        if entry is None:
            entry = [0, None, 0, None]  # n_calendar, first_calendar_date, n_non_calendar, last_date
            per_ticker[key] = entry
        entry[3] = date
        if date in official_set:
            entry[0] += 1
            if entry[1] is None:
                entry[1] = date
        else:
            entry[2] += 1

    complete = 0
    pre_listing_only = 0
    in_range_gaps = 0
    no_official_dates = 0
    observed_ticker_days = 0
    pre_listing_missing = 0
    in_range_gap_days = 0
    non_official_ticker_days = 0
    gap_tickers: list[dict[str, Any]] = []
    for ticker in sorted(per_ticker):
        n_calendar, first_calendar, n_non_calendar, last_date = per_ticker[ticker]
        non_official_ticker_days += int(n_non_calendar)
        if n_calendar == 0:
            no_official_dates += 1
            pre_listing_missing += calendar_days
            continue
        observed_ticker_days += int(n_calendar)
        start_index = calendar_index[str(first_calendar)]
        expected_from_first = calendar_days - start_index
        if n_calendar == calendar_days:
            complete += 1
        elif n_calendar == expected_from_first:
            pre_listing_only += 1
            pre_listing_missing += start_index
        else:
            in_range_gaps += 1
            pre_listing_missing += start_index
            gaps = expected_from_first - int(n_calendar)
            in_range_gap_days += gaps
            gap_tickers.append(
                {
                    "ticker": ticker,
                    "observed_days": int(n_calendar),
                    "missing_days": gaps,
                    "first_date": first_calendar,
                    "last_date": last_date,
                }
            )
    gap_tickers.sort(key=lambda r: (-int(r["missing_days"]), str(r["ticker"])))
    ticker_count = len(per_ticker)
    expected_ticker_days = ticker_count * calendar_days
    return {
        "ticker_count": ticker_count,
        "official_calendar_days": calendar_days,
        "classification": {
            "complete": complete,
            "pre_listing_only": pre_listing_only,
            "in_range_gaps": in_range_gaps,
            "no_official_dates": no_official_dates,
        },
        "observed_ticker_days": observed_ticker_days,
        "expected_ticker_days": expected_ticker_days,
        "missing_ticker_days": expected_ticker_days - observed_ticker_days,
        "pre_listing_missing_ticker_days": pre_listing_missing,
        "in_range_gap_ticker_days": in_range_gap_days,
        "non_official_date_ticker_days": non_official_ticker_days,
        "gap_tickers": gap_tickers,
    }


# ---------------------------------------------------------------------------
# Section 9: limitations
# ---------------------------------------------------------------------------


def _limitations(
    calendar: dict[str, Any],
    ex_dividend: dict[str, Any],
    null_raw: dict[str, Any],
    overview: dict[str, Any],
    data_version: str,
) -> list[str]:
    official_last = calendar["official"]["last_date"]
    return [
        "`daily_prices` 沒有 basis/source/data_version 欄位，無法由已存數值可靠反推 basis（`pe_ratio` 僅為代理）。",
        "adjusted（Yahoo `Adj Close` 向後調整）非 point-in-time、非可成交價；`available_at` 全 NULL；"
        f"目前單一 data_version `{data_version}`。",
        f"`benchmark_series` 最新日期為 {official_last}（`twgm-sync` 不更新此表）；其後日期屬新鮮度限制，非日曆異常。",
        "`price_observations` 欄位僅 open/high/low/close，沒有 volume；volume 相關比較無法由此表進行。",
        f"raw `value IS NULL` 共 {null_raw['total']} 列，如實保留、不填 0、不替代來源。",
        "2330 自 2026-12-10 起 raw 與 adjusted 數值相同，無法由數值區分口徑（除權息差異只在除權息前的日期可觀察）。",
        "本報告只描述差異，不下策略結論；不改變任何讀取者或資料：讀取者未切換、`daily_prices` 未修正、"
        "模型／策略 NOT VERIFIED。",
    ]


# ---------------------------------------------------------------------------
# Build / render / write
# ---------------------------------------------------------------------------


def build_comparison(
    conn: sqlite3.Connection,
    *,
    db_path: str | Path,
    data_version: str = DEFAULT_DATA_VERSION,
    series_id: str = DEFAULT_SERIES_ID,
    sample_limit: int = DEFAULT_SAMPLE_LIMIT,
) -> dict[str, Any]:
    """Run all read-only queries and return the structured summary dict."""
    if not isinstance(data_version, str) or not data_version.strip():
        raise ValueError(f"data_version must be a non-empty string, got {data_version!r}")
    data_version = data_version.strip()
    if not isinstance(sample_limit, int) or isinstance(sample_limit, bool) or sample_limit < 1:
        raise ValueError(f"sample_limit must be a positive integer, got {sample_limit!r}")

    path = Path(db_path).expanduser()
    now_utc = datetime.now(timezone.utc)
    now_taipei = now_utc.astimezone(ZoneInfo("Asia/Taipei"))

    official_dates = official_trading_calendar(conn, series_id=series_id)
    official_set = set(official_dates)

    daily_by_date = {
        str(d): int(n or 0)
        for d, n in conn.execute(
            "SELECT trade_date, COUNT(*) FROM daily_prices GROUP BY trade_date ORDER BY trade_date"
        ).fetchall()
    }
    daily_tickers = _distinct_tickers(conn, "SELECT DISTINCT ticker FROM daily_prices", ())

    overview = _overview(conn, data_version, series_id, official_dates)
    ticker_sets = _ticker_sets(conn, data_version, daily_tickers)
    calendar = _calendar_section(
        conn, data_version, series_id, official_dates, official_set, daily_by_date
    )
    anomaly = _anomaly_section(conn, data_version, series_id, official_set)
    missing = _missing_date_section(conn, data_version, series_id, official_set)
    comparison = {
        "raw": _compare_basis(conn, "raw", data_version, sample_limit),
        "adjusted": _compare_basis(conn, "adjusted", data_version, sample_limit),
    }
    ex_dividend = _ex_dividend_section(conn, data_version)
    null_raw = _null_raw_section(conn, data_version, sample_limit)
    coverage = {
        "official_calendar_days": len(official_dates),
        "raw": _coverage_for_basis(conn, "raw", data_version, official_dates, official_set),
        "adjusted": _coverage_for_basis(conn, "adjusted", data_version, official_dates, official_set),
        "raw_gap_report_reference": dict(RAW_GAP_REPORT_REFERENCE),
    }
    limitations = _limitations(calendar, ex_dividend, null_raw, overview, data_version)

    db_size = path.stat().st_size if path.is_file() else None
    return {
        "meta": {
            "tool": "scripts/compare_price_sources.py",
            "task": "TASK-20261230-001",
            "generated_at_utc": now_utc.isoformat(timespec="seconds"),
            "generated_at_taipei": now_taipei.isoformat(timespec="seconds"),
            "db_path": str(path.resolve()) if path.exists() else str(path),
            "db_size_bytes": db_size,
            "data_version": data_version,
            "series_id": series_id,
            "sample_limit": sample_limit,
            "equal_tolerance": EQUAL_TOLERANCE,
            "read_only_uri": "mode=ro&immutable=1",
            "elapsed_seconds": None,
            "report_bytes": None,
        },
        "overview": overview,
        "ticker_sets": ticker_sets,
        "calendar": calendar,
        "anomaly_2026_10_23": anomaly,
        "missing_2025_08_01": missing,
        "comparison": comparison,
        "ex_dividend_samples": ex_dividend,
        "null_raw": null_raw,
        "coverage": coverage,
        "limitations": limitations,
    }


def _fmt(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        if value != value:
            return "NaN"
        return repr(value)
    return str(value).replace("|", "\\|")


def _md_table(headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    lines = ["| " + " | ".join(str(h) for h in headers) + " |"]
    lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for row in rows:
        lines.append("| " + " | ".join(_fmt(cell) for cell in row) + " |")
    return lines


def render_report(summary: dict[str, Any]) -> str:
    """Render the Markdown report (target <= ~100 KB)."""
    meta = summary["meta"]
    ov = summary["overview"]
    ts = summary["ticker_sets"]
    cal = summary["calendar"]
    anomaly = summary["anomaly_2026_10_23"]
    missing = summary["missing_2025_08_01"]
    comp = summary["comparison"]
    exdiv = summary["ex_dividend_samples"]
    null_raw = summary["null_raw"]
    cov = summary["coverage"]
    sample_limit = meta["sample_limit"]

    lines: list[str] = []
    add = lines.append

    add("# PRICE_COMPARISON_REPORT｜`daily_prices` vs raw vs adjusted（唯讀比對）")
    add("")
    add("- 任務：`TASK-20261230-001`（P2-C-2 階段 1；type C）")
    add(
        f"- 產生時間：{meta['generated_at_utc']}（UTC）／{meta['generated_at_taipei']}（Asia/Taipei）；"
        f"耗時 {meta['elapsed_seconds']} 秒"
    )
    add(
        f"- DB：`{meta['db_path']}`（{_fmt(meta['db_size_bytes'])} bytes；"
        "以 `file:...?mode=ro&immutable=1` 唯讀開啟，不寫 DB、不寫 ledger、不產生 sidecar）"
    )
    add(
        f"- 參數：`data_version={meta['data_version']}`、`series_id={meta['series_id']}`、"
        f"`sample_limit={sample_limit}`、相等容差 `abs(diff) <= {meta['equal_tolerance']}`"
    )
    add(
        "- 性質：唯讀比對報告；**不改變任何讀取者或資料**（讀取者未切換、`daily_prices` 未修正）。"
        "四維：程式（本工具＋離線測試）、資料（本報告量化差異）、模型 **NOT VERIFIED**、策略 **NOT VERIFIED**。"
        "**本報告不下策略結論。**"
    )
    add("")

    # 1. Overview
    add("## 1. 總覽")
    add("")
    dp = ov["daily_prices"]
    add("### 1.1 `daily_prices`（legacy；basis unknown）")
    add("")
    lines.extend(
        _md_table(
            ["row_count", "ticker_count", "first_date", "last_date"],
            [[dp["row_count"], dp["ticker_count"], dp["first_date"], dp["last_date"]]],
        )
    )
    add("")
    add("### 1.2 `price_observations`（依 basis/source/data_version/adjustment_method）")
    add("")
    lines.extend(
        _md_table(
            [
                "basis",
                "source",
                "data_version",
                "adjustment_method",
                "row_count",
                "ticker_count",
                "first_date",
                "last_date",
                "value IS NULL",
                "available_at 非 NULL",
            ],
            [
                [
                    r["basis"],
                    r["source"],
                    r["data_version"],
                    r["adjustment_method"],
                    r["row_count"],
                    r["ticker_count"],
                    r["first_date"],
                    r["last_date"],
                    r["null_value_count"],
                    r["available_at_non_null_count"],
                ]
                for r in ov["price_observations"]
            ],
        )
    )
    add("")
    sel = ov["price_observations_selected_version"]
    add(
        f"- `available_at` 非 NULL 合計：**{ov['price_observations_available_at_non_null_total']}** 列。"
    )
    add(
        f"- 選定版本 `{sel['data_version']}`：{sel['row_count']:,} 列、{sel['ticker_count']:,} 檔、"
        f"`{sel['first_date']}`～`{sel['last_date']}`、`value IS NULL` {sel['null_value_count']:,} 列、"
        f"`available_at` 非 NULL {sel['available_at_non_null_count']:,} 列。"
    )
    add("")
    add("### 1.3 `benchmark_series`")
    add("")
    lines.extend(
        _md_table(
            ["series_id", "source", "data_version", "row_count", "first_date", "last_date", "value IS NULL"],
            [
                [
                    r["series_id"],
                    r["source"],
                    r["data_version"],
                    r["row_count"],
                    r["first_date"],
                    r["last_date"],
                    r["null_value_count"],
                ]
                for r in ov["benchmark_series"]
            ],
        )
    )
    add("")
    bs = ov["benchmark_selected_series"]
    add(
        f"- 選定基準 `{bs['series_id']}`：{bs['row_count']:,} 列、{bs['date_count']:,} 個 distinct 日期、"
        f"`{bs['first_date']}`～`{bs['last_date']}`、`value IS NULL` {bs['null_value_count']:,} 列。"
    )
    add("")
    add("### 1.4 ticker 集合差異")
    add("")
    lines.extend(
        _md_table(
            ["項目", "數量", "說明"],
            [
                ["daily_prices tickers", ts["daily_prices_count"], ""],
                ["raw tickers", ts["raw_count"], f"data_version={meta['data_version']}"],
                ["adjusted tickers", ts["adjusted_count"], f"data_version={meta['data_version']}"],
                ["daily ∩ raw", ts["daily_raw_common_count"], ""],
                ["daily 有而 raw 無", len(ts["daily_only_vs_raw"]), ", ".join(ts["daily_only_vs_raw"][:30])],
                ["raw 有而 daily 無", len(ts["raw_only_vs_daily"]), ", ".join(ts["raw_only_vs_daily"][:30])],
                ["daily ∩ adjusted", ts["daily_adjusted_common_count"], ""],
                ["daily 有而 adjusted 無", len(ts["daily_only_vs_adjusted"]), ", ".join(ts["daily_only_vs_adjusted"][:30])],
                ["adjusted 有而 daily 無", len(ts["adjusted_only_vs_daily"]), ", ".join(ts["adjusted_only_vs_daily"][:30])],
                ["raw ∩ adjusted", ts["raw_adjusted_common_count"], ""],
                ["raw 有而 adjusted 無", len(ts["raw_only_vs_adjusted"]), ", ".join(ts["raw_only_vs_adjusted"][:30])],
                ["adjusted 有而 raw 無", len(ts["adjusted_only_vs_raw"]), ", ".join(ts["adjusted_only_vs_raw"][:30])],
            ],
        )
    )
    add("")

    # 2. Calendar
    add("## 2. 日曆差異（`daily_prices` 範圍與官方日曆重疊區間）")
    add("")
    lines.extend(
        _md_table(
            ["項目", "first_date", "last_date", "date_count"],
            [
                ["daily_prices", cal["daily_prices"]["first_date"], cal["daily_prices"]["last_date"], cal["daily_prices"]["date_count"]],
                [
                    f"官方日曆（{cal['official']['series_id']}）",
                    cal["official"]["first_date"],
                    cal["official"]["last_date"],
                    cal["official"]["date_count"],
                ],
            ],
        )
    )
    add("")
    add(
        f"- 重疊區間：`{cal['overlap']['start_date']}`～`{cal['overlap']['end_date']}`"
    )
    add("")
    add("### 2.1 `daily_prices` 獨有日期（重疊區間內、不在官方日曆）")
    add("")
    if cal["daily_only_dates_in_overlap"]:
        lines.extend(
            _md_table(
                ["trade_date", "daily_rows"],
                [[r["trade_date"], r["daily_rows"]] for r in cal["daily_only_dates_in_overlap"]],
            )
        )
    else:
        add("（無）")
    add("")
    add("### 2.2 官方日曆有而 `daily_prices` 缺的日期（重疊區間內）")
    add("")
    if cal["official_dates_missing_in_daily"]:
        add(", ".join(f"`{d}`" for d in cal["official_dates_missing_in_daily"]))
    else:
        add("（無）")
    add("")
    add("### 2.3 `benchmark_series` 最新日期之後的 `daily_prices` 日期（新鮮度限制，非日曆異常）")
    add("")
    if cal["daily_dates_after_official_max"]:
        lines.extend(
            _md_table(
                ["trade_date", "daily_rows"],
                [[r["trade_date"], r["daily_rows"]] for r in cal["daily_dates_after_official_max"]],
            )
        )
        add("")
        add(
            f"說明：`benchmark_series` 最新日期為 `{cal['official']['last_date']}`；其後日期屬 benchmark "
            "尚未更新（`twgm-sync` 不更新此表），不列為日曆異常。"
        )
    else:
        add("（無）")
    add("")
    if cal["daily_dates_before_official_min"]:
        add("### 2.4 `daily_prices` 早於官方日曆首日的日期")
        add("")
        lines.extend(
            _md_table(
                ["trade_date", "daily_rows"],
                [[r["trade_date"], r["daily_rows"]] for r in cal["daily_dates_before_official_min"]],
            )
        )
        add("")
    add("### 2.5 raw／adjusted 的官方日曆以外日期")
    add("")
    add(
        f"- raw：distinct 日期 {cal['raw_date_count']:,} 個；官方日曆以外日期 "
        f"**{len(cal['raw_non_official_dates'])}** 個。"
    )
    if cal["raw_non_official_dates"]:
        lines.extend(
            _md_table(
                ["trade_date", "row_count"],
                [[r["trade_date"], r["row_count"]] for r in cal["raw_non_official_dates"]],
            )
        )
        add("")
    add(
        f"- adjusted：distinct 日期 {cal['adjusted_date_count']:,} 個；官方日曆以外日期 "
        f"**{len(cal['adjusted_non_official_dates'])}** 個。"
    )
    if cal["adjusted_non_official_dates"]:
        lines.extend(
            _md_table(
                ["trade_date", "row_count"],
                [[r["trade_date"], r["row_count"]] for r in cal["adjusted_non_official_dates"]],
            )
        )
    add("")

    # 3. 2026-10-23 anomaly
    add(f"## 3. `{anomaly['date']}` 異常")
    add("")
    add(f"- 是否為官方交易日：**{_fmt(anomaly['is_official_trading_day'])}**")
    add("")
    adp = anomaly["daily_prices"]
    lines.extend(
        _md_table(
            ["daily_prices 指標", "值"],
            [
                ["row_count", adp["row_count"]],
                ["ticker_count", adp["ticker_count"]],
                ["volume=0 列數", adp["volume_zero_rows"]],
                ["volume IS NULL 列數", adp["volume_null_rows"]],
                ["turnover_twd=0 列數", adp["turnover_zero_rows"]],
                ["OHLC 全等列數", adp["ohlc_all_equal_rows"]],
                ["close 等於前一交易日同檔收盤列數", adp["close_equals_prev_day_close_rows"]],
                ["（前一交易日可比較列數）", adp["prev_day_close_compared_rows"]],
                ["pe_ratio 非 NULL 列數", adp["pe_ratio_non_null_rows"]],
            ],
        )
    )
    add("")
    lines.extend(
        _md_table(
            ["basis", "data_version", "row_count", "ticker_count", "value IS NULL"],
            [
                [r["basis"], r["data_version"], r["row_count"], r["ticker_count"], r["null_rows"]]
                for r in anomaly["price_observations_by_basis"]
            ]
            or [["（無列）", "", 0, 0, 0]],
        )
    )
    add("")
    add(f"- `benchmark_series`（{meta['series_id']}）列數：**{anomaly['benchmark_series_rows']}**")
    add(f"- 其他 data_version 的觀測列數：{anomaly['price_observations_other_version_rows']:,}")
    raw_flat = anomaly["price_observations_flat"]["raw"]
    adj_flat = anomaly["price_observations_flat"]["adjusted"]
    add(
        f"- 平坦列偵測（{meta['data_version']}）：raw 四欄齊全 {raw_flat['tickers_with_all_four_fields']} 檔"
        f"（OHLC 全等 {raw_flat['tickers_ohlc_all_equal']} 檔）；adjusted 四欄齊全 "
        f"{adj_flat['tickers_with_all_four_fields']} 檔（OHLC 全等 {adj_flat['tickers_ohlc_all_equal']} 檔、"
        f"distinct close 值 {adj_flat['distinct_close_values']} 個）。"
    )
    add("")
    add(f"**結論**：{anomaly['conclusion']}")
    add("")

    # 4. 2025-08-01
    add(f"## 4. `{missing['date']}` 缺列")
    add("")
    add(f"- 是否為官方交易日：**{_fmt(missing['is_official_trading_day'])}**")
    add("")
    m_rows: list[list[Any]] = [
        ["daily_prices", missing["daily_prices"]["row_count"], missing["daily_prices"]["ticker_count"]]
    ]
    for r in missing["price_observations_by_basis"]:
        m_rows.append([f"price_observations/{r['basis']}", r["row_count"], r["ticker_count"]])
    m_rows.append(["benchmark_series", missing["benchmark_series_rows"], None])
    lines.extend(_md_table(["來源", "row_count", "ticker_count"], m_rows))
    add("")
    add(f"**說明**：{missing['conclusion']}")
    add("")

    # 5. Comparison
    add("## 5. `daily_prices` vs raw 與 vs adjusted 比對（共同 ticker×date）")
    add("")
    add(f"相等定義：`abs(daily_prices - observation) <= {meta['equal_tolerance']}`；其餘非 NULL 為不同。")
    add("")
    for basis in ("raw", "adjusted"):
        cb = comp[basis]
        add(f"### 5.{1 if basis == 'raw' else 2} `daily_prices` vs {basis}")
        add("")
        add("#### close 總覽")
        add("")
        c = cb["fields"]["close"]
        lines.extend(
            _md_table(
                ["common", "equal", "diff", "null（任一方 NULL）", "conflict（同鍵多值不一致）"],
                [[c["common"], c["equal"], c["diff"], c["null"], c["conflict"]]],
            )
        )
        add("")
        add("#### close 不同筆數依年份分布")
        add("")
        if cb["close_by_year"]:
            lines.extend(
                _md_table(
                    ["year", "common", "equal", "diff", "null", "conflict"],
                    [
                        [r["year"], r["common"], r["equal"], r["diff"], r["null"], r["conflict"]]
                        for r in cb["close_by_year"]
                    ],
                )
            )
        else:
            add("（無共同資料）")
        add("")
        add(f"#### close 不同樣本（最多 {sample_limit} 筆；不同共 {cb['close_diff_count']:,} 筆）")
        add("")
        if cb["close_samples"]:
            lines.extend(
                _md_table(
                    ["ticker", "trade_date", "daily_close", "observation_close", "obs_max", "n_values", "abs_diff"],
                    [
                        [
                            s["ticker"],
                            s["trade_date"],
                            s["daily_close"],
                            s["observation_close"],
                            s["observation_close_max"],
                            s["n_values"],
                            s["abs_diff"],
                        ]
                        for s in cb["close_samples"]
                    ],
                )
            )
            if cb["close_diff_count"] > len(cb["close_samples"]):
                add("")
                add(
                    f"（樣本僅列前 {len(cb['close_samples'])} 筆；完整清單不輸出，避免巨大 CSV。"
                    f"CSV：`{CSV_MISMATCH_RAW if basis == 'raw' else CSV_MISMATCH_ADJUSTED}`）"
                )
        else:
            add("（無不同樣本）")
        add("")
        add("#### open/high/low 彙總（同「共同／相等／不同／NULL」）")
        add("")
        lines.extend(
            _md_table(
                ["field", "common", "equal", "diff", "null", "conflict"],
                [
                    [f, cb["fields"][f]["common"], cb["fields"][f]["equal"], cb["fields"][f]["diff"], cb["fields"][f]["null"], cb["fields"][f]["conflict"]]
                    for f in ("open", "high", "low", "close")
                ],
            )
        )
        add("")

    # 6. Ex-dividend samples
    add("## 6. 除權息差異樣例（2330）")
    add("")
    add(f"- 樣例日期：{', '.join(f'`{d}`' for d in exdiv['dates'])}")
    add("")
    daily_by_date = {r["trade_date"]: r for r in exdiv["daily_prices"]}
    obs_close: dict[tuple[str, str], dict[str, Any]] = {}
    for r in exdiv["price_observations"]:
        if r["field"] == "close":
            obs_close[(r["trade_date"], r["basis"])] = r
    ex_rows: list[list[Any]] = []
    for date in exdiv["dates"]:
        d = daily_by_date.get(date)
        raw_c = obs_close.get((date, "raw"))
        adj_c = obs_close.get((date, "adjusted"))
        ex_rows.append(
            [
                date,
                d["close"] if d else None,
                raw_c["value"] if raw_c else None,
                adj_c["value"] if adj_c else None,
                raw_c["source"] if raw_c else None,
                adj_c["source"] if adj_c else None,
                d["pe_ratio"] if d else None,
            ]
        )
    lines.extend(
        _md_table(
            ["trade_date", "daily_prices close", "raw close", "adjusted close", "raw source", "adjusted source", "daily pe_ratio"],
            ex_rows,
        )
    )
    add("")
    if exdiv["price_observations"]:
        add("#### 觀測明細（close 以外欄位亦列出）")
        add("")
        lines.extend(
            _md_table(
                ["trade_date", "basis", "field", "value", "source", "adjustment_method"],
                [
                    [r["trade_date"], r["basis"], r["field"], r["value"], r["source"], r["adjustment_method"]]
                    for r in exdiv["price_observations"]
                ],
            )
        )
        add("")
    rc = exdiv["recombine"]
    add(
        f"- 自 `{rc['from_date']}` 起 raw 與 adjusted 的 close 比對：{rc['compared_dates']:,} 日、"
        f"相等 {rc['equal_dates']:,} 日、不同 {rc['diff_dates']:,} 日（all_equal={_fmt(rc['all_equal'])}）；"
        f"最後一個 raw != adjusted 的日期：`{rc['last_diff_date']}`。"
    )
    add(f"- {exdiv['note']}")
    add("")

    # 7. raw NULL summary
    add("## 7. raw `value IS NULL` 摘要")
    add("")
    add(
        f"- 總數：**{null_raw['total']:,}** 列（`basis='raw'`、`data_version={meta['data_version']}`；"
        f"不填 0、不替代來源）。"
    )
    add("")
    lines.extend(
        _md_table(
            ["source", "null_rows", "ticker_count", "date_count", "first_date", "last_date"],
            [
                [r["source"], r["null_rows"], r["ticker_count"], r["date_count"], r["first_date"], r["last_date"]]
                for r in null_raw["by_source"]
            ]
            or [["（無）", 0, 0, 0, None, None]],
        )
    )
    add("")
    add(f"### top tickers（最多 {null_raw['top_tickers_limit']} 筆，依 NULL 列數排序）")
    add("")
    if null_raw["top_tickers"]:
        lines.extend(
            _md_table(
                ["ticker", "source", "null_rows", "date_count", "first_date", "last_date"],
                [
                    [r["ticker"], r["source"], r["null_rows"], r["date_count"], r["first_date"], r["last_date"]]
                    for r in null_raw["top_tickers"]
                ],
            )
        )
    else:
        add("（無）")
    add("")

    # 8. Coverage
    add("## 8. 覆蓋摘要（對官方日曆）")
    add("")
    add(f"- 官方日曆（`{meta['series_id']}`）天數：**{cov['official_calendar_days']:,}**")
    add("")
    cov_rows: list[list[Any]] = []
    for basis in ("raw", "adjusted"):
        c = cov[basis]
        cov_rows.append(
            [
                basis,
                c["ticker_count"],
                c["classification"]["complete"],
                c["classification"]["pre_listing_only"],
                c["classification"]["in_range_gaps"],
                c["classification"]["no_official_dates"],
                c["observed_ticker_days"],
                c["expected_ticker_days"],
                c["missing_ticker_days"],
                c["pre_listing_missing_ticker_days"],
                c["in_range_gap_ticker_days"],
                c["non_official_date_ticker_days"],
            ]
        )
    lines.extend(
        _md_table(
            [
                "basis",
                "tickers",
                "完整",
                "僅上市前缺漏",
                "區間內少量缺漏",
                "無官方日期",
                "observed ticker-days",
                "expected ticker-days",
                "missing ticker-days",
                "上市前缺漏 ticker-days",
                "區間內缺漏 ticker-days",
                "非官方日期 ticker-days",
            ],
            cov_rows,
        )
    )
    add("")
    for basis in ("raw", "adjusted"):
        c = cov[basis]
        gaps = c["gap_tickers"]
        add(f"### 8.{1 if basis == 'raw' else 2} {basis} 區間內缺漏 tickers（共 {len(gaps)} 檔）")
        add("")
        if gaps:
            lines.extend(
                _md_table(
                    ["ticker", "observed_days", "missing_days", "first_date", "last_date"],
                    [
                        [g["ticker"], g["observed_days"], g["missing_days"], g["first_date"], g["last_date"]]
                        for g in gaps[:sample_limit]
                    ],
                )
            )
            if len(gaps) > sample_limit:
                add("")
                add(f"（僅列前 {sample_limit} 檔；完整清單見 `{SUMMARY_FILE}`）")
        else:
            add("（無）")
        add("")
    ref = cov["raw_gap_report_reference"]
    add("### 8.3 與 `RAW_GAP_REPORT.md` 對照")
    add("")
    lines.extend(
        _md_table(
            ["來源", "scope", "完整", "僅上市前缺漏", "區間內少量缺漏", "區間內缺漏 ticker-days"],
            [
                [
                    "本報告 raw（實測）",
                    f"全部 {cov['raw']['ticker_count']} 檔",
                    cov["raw"]["classification"]["complete"],
                    cov["raw"]["classification"]["pre_listing_only"],
                    cov["raw"]["classification"]["in_range_gaps"],
                    cov["raw"]["in_range_gap_ticker_days"],
                ],
                [
                    "RAW_GAP_REPORT（引用）",
                    ref["scope"],
                    ref["complete"],
                    ref["pre_listing_only"],
                    ref["in_range_gaps"],
                    ref["in_range_gap_ticker_days"],
                ],
            ],
        )
    )
    add("")
    add(
        f"說明：`RAW_GAP_REPORT.md`（`{ref['source']}`）的分類對象是 89 檔 raw 重跑目標（250 檔的子集），"
        "本報告為全部 250 檔的分類，範圍不同，數字不可直接視為相等；兩者皆以官方日曆為準。"
    )
    add("")

    # 9. Limitations & conclusions
    add("## 9. 限制與結論")
    add("")
    for item in summary["limitations"]:
        add(f"- {item}")
    add("- 本報告不改變任何讀取者或資料，也不代表策略有效；模型／策略 **NOT VERIFIED**。")
    add("")
    return "\n".join(lines) + "\n"


def _write_csv(path: Path, fieldnames: Sequence[str], rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(fieldnames), lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in fieldnames})


def _write_csvs(summary: dict[str, Any], out_dir: Path) -> None:
    limit = int(summary["meta"]["sample_limit"])
    comp = summary["comparison"]
    _write_csv(out_dir / CSV_MISMATCH_RAW, MISMATCH_COLUMNS, comp["raw"]["close_samples"][:limit])
    _write_csv(out_dir / CSV_MISMATCH_ADJUSTED, MISMATCH_COLUMNS, comp["adjusted"]["close_samples"][:limit])

    cal = summary["calendar"]
    cal_rows: list[dict[str, Any]] = []

    def add_cat(category: str, items: list[dict[str, Any]]) -> None:
        for item in items[:limit]:
            cal_rows.append(
                {"category": category, "trade_date": item["trade_date"], "rows": item.get("daily_rows", item.get("row_count"))}
            )

    add_cat("daily_only_in_overlap", cal["daily_only_dates_in_overlap"])
    for d in cal["official_dates_missing_in_daily"][:limit]:
        cal_rows.append({"category": "official_missing_in_daily", "trade_date": d, "rows": ""})
    add_cat("daily_after_official_max_freshness", cal["daily_dates_after_official_max"])
    add_cat("daily_before_official_min", cal["daily_dates_before_official_min"])
    add_cat("raw_non_official", cal["raw_non_official_dates"])
    add_cat("adjusted_non_official", cal["adjusted_non_official_dates"])
    _write_csv(out_dir / CSV_CALENDAR_DIFF, CALENDAR_DIFF_COLUMNS, cal_rows)

    null_raw = summary["null_raw"]
    null_rows: list[dict[str, Any]] = [
        {
            "category": "total",
            "key": f"raw:{summary['meta']['data_version']}",
            "null_rows": null_raw["total"],
            "date_count": "",
            "ticker_count": "",
            "first_date": "",
            "last_date": "",
        }
    ]
    for r in null_raw["by_source"]:
        if len(null_rows) >= limit:
            break
        null_rows.append(
            {
                "category": "by_source",
                "key": r["source"],
                "null_rows": r["null_rows"],
                "date_count": r["date_count"],
                "ticker_count": r["ticker_count"],
                "first_date": r["first_date"],
                "last_date": r["last_date"],
            }
        )
    for r in null_raw["top_tickers"]:
        if len(null_rows) >= limit:
            break
        null_rows.append(
            {
                "category": "top_ticker",
                "key": r["ticker"],
                "null_rows": r["null_rows"],
                "date_count": r["date_count"],
                "ticker_count": "",
                "first_date": r["first_date"],
                "last_date": r["last_date"],
            }
        )
    _write_csv(out_dir / CSV_NULL_RAW, NULL_RAW_COLUMNS, null_rows[:limit])


def run_comparison(
    db_path: str | Path,
    *,
    data_version: str = DEFAULT_DATA_VERSION,
    series_id: str = DEFAULT_SERIES_ID,
    sample_limit: int = DEFAULT_SAMPLE_LIMIT,
    out_dir: str | Path | None = DEFAULT_OUT_DIR,
) -> dict[str, Any]:
    """Open the DB read-only, build the summary, and write report artefacts."""
    started = time.monotonic()
    conn = connect_readonly(db_path)
    try:
        summary = build_comparison(
            conn,
            db_path=db_path,
            data_version=data_version,
            series_id=series_id,
            sample_limit=sample_limit,
        )
    finally:
        conn.close()

    summary["meta"]["elapsed_seconds"] = round(time.monotonic() - started, 3)
    report_text = render_report(summary)
    summary["meta"]["report_bytes"] = len(report_text.encode("utf-8"))

    if out_dir is not None:
        out = Path(out_dir).expanduser()
        out.mkdir(parents=True, exist_ok=True)
        (out / REPORT_FILE).write_text(report_text, encoding="utf-8")
        (out / SUMMARY_FILE).write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        _write_csvs(summary, out)
    return summary
