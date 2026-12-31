"""Tests for the read-only price panel interface (TASK-20261230-001, SPEC §3.1).

All tests are offline: every database is a synthetic SQLite file under pytest
``tmp_path`` built from the real ``src/tw_gm/db/schema.sql``. Tests never read
the canonical ``data/`` directory, ``.env`` or the network.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from tw_gm.data.price_panel import load_price_panel, official_trading_calendar
from tw_gm.db.repository import PRICE_OBSERVATION_FIELDS, TAIEX_TOTAL_RETURN_SERIES_ID

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "src" / "tw_gm" / "db" / "schema.sql"
FETCHED_AT = "2026-12-26T15:00:00+08:00"
DV = "panel-v1"
DV_OTHER = "panel-v2"
DV_CONFLICT = "conflict-v1"
BENCHMARK_DV = "twse_mfi94u-20261227"

CALENDAR = [
    "2026-12-01",
    "2026-12-02",
    "2026-12-03",
    "2026-12-04",
    "2026-12-07",
    "2026-12-08",
    "2026-12-09",
    "2026-12-10",
]
NON_OFFICIAL = "2026-10-23"


def _new_db(tmp_path: Path, name: str = "panel.sqlite") -> Path:
    path = tmp_path / name
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()
    return path


def _insert_benchmark(conn: sqlite3.Connection, series_id: str, dates: list[str], source: str) -> None:
    conn.executemany(
        "INSERT INTO benchmark_series (series_id, trade_date, value, source, data_version, "
        "fetched_at, quality_flags_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(series_id, d, 1000.0 + i, source, BENCHMARK_DV, FETCHED_AT, "[]") for i, d in enumerate(dates)],
    )


def _insert_observations(conn: sqlite3.Connection, rows: list[tuple]) -> None:
    """rows: (ticker, trade_date, field, basis, value, source, data_version)."""
    conn.executemany(
        "INSERT INTO price_observations (ticker, trade_date, field, basis, value, source, "
        "source_field, data_version, adjustment_method, available_at, fetched_at, quality_flags_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                ticker,
                trade_date,
                field,
                basis,
                value,
                source,
                field,
                data_version,
                "none" if basis == "raw" else "yahoo_adj_close_ratio",
                None,
                FETCHED_AT,
                "[]",
            )
            for ticker, trade_date, field, basis, value, source, data_version in rows
        ],
    )


def _seed(tmp_path: Path, name: str = "panel.sqlite") -> Path:
    path = _new_db(tmp_path, name)
    conn = sqlite3.connect(path)
    try:
        # Official calendar comes from benchmark_series TAIEX_TOTAL_RETURN only.
        _insert_benchmark(conn, TAIEX_TOTAL_RETURN_SERIES_ID, CALENDAR, "twse_taiex_total_return")
        # Other series ids must never leak into the official calendar.
        _insert_benchmark(conn, "^TWII", ["2026-12-05"], "yahoo")
        _insert_benchmark(conn, "OTHER_SERIES", ["2026-12-06"], "synthetic")

        rows: list[tuple] = []
        # 2330 raw: all calendar dates except 2026-12-03 (missing observation day).
        for idx, date in enumerate(CALENDAR):
            if date == "2026-12-03":
                continue
            close = 100.0 + idx
            ohlc = {"open": close - 1.0, "high": close + 1.0, "low": close - 2.0, "close": close}
            for field, value in ohlc.items():
                rows.append(("2330", date, field, "raw", value, "twse", DV))
            if date == "2026-12-01":
                # Same-value duplicate from a second source -> merged.
                for field, value in ohlc.items():
                    rows.append(("2330", date, field, "raw", value, "tpex", DV))
        # 2330 adjusted: all calendar dates (close = raw close - 5.0) + non-official flat date.
        for idx, date in enumerate(CALENDAR):
            close = 95.0 + idx
            ohlc = {"open": close - 1.0, "high": close + 1.0, "low": close - 2.0, "close": close}
            for field, value in ohlc.items():
                rows.append(("2330", date, field, "adjusted", value, "yahoo", DV))
        for field in PRICE_OBSERVATION_FIELDS:
            rows.append(("2330", NON_OFFICIAL, field, "adjusted", 999.0, "yahoo", DV))

        # 2454 raw: 0.0 close on 12-01 (zero is not missing), NULL open rows on 12-04
        # (all-NULL merge -> NaN), NULL + value open on 12-02 (merged to value).
        for field, value in {"open": 10.0, "high": 11.0, "low": 9.0, "close": 0.0}.items():
            rows.append(("2454", "2026-12-01", field, "raw", value, "twse", DV))
        rows.append(("2454", "2026-12-02", "open", "raw", 5.0, "twse", DV))
        rows.append(("2454", "2026-12-02", "open", "raw", None, "tpex", DV))
        for field, value in {"high": 7.0, "low": 4.0, "close": 6.0}.items():
            rows.append(("2454", "2026-12-02", field, "raw", value, "twse", DV))
        rows.append(("2454", "2026-12-04", "open", "raw", None, "twse", DV))
        rows.append(("2454", "2026-12-04", "open", "raw", None, "tpex", DV))
        for field, value in {"high": 21.0, "low": 19.0, "close": 20.0}.items():
            rows.append(("2454", "2026-12-04", field, "raw", value, "twse", DV))

        # 2317 adjusted: only on the non-official date -> never enters the panel.
        for field in PRICE_OBSERVATION_FIELDS:
            rows.append(("2317", NON_OFFICIAL, field, "adjusted", 50.0, "yahoo", DV))

        # Another data_version must never mix into DV.
        for field in PRICE_OBSERVATION_FIELDS:
            rows.append(("2330", "2026-12-01", field, "raw", 555.0, "twse", DV_OTHER))

        # Conflicting non-NULL values for the same (ticker, trade_date, field).
        rows.append(("9999", "2026-12-02", "close", "raw", 10.0, "src-a", DV_CONFLICT))
        rows.append(("9999", "2026-12-02", "close", "raw", 10.5, "src-b", DV_CONFLICT))
        rows.append(("9999", "2026-12-02", "open", "raw", 9.0, "src-a", DV_CONFLICT))

        _insert_observations(conn, rows)

        # Legacy daily_prices rows exist too; the panel must never read them.
        conn.executemany(
            "INSERT INTO daily_prices (ticker, trade_date, open, high, low, close, volume) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("2330", "2026-12-01", 777.0, 778.0, 776.0, 777.0, 100.0),
                ("8888", "2026-12-01", 1.0, 2.0, 0.5, 1.5, 10.0),
            ],
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return _seed(tmp_path)


@pytest.fixture
def conn(db_path: Path):
    connection = sqlite3.connect(db_path)
    try:
        yield connection
    finally:
        connection.close()


# ---------------------------------------------------------------------------
# Argument validation
# ---------------------------------------------------------------------------


def test_basis_missing_or_invalid_raises_value_error(conn):
    with pytest.raises(ValueError, match="basis"):
        load_price_panel(conn, data_version=DV)  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="basis"):
        load_price_panel(conn, basis=None, data_version=DV)
    with pytest.raises(ValueError, match="basis"):
        load_price_panel(conn, basis="unknown", data_version=DV)
    with pytest.raises(ValueError, match="basis"):
        load_price_panel(conn, basis="RAW", data_version=DV)


def test_data_version_missing_or_empty_raises_value_error(conn):
    with pytest.raises(ValueError, match="data_version"):
        load_price_panel(conn, basis="raw")  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="data_version"):
        load_price_panel(conn, basis="raw", data_version=None)
    with pytest.raises(ValueError, match="data_version"):
        load_price_panel(conn, basis="raw", data_version="")
    with pytest.raises(ValueError, match="data_version"):
        load_price_panel(conn, basis="raw", data_version="   ")


@pytest.mark.parametrize(
    "fields",
    [(), [], ("open", "open"), ("close", "close"), ("volume",), ("Open",), ("open", "close", "open"), "open", None],
)
def test_invalid_fields_raise_value_error(conn, fields):
    with pytest.raises(ValueError):
        load_price_panel(conn, basis="raw", data_version=DV, fields=fields)


def test_forbidden_series_ids_rejected(conn):
    for series_id in ("^TWII", "TWII", " ^TWII "):
        with pytest.raises(ValueError):
            official_trading_calendar(conn, series_id=series_id)
        with pytest.raises(ValueError):
            load_price_panel(conn, basis="raw", data_version=DV, series_id=series_id)


def test_invalid_dates_raise_value_error(conn):
    with pytest.raises(ValueError):
        official_trading_calendar(conn, start_date="2026/12/01")
    with pytest.raises(ValueError):
        official_trading_calendar(conn, end_date="2026-02-30")
    with pytest.raises(ValueError):
        load_price_panel(conn, basis="raw", data_version=DV, start_date="bad")
    with pytest.raises(ValueError):
        load_price_panel(conn, basis="raw", data_version=DV, end_date="2026-13-01")


# ---------------------------------------------------------------------------
# official_trading_calendar
# ---------------------------------------------------------------------------


def test_official_trading_calendar_sorted_and_only_benchmark(conn):
    dates = official_trading_calendar(conn)
    assert dates == CALENDAR
    assert dates == sorted(dates)
    # Other series (^TWII / OTHER_SERIES) are excluded.
    assert "2026-12-05" not in dates
    assert "2026-12-06" not in dates
    assert NON_OFFICIAL not in dates


def test_official_trading_calendar_date_range(conn):
    assert official_trading_calendar(conn, start_date="2026-12-02", end_date="2026-12-04") == [
        "2026-12-02",
        "2026-12-03",
        "2026-12-04",
    ]
    assert official_trading_calendar(conn, start_date="2026-12-09") == ["2026-12-09", "2026-12-10"]
    assert official_trading_calendar(conn, end_date="2026-12-01") == ["2026-12-01"]
    assert official_trading_calendar(conn, start_date="2030-01-01") == []


def test_official_trading_calendar_empty_table_returns_empty_list(tmp_path):
    path = _new_db(tmp_path, "empty.sqlite")
    conn = sqlite3.connect(path)
    try:
        assert official_trading_calendar(conn) == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Panel shape / calendar alignment / missing values
# ---------------------------------------------------------------------------


def test_panel_columns_and_shape(conn):
    panel = load_price_panel(conn, basis="raw", data_version=DV)
    assert list(panel.columns) == [
        "ticker",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "basis",
        "data_version",
    ]
    # Default tickers: distinct tickers present for raw + DV (sorted).
    assert sorted(panel["ticker"].unique().tolist()) == ["2330", "2454"]
    # Full grid: tickers x official calendar dates.
    assert len(panel) == 2 * len(CALENDAR)
    assert set(panel["trade_date"]) == set(CALENDAR)
    assert NON_OFFICIAL not in set(panel["trade_date"])
    assert (panel["basis"] == "raw").all()
    assert (panel["data_version"] == DV).all()
    assert panel.duplicated(["ticker", "trade_date"]).sum() == 0
    assert not panel.duplicated(["ticker", "trade_date"]).any()


def test_missing_observation_and_null_are_nan_not_zero(conn):
    panel = load_price_panel(conn, basis="raw", data_version=DV)
    by_key = panel.set_index(["ticker", "trade_date"])
    # 2330 has no observation at all on 2026-12-03 -> NaN on every field.
    row = by_key.loc[("2330", "2026-12-03")]
    for field in PRICE_OBSERVATION_FIELDS:
        assert pd.isna(row[field])
    # 2454 close 0.0 is a real zero, not missing.
    assert by_key.loc[("2454", "2026-12-01"), "close"] == 0.0
    assert not pd.isna(by_key.loc[("2454", "2026-12-01"), "close"])
    # 2454 2026-12-04 open is NULL from every source -> NaN.
    assert pd.isna(by_key.loc[("2454", "2026-12-04"), "open"])
    # No calendar date is dropped just because there is no observation.
    assert ("2454", "2026-12-03") in by_key.index


def test_calendar_date_without_observation_still_present(conn):
    panel = load_price_panel(conn, basis="raw", data_version=DV, tickers=["2330"])
    dates = panel["trade_date"].tolist()
    assert dates == CALENDAR
    assert len(panel) == len(CALENDAR)
    row = panel.set_index("trade_date").loc["2026-12-03"]
    assert pd.isna(row["close"])


def test_non_official_observation_date_excluded(conn):
    adjusted = load_price_panel(conn, basis="adjusted", data_version=DV)
    assert NON_OFFICIAL not in set(adjusted["trade_date"])
    # 2330 adjusted close on 2026-12-01 is 95.0, not the non-official 999.0.
    by_key = adjusted.set_index(["ticker", "trade_date"])
    assert by_key.loc[("2330", "2026-12-01"), "close"] == 95.0
    # 2317 only has a non-official observation: its default range is that single
    # non-official date, so there are no official calendar dates -> empty panel.
    default_2317 = load_price_panel(conn, basis="adjusted", data_version=DV, tickers=["2317"])
    assert default_2317.empty
    # With an explicit official range, 2317 appears on the calendar grid as all NaN.
    only_2317 = load_price_panel(
        conn,
        basis="adjusted",
        data_version=DV,
        tickers=["2317"],
        start_date="2026-12-01",
        end_date="2026-12-10",
    )
    assert only_2317["trade_date"].tolist() == CALENDAR
    assert only_2317[list(PRICE_OBSERVATION_FIELDS)].isna().all().all()
    assert NON_OFFICIAL not in set(only_2317["trade_date"])


def test_basis_filter_raw_panel_does_not_contain_adjusted_values(conn):
    raw = load_price_panel(conn, basis="raw", data_version=DV, tickers=["2330"], fields=["close"])
    adjusted = load_price_panel(conn, basis="adjusted", data_version=DV, tickers=["2330"], fields=["close"])
    raw_1201 = raw.loc[raw["trade_date"] == "2026-12-01", "close"].iloc[0]
    adj_1201 = adjusted.loc[adjusted["trade_date"] == "2026-12-01", "close"].iloc[0]
    assert raw_1201 == 100.0
    assert adj_1201 == 95.0
    # 2026-12-03: raw missing -> NaN, adjusted present -> not taken from adjusted.
    assert pd.isna(raw.loc[raw["trade_date"] == "2026-12-03", "close"].iloc[0])
    assert adjusted.loc[adjusted["trade_date"] == "2026-12-03", "close"].iloc[0] == 97.0


def test_data_version_filter(conn):
    default = load_price_panel(conn, basis="raw", data_version=DV, tickers=["2330"], fields=["close"])
    other = load_price_panel(conn, basis="raw", data_version=DV_OTHER, tickers=["2330"], fields=["close"])
    assert default.loc[default["trade_date"] == "2026-12-01", "close"].iloc[0] == 100.0
    # Other version only has 2026-12-01 -> default range is that single day.
    assert other["trade_date"].tolist() == ["2026-12-01"]
    assert other["close"].iloc[0] == 555.0
    assert (other["data_version"] == DV_OTHER).all()
    # Unknown version -> empty DataFrame with schema columns.
    missing = load_price_panel(conn, basis="raw", data_version="does-not-exist")
    assert missing.empty
    assert list(missing.columns) == [
        "ticker",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "basis",
        "data_version",
    ]


# ---------------------------------------------------------------------------
# Multi-source merge / conflicts
# ---------------------------------------------------------------------------


def test_same_value_multiple_sources_merge(conn):
    panel = load_price_panel(conn, basis="raw", data_version=DV, tickers=["2330"])
    row = panel.set_index(["ticker", "trade_date"]).loc[("2330", "2026-12-01")]
    assert row["close"] == 100.0
    assert row["open"] == 99.0
    # 2454 12-02: one NULL + one value -> merged to the non-NULL value.
    panel2 = load_price_panel(conn, basis="raw", data_version=DV, tickers=["2454"])
    row2 = panel2.set_index(["ticker", "trade_date"]).loc[("2454", "2026-12-02")]
    assert row2["open"] == 5.0


def test_conflicting_values_raise_value_error_with_details(conn):
    with pytest.raises(ValueError) as excinfo:
        load_price_panel(conn, basis="raw", data_version=DV_CONFLICT)
    message = str(excinfo.value)
    assert "9999" in message
    assert "2026-12-02" in message
    assert "close" in message
    # Non-conflicting field (open) alone would load fine.
    panel = load_price_panel(conn, basis="raw", data_version=DV_CONFLICT, fields=["open"])
    assert panel["open"].iloc[0] == 9.0


# ---------------------------------------------------------------------------
# fields / tickers / date range
# ---------------------------------------------------------------------------


def test_fields_subset_follows_standard_order(conn):
    panel = load_price_panel(conn, basis="raw", data_version=DV, fields=("close", "open"))
    assert list(panel.columns) == ["ticker", "trade_date", "open", "close", "basis", "data_version"]
    panel_low = load_price_panel(conn, basis="raw", data_version=DV, fields=["low"])
    assert list(panel_low.columns) == ["ticker", "trade_date", "low", "basis", "data_version"]


def test_tickers_filter_dedupe_sort(conn):
    panel = load_price_panel(conn, basis="raw", data_version=DV, tickers=["2454", "2330", "2454"])
    assert sorted(panel["ticker"].unique().tolist()) == ["2330", "2454"]
    assert len(panel) == 2 * len(CALENDAR)
    # First rows follow sorted ticker order.
    assert panel["ticker"].iloc[0] == "2330"
    assert panel["ticker"].iloc[-1] == "2454"
    # Empty ticker list -> empty DataFrame with schema columns.
    empty = load_price_panel(conn, basis="raw", data_version=DV, tickers=[])
    assert empty.empty
    assert list(empty.columns) == [
        "ticker",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "basis",
        "data_version",
    ]
    # Given ticker with no observations -> empty DataFrame (no fallback).
    none_found = load_price_panel(conn, basis="raw", data_version=DV, tickers=["9999"])
    assert none_found.empty
    assert list(none_found.columns) == list(empty.columns)


def test_start_end_date_limits_align_with_calendar(conn):
    panel = load_price_panel(
        conn, basis="raw", data_version=DV, tickers=["2330"], start_date="2026-12-02", end_date="2026-12-04"
    )
    assert panel["trade_date"].tolist() == ["2026-12-02", "2026-12-03", "2026-12-04"]
    # Explicit bounds outside observations still use the official calendar.
    wide = load_price_panel(
        conn, basis="raw", data_version=DV, tickers=["2330"], start_date="2026-11-30", end_date="2026-12-11"
    )
    assert wide["trade_date"].tolist() == CALENDAR
    # Explicit range with no calendar dates -> empty DataFrame.
    no_calendar = load_price_panel(
        conn, basis="raw", data_version=DV, tickers=["2330"], start_date="2026-10-01", end_date="2026-10-31"
    )
    assert no_calendar.empty


# ---------------------------------------------------------------------------
# No fallback to daily_prices
# ---------------------------------------------------------------------------


def test_never_falls_back_to_daily_prices(tmp_path):
    path = _new_db(tmp_path, "daily_only.sqlite")
    conn = sqlite3.connect(path)
    try:
        conn.executemany(
            "INSERT INTO daily_prices (ticker, trade_date, open, high, low, close, volume) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [("2330", "2026-12-01", 1.0, 2.0, 0.5, 1.5, 10.0)],
        )
        conn.commit()
        panel = load_price_panel(conn, basis="raw", data_version=DV)
        assert panel.empty
        assert list(panel.columns) == [
            "ticker",
            "trade_date",
            "open",
            "high",
            "low",
            "close",
            "basis",
            "data_version",
        ]
        assert len(panel) == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Read-only guarantee
# ---------------------------------------------------------------------------


def test_panel_is_read_only_and_leaves_db_unchanged(tmp_path):
    path = _seed(tmp_path, "readonly.sqlite")
    assert not (tmp_path / "readonly.sqlite-wal").exists()
    assert not (tmp_path / "readonly.sqlite-shm").exists()
    before = _sha256(path)
    uri = f"file:{path}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    try:
        assert official_trading_calendar(conn) == CALENDAR
        load_price_panel(conn, basis="raw", data_version=DV)
        load_price_panel(conn, basis="adjusted", data_version=DV)
        assert conn.total_changes == 0
        assert not conn.in_transaction
    finally:
        conn.close()
    assert _sha256(path) == before
    assert not (tmp_path / "readonly.sqlite-wal").exists()
    assert not (tmp_path / "readonly.sqlite-shm").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["readonly.sqlite"]


def test_panel_does_not_modify_data_with_normal_connection(db_path):
    def snapshot(connection: sqlite3.Connection) -> list[tuple]:
        rows = connection.execute(
            "SELECT ticker, trade_date, field, basis, value, source, data_version "
            "FROM price_observations ORDER BY ticker, trade_date, field, basis, source, data_version"
        ).fetchall()
        bench = connection.execute(
            "SELECT series_id, trade_date, value, source, data_version FROM benchmark_series "
            "ORDER BY series_id, trade_date, source, data_version"
        ).fetchall()
        daily = connection.execute(
            "SELECT ticker, trade_date, close FROM daily_prices ORDER BY ticker, trade_date"
        ).fetchall()
        return [tuple(r) for r in rows], [tuple(r) for r in bench], [tuple(r) for r in daily]

    conn = sqlite3.connect(db_path)
    try:
        before = snapshot(conn)
        changes_before = conn.total_changes
        official_trading_calendar(conn)
        load_price_panel(conn, basis="raw", data_version=DV)
        load_price_panel(conn, basis="adjusted", data_version=DV, fields=("close",))
        assert conn.total_changes == changes_before
        assert snapshot(conn) == before
    finally:
        conn.close()
