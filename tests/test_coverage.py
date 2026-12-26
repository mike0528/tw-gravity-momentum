"""Tests for the coverage inventory generator and ``twgm-coverage`` CLI (AC-4).

All databases are synthetic SQLite files under ``tmp_path``; no network.
"""

from __future__ import annotations

import csv
import io
import sqlite3

import pandas as pd
import pytest

from tw_gm.cli import run_coverage
from tw_gm.db.repository import MarketRepository
from tw_gm.validation.coverage import (
    COVERAGE_COLUMNS,
    collect_coverage,
    generate_coverage,
    summarize_coverage,
    write_coverage_csv,
)

FETCHED_AT = "2026-12-26T15:00:00+08:00"


# ---------------------------------------------------------------------------
# Synthetic DB
# ---------------------------------------------------------------------------


def _seed_db(tmp_path) -> MarketRepository:
    """Build a small synthetic DB covering OK / PARTIAL / EMPTY / MISSING cases."""
    repo = MarketRepository(tmp_path / "cov.sqlite")

    universe = pd.DataFrame(
        [
            {"ticker": "2330", "name": "台積電", "market": "TWSE", "sector_key": "semiconductor",
             "is_core_pool": 1, "is_watchlist": 0, "is_attention": 0, "updated_at": "2026-12-26T00:00:00"},
            {"ticker": "2454", "name": "聯發科", "market": "TWSE", "sector_key": "semiconductor",
             "is_core_pool": 1, "is_watchlist": 0, "is_attention": 0, "updated_at": "2026-12-26T00:00:00"},
            # present in universe but absent from every data table -> MISSING everywhere
            {"ticker": "9999", "name": "合成缺漏", "market": "TWSE", "sector_key": "other",
             "is_core_pool": 1, "is_watchlist": 0, "is_attention": 0, "updated_at": "2026-12-26T00:00:00"},
        ]
    )
    repo.upsert_dataframe("universe_stocks", universe, ["ticker"])

    prices = pd.DataFrame(
        [
            # 2330: full price/volume/turnover/dividend, pe only on the last day, pb never
            {"ticker": "2330", "trade_date": "2025-01-02", "open": 990.0, "high": 1010.0, "low": 985.0,
             "close": 1000.0, "volume": 100.0, "turnover_twd": 100000.0, "pe_ratio": None, "pb_ratio": None,
             "dividend_yield": 2.5},
            {"ticker": "2330", "trade_date": "2025-01-03", "open": 1000.0, "high": 1015.0, "low": 995.0,
             "close": 1005.0, "volume": 110.0, "turnover_twd": 110000.0, "pe_ratio": None, "pb_ratio": None,
             "dividend_yield": 2.5},
            {"ticker": "2330", "trade_date": "2025-01-06", "open": 1005.0, "high": 1020.0, "low": 1000.0,
             "close": 1010.0, "volume": 120.0, "turnover_twd": 120000.0, "pe_ratio": 21.0, "pb_ratio": None,
             "dividend_yield": 2.5},
            # 2454: fully populated
            {"ticker": "2454", "trade_date": "2025-01-02", "open": 1200.0, "high": 1220.0, "low": 1190.0,
             "close": 1210.0, "volume": 50.0, "turnover_twd": 60500.0, "pe_ratio": 15.0, "pb_ratio": 3.0,
             "dividend_yield": 4.0},
            {"ticker": "2454", "trade_date": "2025-01-03", "open": 1210.0, "high": 1230.0, "low": 1200.0,
             "close": 1225.0, "volume": 55.0, "turnover_twd": 67375.0, "pe_ratio": 15.5, "pb_ratio": 3.1,
             "dividend_yield": 4.0},
        ]
    )
    repo.upsert_dataframe("daily_prices", prices, ["ticker", "trade_date"])

    chips = pd.DataFrame(
        [
            # 2330: day_trade_ratio NULL and gov_bank_est_net = schema DEFAULT 0.0 -> both EMPTY
            {"ticker": "2330", "trade_date": "2025-01-02", "foreign_net": 100.0, "trust_net": 50.0,
             "dealer_net": -10.0, "margin_balance": 1000.0, "margin_change": 5.0, "short_balance": 20.0,
             "day_trade_ratio": None, "gov_bank_est_net": 0.0},
            {"ticker": "2330", "trade_date": "2025-01-03", "foreign_net": 120.0, "trust_net": 60.0,
             "dealer_net": -20.0, "margin_balance": 1010.0, "margin_change": 10.0, "short_balance": 25.0,
             "day_trade_ratio": None, "gov_bank_est_net": 0.0},
            # 2454: day_trade_ratio OK; gov_bank_est_net one real value + one default 0.0 -> PARTIAL
            {"ticker": "2454", "trade_date": "2025-01-02", "foreign_net": 10.0, "trust_net": 5.0,
             "dealer_net": 1.0, "margin_balance": 500.0, "margin_change": 2.0, "short_balance": 10.0,
             "day_trade_ratio": 28.0, "gov_bank_est_net": -1200.0},
            {"ticker": "2454", "trade_date": "2025-01-03", "foreign_net": 11.0, "trust_net": 6.0,
             "dealer_net": 2.0, "margin_balance": 510.0, "margin_change": 3.0, "short_balance": 11.0,
             "day_trade_ratio": 30.0, "gov_bank_est_net": 0.0},
        ]
    )
    repo.upsert_dataframe("daily_chips", chips, ["ticker", "trade_date"])

    revenues = pd.DataFrame(
        [
            {"ticker": "2330", "rev_month": "2025-01", "publish_date": "2025-02-10", "revenue": 1.0e9,
             "yoy_pct": 25.0, "mom_pct": None},
            {"ticker": "2330", "rev_month": "2025-02", "publish_date": "2025-03-10", "revenue": 1.1e9,
             "yoy_pct": None, "mom_pct": None},
            {"ticker": "2330", "rev_month": "2025-03", "publish_date": "2025-04-10", "revenue": 1.2e9,
             "yoy_pct": 26.0, "mom_pct": None},
        ]
    )
    repo.upsert_dataframe("monthly_revenues", revenues, ["ticker", "rev_month"])

    financials = pd.DataFrame(
        [
            {"ticker": "2330", "fiscal_quarter": "2024Q4", "publish_date": "2025-04-01", "eps": 8.0,
             "bvps": 60.0, "gross_margin": 0.45, "op_margin": 0.30, "net_margin": 0.25, "roe": None,
             "asset_turnover": 0.85, "equity_multiplier": 1.6, "fcf_per_share": 6.0, "debt_ratio": 0.35},
        ]
    )
    repo.upsert_dataframe("quarterly_financials", financials, ["ticker", "fiscal_quarter"])

    macro = pd.DataFrame(
        [
            {"series_id": "^TWII", "trade_date": "2025-01-02", "value": 23000.0},
            {"series_id": "^TWII", "trade_date": "2025-01-03", "value": 23050.0},
            {"series_id": "TW_M1B_YOY", "trade_date": "2025-01-02", "value": 5.2},
        ]
    )
    repo.upsert_dataframe("macro_series", macro, ["series_id", "trade_date"])

    repo.upsert_price_observations(
        [
            # raw close: one value + one NULL -> PARTIAL; raw open/high/low absent -> MISSING
            {"ticker": "2330", "trade_date": "2025-01-02", "field": "close", "basis": "raw", "value": 1000.0,
             "source": "TWSE_RAW", "data_version": "v1", "fetched_at": FETCHED_AT},
            {"ticker": "2330", "trade_date": "2025-01-03", "field": "close", "basis": "raw", "value": None,
             "source": "TWSE_RAW", "data_version": "v1", "fetched_at": FETCHED_AT,
             "quality_flags_json": '["suspended"]'},
            # adjusted close: complete -> OK
            {"ticker": "2330", "trade_date": "2025-01-02", "field": "close", "basis": "adjusted", "value": 980.0,
             "source": "TWSE_ADJ", "data_version": "v1", "fetched_at": FETCHED_AT},
            {"ticker": "2330", "trade_date": "2025-01-03", "field": "close", "basis": "adjusted", "value": 985.0,
             "source": "TWSE_ADJ", "data_version": "v1", "fetched_at": FETCHED_AT},
        ]
    )

    repo.upsert_benchmark_series(
        [
            {"series_id": "TAIEX_TOTAL_RETURN", "trade_date": "2025-01-02", "value": 18000.0,
             "source": "TWSE_OFFICIAL_CSV", "data_version": "2026-12-26", "fetched_at": FETCHED_AT},
            {"series_id": "TAIEX_TOTAL_RETURN", "trade_date": "2025-01-03", "value": None,
             "source": "TWSE_OFFICIAL_CSV", "data_version": "2026-12-26", "fetched_at": FETCHED_AT,
             "quality_flags_json": '["holiday_placeholder"]'},
        ]
    )
    return repo


def _coverage(repo: MarketRepository) -> list[dict]:
    conn = sqlite3.connect(repo.db_path)
    try:
        return generate_coverage(conn)
    finally:
        conn.close()


def _find(rows, table, ticker_or_series=None, field=None, note_contains=None) -> dict:
    matches = [
        r for r in rows
        if r["table_name"] == table
        and (ticker_or_series is None or r["ticker_or_series"] == ticker_or_series)
        and (field is None or r["field"] == field)
        and (note_contains is None or note_contains in r["note"])
    ]
    assert len(matches) == 1, f"expected exactly 1 row, got {matches}"
    return matches[0]


# ---------------------------------------------------------------------------
# AC-4: generate_coverage
# ---------------------------------------------------------------------------


def test_generate_coverage_fixed_columns_and_all_statuses(tmp_path):
    rows = _coverage(_seed_db(tmp_path))
    assert rows, "coverage rows must not be empty"
    for r in rows:
        assert list(r) == list(COVERAGE_COLUMNS)
        assert r["status"] in {"OK", "PARTIAL", "EMPTY", "MISSING"}
        assert isinstance(r["row_count"], int)
        assert isinstance(r["non_null_count"], int)
        if r["row_count"] == 0:
            assert r["coverage_pct"] == ""
            assert r["status"] == "MISSING"
            assert "row_count=0" in r["note"]
        else:
            expected_pct = round(r["non_null_count"] / r["row_count"] * 100.0, 2)
            assert r["coverage_pct"] == expected_pct
    assert {r["status"] for r in rows} == {"OK", "PARTIAL", "EMPTY", "MISSING"}

    tables = {r["table_name"] for r in rows}
    assert tables == {
        "daily_prices", "daily_chips", "monthly_revenues", "quarterly_financials",
        "price_observations", "benchmark_series", "macro_series",
    }


def test_daily_prices_coverage_counts_and_dates(tmp_path):
    rows = _coverage(_seed_db(tmp_path))

    close = _find(rows, "daily_prices", "2330", "close")
    assert (close["row_count"], close["non_null_count"]) == (3, 3)
    assert close["coverage_pct"] == 100.0
    assert close["status"] == "OK"
    assert close["first_date"] == "2025-01-02"
    assert close["last_date"] == "2025-01-06"
    assert "raw/adjusted" in close["note"]

    pe = _find(rows, "daily_prices", "2330", "pe_ratio")
    assert (pe["row_count"], pe["non_null_count"]) == (3, 1)
    assert pe["coverage_pct"] == 33.33
    assert pe["status"] == "PARTIAL"
    assert pe["first_date"] == "2025-01-06"
    assert pe["last_date"] == "2025-01-06"

    pb = _find(rows, "daily_prices", "2330", "pb_ratio")
    assert (pb["row_count"], pb["non_null_count"]) == (3, 0)
    assert pb["coverage_pct"] == 0.0
    assert pb["status"] == "EMPTY"
    assert pb["first_date"] == ""
    assert pb["last_date"] == ""

    div = _find(rows, "daily_prices", "2330", "dividend_yield")
    assert div["status"] == "OK"

    for field in ("open", "high", "low", "close", "volume", "turnover_twd", "pe_ratio", "pb_ratio", "dividend_yield"):
        assert _find(rows, "daily_prices", "2454", field)["status"] == "OK"

    # universe ticker with no rows at all -> MISSING for every field
    for field in ("open", "high", "low", "close", "volume", "turnover_twd", "pe_ratio", "pb_ratio", "dividend_yield"):
        missing = _find(rows, "daily_prices", "9999", field)
        assert missing["status"] == "MISSING"
        assert missing["row_count"] == 0
        assert missing["coverage_pct"] == ""


def test_daily_chips_default_zero_is_not_an_observation(tmp_path):
    rows = _coverage(_seed_db(tmp_path))

    # 2330: day_trade_ratio NULL, gov_bank_est_net schema DEFAULT 0.0 -> EMPTY (not OK)
    dtr = _find(rows, "daily_chips", "2330", "day_trade_ratio")
    assert dtr["status"] == "EMPTY"
    assert (dtr["row_count"], dtr["non_null_count"]) == (2, 0)
    assert dtr["coverage_pct"] == 0.0
    assert "DEFAULT 0" in dtr["note"]

    gov = _find(rows, "daily_chips", "2330", "gov_bank_est_net")
    assert gov["status"] == "EMPTY"
    assert (gov["row_count"], gov["non_null_count"]) == (2, 0)
    assert "DEFAULT 0" in gov["note"]

    assert _find(rows, "daily_chips", "2330", "foreign_net")["status"] == "OK"
    assert _find(rows, "daily_chips", "2330", "margin_balance")["status"] == "OK"

    # 2454: one real gov_bank value + one default 0.0 -> PARTIAL (1 of 2)
    gov_2454 = _find(rows, "daily_chips", "2454", "gov_bank_est_net")
    assert (gov_2454["row_count"], gov_2454["non_null_count"]) == (2, 1)
    assert gov_2454["coverage_pct"] == 50.0
    assert gov_2454["status"] == "PARTIAL"
    assert _find(rows, "daily_chips", "2454", "day_trade_ratio")["status"] == "OK"

    missing = _find(rows, "daily_chips", "9999", "gov_bank_est_net")
    assert missing["status"] == "MISSING"


def test_revenue_and_financials_coverage(tmp_path):
    rows = _coverage(_seed_db(tmp_path))

    revenue = _find(rows, "monthly_revenues", "2330", "revenue")
    assert revenue["status"] == "OK"
    assert (revenue["row_count"], revenue["non_null_count"]) == (3, 3)
    assert revenue["first_date"] == "2025-01"
    assert revenue["last_date"] == "2025-03"

    yoy = _find(rows, "monthly_revenues", "2330", "yoy_pct")
    assert (yoy["row_count"], yoy["non_null_count"]) == (3, 2)
    assert yoy["coverage_pct"] == 66.67
    assert yoy["status"] == "PARTIAL"

    mom = _find(rows, "monthly_revenues", "2330", "mom_pct")
    assert mom["status"] == "EMPTY"
    assert _find(rows, "monthly_revenues", "9999", "revenue")["status"] == "MISSING"

    eps = _find(rows, "quarterly_financials", "2330", "eps")
    assert eps["status"] == "OK"
    assert eps["first_date"] == "2024Q4"
    assert eps["last_date"] == "2024Q4"
    assert _find(rows, "quarterly_financials", "2330", "roe")["status"] == "EMPTY"
    for field in (
        "eps", "bvps", "gross_margin", "op_margin", "net_margin", "roe",
        "asset_turnover", "equity_multiplier", "fcf_per_share", "debt_ratio",
    ):
        assert _find(rows, "quarterly_financials", "9999", field)["status"] == "MISSING"


def test_price_observations_and_benchmark_series_coverage(tmp_path):
    rows = _coverage(_seed_db(tmp_path))

    raw_close = _find(rows, "price_observations", "2330", "close", note_contains="basis=raw; source=TWSE_RAW; data_version=v1")
    assert (raw_close["row_count"], raw_close["non_null_count"]) == (2, 1)
    assert raw_close["coverage_pct"] == 50.0
    assert raw_close["status"] == "PARTIAL"
    assert raw_close["first_date"] == "2025-01-02"
    assert raw_close["last_date"] == "2025-01-02"

    # open/high/low have no rows for the raw group -> MISSING rows for that group
    for field in ("open", "high", "low"):
        missing = _find(rows, "price_observations", "2330", field, note_contains="basis=raw; source=TWSE_RAW; data_version=v1")
        assert missing["status"] == "MISSING"
        assert missing["row_count"] == 0
        assert missing["coverage_pct"] == ""
        assert "row_count=0" in missing["note"]

    adj_close = _find(rows, "price_observations", "2330", "close", note_contains="basis=adjusted; source=TWSE_ADJ; data_version=v1")
    assert (adj_close["row_count"], adj_close["non_null_count"]) == (2, 2)
    assert adj_close["coverage_pct"] == 100.0
    assert adj_close["status"] == "OK"

    bench = _find(rows, "benchmark_series", "TAIEX_TOTAL_RETURN", "value")
    assert (bench["row_count"], bench["non_null_count"]) == (2, 1)
    assert bench["coverage_pct"] == 50.0
    assert bench["status"] == "PARTIAL"
    assert "source=TWSE_OFFICIAL_CSV" in bench["note"]
    assert "data_version=2026-12-26" in bench["note"]
    assert bench["first_date"] == "2025-01-02"

    twii = _find(rows, "macro_series", "^TWII", "value")
    assert twii["status"] == "OK"
    assert (twii["row_count"], twii["non_null_count"]) == (2, 2)
    assert "含息" in twii["note"]
    m1b = _find(rows, "macro_series", "TW_M1B_YOY", "value")
    assert m1b["status"] == "OK"


def test_empty_db_reports_missing_for_every_table(tmp_path):
    repo = MarketRepository(tmp_path / "empty.sqlite")
    rows = _coverage(repo)

    assert {r["status"] for r in rows} == {"MISSING"}
    assert {r["table_name"] for r in rows} == {
        "daily_prices", "daily_chips", "monthly_revenues", "quarterly_financials",
        "price_observations", "benchmark_series", "macro_series",
    }
    for r in rows:
        assert r["row_count"] == 0
        assert r["coverage_pct"] == ""

    # expected total-return benchmark is flagged MISSING when absent
    bench = _find(rows, "benchmark_series", "TAIEX_TOTAL_RETURN", "value")
    assert bench["status"] == "MISSING"
    assert "不得以 ^TWII" in bench["note"]


def test_universe_tickers_without_rows_are_missing(tmp_path):
    repo = MarketRepository(tmp_path / "universe_only.sqlite")
    repo.upsert_dataframe(
        "universe_stocks",
        pd.DataFrame(
            [{"ticker": "2330", "name": "台積電", "market": "TWSE", "sector_key": "semiconductor",
              "is_core_pool": 1, "is_watchlist": 0, "is_attention": 0, "updated_at": "2026-12-26T00:00:00"}]
        ),
        ["ticker"],
    )
    rows = _coverage(repo)
    for field in ("open", "high", "low", "close", "volume", "turnover_twd", "pe_ratio", "pb_ratio", "dividend_yield"):
        r = _find(rows, "daily_prices", "2330", field)
        assert r["status"] == "MISSING"
        assert r["row_count"] == 0
        assert "row_count=0" in r["note"]
    for field in ("foreign_net", "trust_net", "dealer_net", "margin_balance", "margin_change",
                  "short_balance", "day_trade_ratio", "gov_bank_est_net"):
        assert _find(rows, "daily_chips", "2330", field)["status"] == "MISSING"


def test_legacy_db_without_new_tables_is_reported_missing_not_crash(tmp_path):
    db = tmp_path / "legacy.sqlite"
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "CREATE TABLE daily_prices (ticker TEXT NOT NULL, trade_date TEXT NOT NULL, open REAL, high REAL, "
            "low REAL, close REAL NOT NULL, volume REAL, turnover_twd REAL, pe_ratio REAL, pb_ratio REAL, "
            "dividend_yield REAL, PRIMARY KEY (ticker, trade_date))"
        )
        conn.execute(
            "INSERT INTO daily_prices (ticker, trade_date, open, high, low, close, volume, turnover_twd, "
            "pe_ratio, pb_ratio, dividend_yield) VALUES ('2330', '2025-01-02', 990, 1010, 985, 1000, 100, 100000, NULL, NULL, NULL)"
        )
        conn.commit()
        rows = generate_coverage(conn)
    finally:
        conn.close()

    price_obs = _find(rows, "price_observations")
    assert price_obs["status"] == "MISSING"
    assert "table not found" in price_obs["note"]
    bench = _find(rows, "benchmark_series")
    assert bench["status"] == "MISSING"
    assert "table not found" in bench["note"]
    assert _find(rows, "macro_series")["status"] == "MISSING"
    assert _find(rows, "daily_prices", "2330", "close")["status"] == "OK"
    assert _find(rows, "daily_prices", "2330", "pe_ratio")["status"] == "EMPTY"


def test_summarize_coverage_counts_statuses_per_table(tmp_path):
    rows = _coverage(_seed_db(tmp_path))
    summary = summarize_coverage(rows)
    assert set(summary) == {
        "daily_prices", "daily_chips", "monthly_revenues", "quarterly_financials",
        "price_observations", "benchmark_series", "macro_series",
    }
    assert summary["daily_prices"]["MISSING"] == 9  # ticker 9999 x 9 fields
    assert summary["daily_prices"]["OK"] > 0
    assert summary["daily_chips"]["EMPTY"] == 2  # 2330 day_trade_ratio + gov_bank_est_net
    assert sum(summary["benchmark_series"].values()) == 1


# ---------------------------------------------------------------------------
# CSV + CLI
# ---------------------------------------------------------------------------


def test_write_coverage_csv_fixed_header_and_lf(tmp_path):
    rows = _coverage(_seed_db(tmp_path))
    out = write_coverage_csv(rows, tmp_path / "nested" / "coverage.csv")
    raw = out.read_text(encoding="utf-8")
    assert "\r" not in raw
    reader = csv.DictReader(io.StringIO(raw))
    assert reader.fieldnames == list(COVERAGE_COLUMNS)
    parsed = list(reader)
    assert len(parsed) == len(rows)
    first = parsed[0]
    assert first["table_name"] == "daily_prices"
    assert first["status"] in {"OK", "PARTIAL", "EMPTY", "MISSING"}


def test_cli_run_coverage_writes_csv(tmp_path):
    repo = _seed_db(tmp_path)
    out = tmp_path / "cli_out" / "coverage.csv"
    rc = run_coverage(["--db", str(repo.db_path), "--out", str(out)])
    assert rc == 0
    assert out.is_file()

    reader = csv.DictReader(io.StringIO(out.read_text(encoding="utf-8")))
    assert reader.fieldnames == list(COVERAGE_COLUMNS)
    parsed = list(reader)
    statuses = {r["status"] for r in parsed}
    assert statuses == {"OK", "PARTIAL", "EMPTY", "MISSING"}

    gov = [r for r in parsed if r["table_name"] == "daily_chips" and r["ticker_or_series"] == "2330"
           and r["field"] == "gov_bank_est_net"]
    assert len(gov) == 1
    assert gov[0]["status"] == "EMPTY"
    assert gov[0]["non_null_count"] == "0"

    bench = [r for r in parsed if r["table_name"] == "benchmark_series"]
    assert len(bench) == 1
    assert bench[0]["ticker_or_series"] == "TAIEX_TOTAL_RETURN"
    assert bench[0]["status"] == "PARTIAL"


def test_cli_default_out_is_reports_coverage_csv(tmp_path, monkeypatch):
    repo = _seed_db(tmp_path)
    monkeypatch.chdir(tmp_path)
    rc = run_coverage(["--db", str(repo.db_path)])
    assert rc == 0
    default_out = tmp_path / "reports" / "coverage.csv"
    assert default_out.is_file()
    assert default_out.read_text(encoding="utf-8").splitlines()[0] == ",".join(COVERAGE_COLUMNS)


def test_cli_missing_db_returns_error_and_writes_nothing(tmp_path):
    out = tmp_path / "should_not_exist.csv"
    rc = run_coverage(["--db", str(tmp_path / "nope.sqlite"), "--out", str(out)])
    assert rc == 2
    assert not out.exists()
    assert not (tmp_path / "nope.sqlite").exists()  # CLI must not create a DB


def test_collect_coverage_missing_db_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        collect_coverage(tmp_path / "missing.sqlite")


def test_collect_coverage_reads_without_writing(tmp_path):
    repo = _seed_db(tmp_path)
    before = repo.db_path.read_bytes()
    rows = collect_coverage(repo.db_path)
    after = repo.db_path.read_bytes()
    assert rows
    assert before == after
