"""Tests for the P2 ``benchmark_series`` contract and normalised CSV parsing (AC-3).

Synthetic CSV files and synthetic SQLite under ``tmp_path`` only; no network.
"""

from __future__ import annotations

import sqlite3

import pandas as pd
import pytest

from tw_gm.data.benchmark import (
    BENCHMARK_CSV_REQUIRED_COLUMNS,
    BenchmarkCsvError,
    TAIEX_TOTAL_RETURN_SERIES_ID,
    load_benchmark_series,
    parse_benchmark_csv,
    upsert_benchmark_series,
)
from tw_gm.db.repository import BENCHMARK_SERIES_COLUMNS, MarketRepository

SOURCE = "TWSE_OFFICIAL_CSV"
DATA_VERSION = "2026-12-26"
FETCHED_AT = "2026-12-26T15:00:00+08:00"
SERIES = TAIEX_TOTAL_RETURN_SERIES_ID
ROW_KEYS = {
    "series_id", "trade_date", "value", "source", "data_version", "fetched_at", "quality_flags_json",
}


def _write_csv(tmp_path, text: str, name: str = "taiex_total_return.csv"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _parse(path, **overrides):
    kwargs = dict(series_id=SERIES, source=SOURCE, data_version=DATA_VERSION, fetched_at=FETCHED_AT)
    kwargs.update(overrides)
    return parse_benchmark_csv(path, **kwargs)


# ---------------------------------------------------------------------------
# parse_benchmark_csv
# ---------------------------------------------------------------------------


def test_parse_benchmark_csv_parses_normal_csv_and_keeps_missing_value_null(tmp_path):
    path = _write_csv(
        tmp_path,
        "trade_date,value\n2025-01-06,18120.25\n2025-01-02,18000.5\n2025-01-03,\n",
    )
    rows = _parse(path)
    assert [r["trade_date"] for r in rows] == ["2025-01-02", "2025-01-03", "2025-01-06"]
    assert [r["value"] for r in rows] == [pytest.approx(18000.5), None, pytest.approx(18120.25)]
    for r in rows:
        assert set(r) == ROW_KEYS
        assert r["series_id"] == SERIES
        assert r["source"] == SOURCE
        assert r["data_version"] == DATA_VERSION
        assert r["fetched_at"] == FETCHED_AT
        assert r["quality_flags_json"] == "[]"
    # missing value is None (NULL), never coerced to 0
    assert rows[1]["value"] is None
    assert BENCHMARK_CSV_REQUIRED_COLUMNS == ("trade_date", "value")


def test_parse_benchmark_csv_accepts_bom_extra_columns_and_zero_value(tmp_path):
    path = _write_csv(
        tmp_path,
        "\ufefftrade_date,value,note\n2025-01-02,0.0,zero is a real value\n",
        name="bom.csv",
    )
    rows = _parse(path)
    assert len(rows) == 1
    assert rows[0]["value"] == 0.0
    assert rows[0]["value"] is not None


def test_parse_benchmark_csv_header_only_is_empty_list(tmp_path):
    path = _write_csv(tmp_path, "trade_date,value\n")
    assert _parse(path) == []


def test_parse_benchmark_csv_rejects_missing_columns(tmp_path):
    only_date = _write_csv(tmp_path, "trade_date\n2025-01-02\n", name="no_value.csv")
    with pytest.raises(BenchmarkCsvError):
        _parse(only_date)
    only_value = _write_csv(tmp_path, "value\n18000.0\n", name="no_date.csv")
    with pytest.raises(BenchmarkCsvError):
        _parse(only_value)
    empty = _write_csv(tmp_path, "", name="empty.csv")
    with pytest.raises(BenchmarkCsvError):
        _parse(empty)


def test_parse_benchmark_csv_rejects_invalid_dates(tmp_path):
    for bad, name in [
        ("2025/01/02", "slash.csv"),
        ("20250102", "compact.csv"),
        ("2025-02-30", "impossible.csv"),
        ("", "empty_date.csv"),
        ("2025-1-2", "short.csv"),
    ]:
        path = _write_csv(tmp_path, f"trade_date,value\n{bad},18000.0\n", name=name)
        with pytest.raises(BenchmarkCsvError):
            _parse(path)


def test_parse_benchmark_csv_rejects_duplicate_dates(tmp_path):
    path = _write_csv(
        tmp_path,
        "trade_date,value\n2025-01-02,18000.0\n2025-01-03,18010.0\n2025-01-02,18020.0\n",
    )
    with pytest.raises(BenchmarkCsvError, match="duplicate"):
        _parse(path)


def test_parse_benchmark_csv_rejects_non_numeric_value(tmp_path):
    path = _write_csv(tmp_path, "trade_date,value\n2025-01-02,abc\n")
    with pytest.raises(BenchmarkCsvError):
        _parse(path)


def test_parse_benchmark_csv_rejects_twii_price_index_and_bad_metadata(tmp_path):
    path = _write_csv(tmp_path, "trade_date,value\n2025-01-02,23000.0\n")
    for forbidden in ("^TWII", "TWII"):
        with pytest.raises(ValueError):
            _parse(path, series_id=forbidden)
    with pytest.raises(ValueError):
        _parse(path, series_id="")
    with pytest.raises(ValueError):
        _parse(path, source="")
    with pytest.raises(ValueError):
        _parse(path, data_version="  ")
    with pytest.raises(ValueError):
        _parse(path, fetched_at="")
    with pytest.raises(FileNotFoundError):
        _parse(tmp_path / "missing.csv")


# ---------------------------------------------------------------------------
# upsert_benchmark_series / load_benchmark_series
# ---------------------------------------------------------------------------


def test_upsert_and_load_taiex_total_return_roundtrip(tmp_path):
    repo = MarketRepository(tmp_path / "bench.sqlite")
    path = _write_csv(
        tmp_path,
        "trade_date,value\n2025-01-02,18000.5\n2025-01-03,\n2025-01-06,18120.25\n",
    )
    rows = _parse(path)
    assert upsert_benchmark_series(repo, rows) == 3

    df = load_benchmark_series(repo, SERIES)
    assert len(df) == 3
    assert list(df.columns) == list(BENCHMARK_SERIES_COLUMNS)
    assert df["trade_date"].tolist() == ["2025-01-02", "2025-01-03", "2025-01-06"]
    assert set(df["series_id"]) == {SERIES}
    assert set(df["source"]) == {SOURCE}
    assert set(df["data_version"]) == {DATA_VERSION}
    assert df["value"].iloc[0] == pytest.approx(18000.5)
    assert pd.isna(df["value"].iloc[1])  # NULL stays NULL, never 0
    assert df["value"].iloc[2] == pytest.approx(18120.25)

    ranged = load_benchmark_series(repo, SERIES, start_date="2025-01-03", end_date="2025-01-06")
    assert ranged["trade_date"].tolist() == ["2025-01-03", "2025-01-06"]

    assert load_benchmark_series(repo, "UNKNOWN_SERIES").empty


def test_benchmark_series_conflict_updates_and_versions_are_separate(tmp_path):
    repo = MarketRepository(tmp_path / "versions.sqlite")
    base = {
        "series_id": SERIES, "trade_date": "2025-01-02", "value": 18000.0,
        "source": SOURCE, "data_version": "v1", "fetched_at": FETCHED_AT, "quality_flags_json": "[]",
    }
    repo.upsert_benchmark_series([base])
    repo.upsert_benchmark_series([{**base, "value": 18001.0, "fetched_at": "2026-12-27T09:00:00+08:00"}])
    repo.upsert_benchmark_series([{**base, "value": 18002.0, "data_version": "v2"}])
    repo.upsert_benchmark_series([{**base, "value": 18003.0, "source": "OTHER_SOURCE"}])

    df = repo.load_benchmark_series(SERIES)
    assert len(df) == 3
    v1 = df[(df["source"] == SOURCE) & (df["data_version"] == "v1")]
    assert len(v1) == 1
    assert v1.iloc[0]["value"] == pytest.approx(18001.0)
    assert v1.iloc[0]["fetched_at"] == "2026-12-27T09:00:00+08:00"

    only_v2 = repo.load_benchmark_series(SERIES, data_version="v2")
    assert len(only_v2) == 1
    assert only_v2.iloc[0]["value"] == pytest.approx(18002.0)

    only_other_source = repo.load_benchmark_series(SERIES, source="OTHER_SOURCE")
    assert len(only_other_source) == 1


def test_twii_price_index_is_never_stored_or_loaded_as_benchmark(tmp_path):
    repo = MarketRepository(tmp_path / "twii.sqlite")
    base = {
        "series_id": SERIES, "trade_date": "2025-01-02", "value": 18000.0,
        "source": SOURCE, "data_version": "v1", "fetched_at": FETCHED_AT,
    }
    with pytest.raises(ValueError):
        repo.upsert_benchmark_series([{**base, "series_id": "^TWII"}])
    with pytest.raises(ValueError):
        repo.upsert_benchmark_series([{**base, "series_id": "TWII"}])
    with pytest.raises(ValueError):
        repo.load_benchmark_series("^TWII")
    assert repo.load_benchmark_series(SERIES).empty

    # other series are kept separate; TAIEX_TOTAL_RETURN only returns its own rows
    repo.upsert_benchmark_series([base, {**base, "series_id": "TAIEX_50_TOTAL_RETURN", "value": 9999.0}])
    df = repo.load_benchmark_series(SERIES)
    assert len(df) == 1
    assert df.iloc[0]["value"] == pytest.approx(18000.0)
    assert set(df["series_id"]) == {SERIES}


def test_benchmark_series_invalid_rows_rejected_before_any_write(tmp_path):
    repo = MarketRepository(tmp_path / "bad_rows.sqlite")
    good = {
        "series_id": SERIES, "trade_date": "2025-01-02", "value": 18000.0,
        "source": SOURCE, "data_version": "v1", "fetched_at": FETCHED_AT, "quality_flags_json": "[]",
    }
    bad_rows = [
        {**good, "series_id": ""},
        {**good, "trade_date": "20250102"},
        {**good, "trade_date": "2025-13-01"},
        {**good, "trade_date": None},
        {**good, "source": ""},
        {**good, "data_version": ""},
        {**good, "fetched_at": None},
        {**good, "value": "not-a-number"},
        {**good, "quality_flags_json": "not json"},
        {**good, "quality_flags_json": '{"a": 1}'},
    ]
    for bad in bad_rows:
        with pytest.raises(ValueError):
            repo.upsert_benchmark_series([bad])
    with pytest.raises(ValueError):
        repo.upsert_benchmark_series([good, {**good, "trade_date": "bad-date"}])
    assert repo.load_benchmark_series(SERIES).empty
    assert repo.upsert_benchmark_series([]) == 0
    assert repo.upsert_benchmark_series(None) == 0
    assert repo.upsert_benchmark_series(pd.DataFrame()) == 0


def test_benchmark_series_table_schema_and_primary_key(tmp_path):
    repo = MarketRepository(tmp_path / "schema.sqlite")
    conn = sqlite3.connect(repo.db_path)
    try:
        info = conn.execute("PRAGMA table_info(benchmark_series)").fetchall()
        assert [r[1] for r in info] == list(BENCHMARK_SERIES_COLUMNS)
        pk = [r[1] for r in sorted((r for r in info if r[5] > 0), key=lambda r: r[5])]
        assert pk == ["series_id", "trade_date", "source", "data_version"]
        # NULL value is allowed at DB level (missing observation, not 0)
        conn.execute(
            "INSERT INTO benchmark_series (series_id, trade_date, value, source, data_version, fetched_at) "
            "VALUES ('TAIEX_TOTAL_RETURN', '2025-01-02', NULL, 's', 'v1', '2026-12-26T15:00:00+08:00')"
        )
        row = conn.execute("SELECT value FROM benchmark_series").fetchone()
        assert row[0] is None
    finally:
        conn.close()
