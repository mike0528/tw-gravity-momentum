"""Tests for the P2 ``price_observations`` data contract (AC-1, AC-2).

All databases are synthetic SQLite files under pytest ``tmp_path``; no network,
no real data.
"""

from __future__ import annotations

import sqlite3

import pandas as pd
import pytest

from tw_gm.db.repository import (
    PRICE_OBSERVATION_COLUMNS,
    MarketRepository,
)

FETCHED_AT = "2026-12-26T14:00:00+08:00"


def _obs(**overrides):
    row = {
        "ticker": "2330",
        "trade_date": "2025-01-02",
        "field": "close",
        "basis": "raw",
        "value": 1000.0,
        "source": "TWSE_RAW",
        "source_field": "ClosingPrice",
        "data_version": "v1",
        "adjustment_method": "unknown",
        "available_at": None,
        "fetched_at": FETCHED_AT,
        "quality_flags_json": "[]",
    }
    row.update(overrides)
    return row


def _master(conn: sqlite3.Connection, kind: str) -> list[tuple]:
    return conn.execute(
        "SELECT name FROM sqlite_master WHERE type = ? ORDER BY name", (kind,)
    ).fetchall()


# ---------------------------------------------------------------------------
# AC-1: schema additions, legacy schema intact
# ---------------------------------------------------------------------------


def test_schema_adds_new_tables_and_indexes_without_breaking_legacy(tmp_path):
    db = tmp_path / "schema.sqlite"
    MarketRepository(db)
    conn = sqlite3.connect(db)
    try:
        tables = {r[0] for r in _master(conn, "table")}
        assert {"price_observations", "benchmark_series"} <= tables
        # legacy tables still present
        assert {
            "universe_stocks", "daily_prices", "daily_chips", "monthly_revenues",
            "quarterly_financials", "macro_series", "prediction_ledger",
            "prediction_outcomes", "forward_ledger", "forward_ledger_outcomes",
        } <= tables

        indexes = {r[0] for r in _master(conn, "index")}
        assert {"idx_price_obs_date", "idx_price_obs_source", "idx_benchmark_series_date"} <= indexes
        assert "idx_prices_date" in indexes  # legacy index untouched

        triggers = {r[0] for r in _master(conn, "trigger")}
        assert {
            "trg_fwd_ledger_no_update", "trg_fwd_ledger_no_delete",
            "trg_fwd_outcomes_no_update", "trg_fwd_outcomes_no_delete",
        } <= triggers

        price_obs_info = conn.execute("PRAGMA table_info(price_observations)").fetchall()
        assert [r[1] for r in price_obs_info] == list(PRICE_OBSERVATION_COLUMNS)
        pk_cols = [r[1] for r in sorted((r for r in price_obs_info if r[5] > 0), key=lambda r: r[5])]
        assert pk_cols == ["ticker", "trade_date", "field", "basis", "source", "data_version"]
        # value is nullable; provenance columns are NOT NULL
        notnull = {r[1]: r[3] for r in price_obs_info}
        assert notnull["value"] == 0
        for col in ("ticker", "trade_date", "field", "basis", "source", "data_version", "fetched_at", "adjustment_method"):
            assert notnull[col] == 1, col

        bench_info = conn.execute("PRAGMA table_info(benchmark_series)").fetchall()
        assert [r[1] for r in bench_info] == [
            "series_id", "trade_date", "value", "source", "data_version", "fetched_at", "quality_flags_json",
        ]
        bench_pk = [r[1] for r in sorted((r for r in bench_info if r[5] > 0), key=lambda r: r[5])]
        assert bench_pk == ["series_id", "trade_date", "source", "data_version"]

        # legacy daily_prices columns untouched (no raw_close/adj_close added)
        daily_prices_cols = [r[1] for r in conn.execute("PRAGMA table_info(daily_prices)").fetchall()]
        assert daily_prices_cols == [
            "ticker", "trade_date", "open", "high", "low", "close",
            "volume", "turnover_twd", "pe_ratio", "pb_ratio", "dividend_yield",
        ]
        daily_chips_cols = [r[1] for r in conn.execute("PRAGMA table_info(daily_chips)").fetchall()]
        assert daily_chips_cols == [
            "ticker", "trade_date", "foreign_net", "trust_net", "dealer_net",
            "margin_balance", "margin_change", "short_balance", "day_trade_ratio", "gov_bank_est_net",
        ]
    finally:
        conn.close()


def test_schema_check_constraints_reject_invalid_field_and_basis(tmp_path):
    db = tmp_path / "checks.sqlite"
    MarketRepository(db)
    conn = sqlite3.connect(db)
    try:
        base_sql = (
            "INSERT INTO price_observations (ticker, trade_date, field, basis, value, source, data_version, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base_sql, ("2330", "2025-01-02", "adj_close", "raw", 1.0, "s", "v1", FETCHED_AT))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base_sql, ("2330", "2025-01-02", "close", "split_adjusted", 1.0, "s", "v1", FETCHED_AT))
        # missing NOT NULL provenance is rejected by SQLite too
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base_sql, ("2330", "2025-01-02", "close", "raw", 1.0, None, "v1", FETCHED_AT))
        conn.execute(base_sql, ("2330", "2025-01-02", "close", "raw", None, "s", "v1", FETCHED_AT))
        conn.execute(base_sql, ("2330", "2025-01-02", "close", "adjusted", 1.0, "s", "v1", FETCHED_AT))
        conn.execute(base_sql, ("2330", "2025-01-02", "open", "raw", 1.0, "s", "v1", FETCHED_AT))
        conn.execute(base_sql, ("2330", "2025-01-02", "high", "raw", 1.0, "s", "v1", FETCHED_AT))
        conn.execute(base_sql, ("2330", "2025-01-02", "low", "raw", 1.0, "s", "v1", FETCHED_AT))
        conn.commit()
        # duplicate PK rejected (primary key, not silently appended)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(base_sql, ("2330", "2025-01-02", "close", "raw", 2.0, "s", "v1", FETCHED_AT))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AC-2: upsert / load semantics
# ---------------------------------------------------------------------------


def test_upsert_and_load_raw_adjusted_multi_source_multi_version(tmp_path):
    repo = MarketRepository(tmp_path / "obs.sqlite")
    rows = [
        _obs(ticker="2330", trade_date="2025-01-02", field="close", basis="raw", value=1000.0, source="TWSE_RAW", data_version="v1"),
        _obs(ticker="2330", trade_date="2025-01-03", field="close", basis="raw", value=1005.0, source="TWSE_RAW", data_version="v1"),
        _obs(
            ticker="2330", trade_date="2025-01-02", field="close", basis="adjusted", value=950.5,
            source="TWSE_ADJ", source_field="", data_version="v1", adjustment_method="twse_total_return_factor",
            available_at="2025-01-03T06:00:00+08:00",
        ),
        _obs(ticker="2330", trade_date="2025-01-02", field="close", basis="raw", value=1001.0, source="TPEx_RAW", data_version="v1"),
        _obs(ticker="2330", trade_date="2025-01-02", field="close", basis="raw", value=1002.0, source="TWSE_RAW", data_version="v2"),
        _obs(ticker="2317", trade_date="2025-01-02", field="open", basis="raw", value=200.0, source="TWSE_RAW", data_version="v1"),
    ]
    assert repo.upsert_price_observations(rows) == 6

    all_rows = repo.load_price_observations()
    assert len(all_rows) == 6
    assert "basis" in all_rows.columns
    assert set(all_rows["basis"]) == {"raw", "adjusted"}

    raw_only = repo.load_price_observations(basis="raw")
    assert len(raw_only) == 5
    assert set(raw_only["basis"]) == {"raw"}

    adjusted = repo.load_price_observations(basis="adjusted")
    assert len(adjusted) == 1
    row = adjusted.iloc[0]
    assert row["ticker"] == "2330"
    assert row["value"] == pytest.approx(950.5)
    assert row["adjustment_method"] == "twse_total_return_factor"
    assert row["available_at"] == "2025-01-03T06:00:00+08:00"

    by_source_version = repo.load_price_observations(
        ticker="2330", basis="raw", field="close", source="TWSE_RAW", data_version="v2"
    )
    assert len(by_source_version) == 1
    assert by_source_version.iloc[0]["value"] == pytest.approx(1002.0)

    in_range = repo.load_price_observations(ticker="2330", basis="raw", start_date="2025-01-03", end_date="2025-01-03")
    assert len(in_range) == 1
    assert in_range.iloc[0]["trade_date"] == "2025-01-03"

    tickers = repo.load_price_observations(ticker=["2317"])
    assert len(tickers) == 1
    assert tickers.iloc[0]["field"] == "open"


def test_upsert_conflict_updates_same_primary_key(tmp_path):
    repo = MarketRepository(tmp_path / "conflict.sqlite")
    repo.upsert_price_observations([_obs(value=1000.0)])
    n = repo.upsert_price_observations(
        [_obs(value=1010.0, fetched_at="2026-12-27T08:00:00+08:00", adjustment_method="recomputed")]
    )
    assert n == 1
    df = repo.load_price_observations(basis="raw")
    assert len(df) == 1
    assert df.iloc[0]["value"] == pytest.approx(1010.0)
    assert df.iloc[0]["adjustment_method"] == "recomputed"
    assert df.iloc[0]["fetched_at"] == "2026-12-27T08:00:00+08:00"


def test_null_value_stays_null_and_is_never_zero(tmp_path):
    repo = MarketRepository(tmp_path / "nulls.sqlite")
    flagged = {k: v for k, v in _obs(trade_date="2025-01-03", value=float("nan")).items() if k != "quality_flags_json"}
    flagged["quality_flags"] = ["missing_source_field"]
    repo.upsert_price_observations([_obs(value=None, quality_flags_json='["suspended"]'), flagged])
    df = repo.load_price_observations(basis="raw")
    assert len(df) == 2
    assert df["value"].isna().all()
    assert not (df["value"].dropna() == 0.0).any()
    assert set(df["quality_flags_json"]) == {'["suspended"]', '["missing_source_field"]'}

    conn = sqlite3.connect(repo.db_path)
    try:
        non_null = conn.execute("SELECT COUNT(*) FROM price_observations WHERE value IS NOT NULL").fetchone()[0]
    finally:
        conn.close()
    assert non_null == 0


def test_invalid_field_or_basis_rejected_before_any_write(tmp_path):
    repo = MarketRepository(tmp_path / "invalid.sqlite")
    bad_rows = [
        _obs(field="adj_close"),
        _obs(basis="split_adjusted"),
        _obs(basis="RAW"),
        _obs(field=None),
        _obs(basis=None),
        _obs(source=""),
        _obs(data_version="   "),
        _obs(fetched_at=None),
        _obs(ticker=""),
        _obs(trade_date=None),
        _obs(value="not-a-number"),
        _obs(quality_flags_json="not json"),
    ]
    for bad in bad_rows:
        with pytest.raises(ValueError):
            repo.upsert_price_observations([bad])
    assert repo.load_price_observations().empty

    # a bad row mixed with a good one: whole batch rejected (validated before write)
    with pytest.raises(ValueError):
        repo.upsert_price_observations([_obs(), _obs(basis="weird")])
    assert repo.load_price_observations().empty


def test_load_never_guesses_basis_and_never_falls_back_to_daily_prices(tmp_path):
    repo = MarketRepository(tmp_path / "no_fallback.sqlite")
    prices = pd.DataFrame(
        [
            {"ticker": "2330", "trade_date": "2025-01-02", "open": 990.0, "high": 1010.0, "low": 985.0,
             "close": 1000.0, "volume": 1.0, "turnover_twd": 2.0, "pe_ratio": 20.0, "pb_ratio": 5.0, "dividend_yield": 2.5},
        ]
    )
    repo.upsert_dataframe("daily_prices", prices, ["ticker", "trade_date"])

    # No observations yet: loading price_observations must NOT return daily_prices rows.
    empty = repo.load_price_observations()
    assert empty.empty
    assert "basis" in empty.columns
    assert list(empty.columns) == list(PRICE_OBSERVATION_COLUMNS)

    repo.upsert_price_observations([_obs(basis="raw", value=1000.0)])

    # basis=None returns all bases with the basis column intact (no guessing, no default basis)
    all_rows = repo.load_price_observations()
    assert len(all_rows) == 1
    assert all_rows["basis"].tolist() == ["raw"]
    assert all_rows["value"].tolist() == [pytest.approx(1000.0)]

    with pytest.raises(ValueError):
        repo.load_price_observations(basis="auto")
    with pytest.raises(ValueError):
        repo.load_price_observations(field="adj_close")


def test_upsert_price_observations_leaves_daily_prices_untouched(tmp_path):
    repo = MarketRepository(tmp_path / "untouched.sqlite")
    prices = pd.DataFrame(
        [
            {"ticker": "2330", "trade_date": "2025-01-02", "open": 990.0, "high": 1010.0, "low": 985.0,
             "close": 999.0, "volume": 10.0, "turnover_twd": 20.0, "pe_ratio": 20.0, "pb_ratio": 5.0, "dividend_yield": 2.5},
            {"ticker": "2330", "trade_date": "2025-01-03", "open": 991.0, "high": 1011.0, "low": 986.0,
             "close": 998.0, "volume": 11.0, "turnover_twd": 21.0, "pe_ratio": None, "pb_ratio": None, "dividend_yield": None},
        ]
    )
    repo.upsert_dataframe("daily_prices", prices, ["ticker", "trade_date"])
    before = repo.load_prices()

    repo.upsert_price_observations(
        [
            _obs(trade_date="2025-01-02", field="close", basis="raw", value=999.0),
            _obs(trade_date="2025-01-02", field="close", basis="adjusted", value=980.0, source="TWSE_ADJ"),
            _obs(trade_date="2025-01-03", field="close", basis="raw", value=None),
        ]
    )

    after = repo.load_prices()
    pd.testing.assert_frame_equal(before, after)
    assert len(after) == 2
    assert "basis" not in after.columns


def test_dataframe_input_and_defaults(tmp_path):
    repo = MarketRepository(tmp_path / "df.sqlite")
    df = pd.DataFrame(
        [
            {"ticker": "2330", "trade_date": "2025-01-02", "field": "close", "basis": "adjusted",
             "value": float("nan"), "source": "TWSE_ADJ", "data_version": "v1", "fetched_at": FETCHED_AT},
            {"ticker": "2330", "trade_date": "2025-01-03", "field": "close", "basis": "adjusted",
             "value": 960.0, "source": "TWSE_ADJ", "data_version": "v1", "fetched_at": FETCHED_AT},
        ]
    )
    assert repo.upsert_price_observations(df) == 2
    out = repo.load_price_observations(basis="adjusted").set_index("trade_date")
    assert pd.isna(out.loc["2025-01-02", "value"])
    assert out.loc["2025-01-03", "value"] == pytest.approx(960.0)
    # defaults applied for omitted optional columns
    assert set(out["source_field"]) == {""}
    assert set(out["adjustment_method"]) == {"unknown"}
    assert out["available_at"].isna().all()
    assert set(out["quality_flags_json"]) == {"[]"}

    assert repo.upsert_price_observations([]) == 0
    assert repo.upsert_price_observations(None) == 0
    assert repo.upsert_price_observations(pd.DataFrame()) == 0
