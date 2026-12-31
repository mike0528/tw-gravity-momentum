"""Tests for the read-only price comparison module and CLI (TASK-20261230-001, SPEC §3.1).

All tests are offline: every database is a synthetic SQLite file under pytest
``tmp_path`` built from the real ``src/tw_gm/db/schema.sql``. Tests never read
the canonical ``data/`` directory, ``.env`` or the network.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tw_gm.db.repository import (
    PRICE_OBSERVATION_FIELDS,
    TAIEX_TOTAL_RETURN_SERIES_ID,
)
from tw_gm.validation.price_comparison import (
    ANOMALY_DATE,
    CSV_CALENDAR_DIFF,
    CSV_MISMATCH_ADJUSTED,
    CSV_MISMATCH_RAW,
    CSV_NULL_RAW,
    DEFAULT_DATA_VERSION,
    MISSING_DATE,
    REPORT_FILE,
    SUMMARY_FILE,
    build_comparison,
    connect_readonly,
    render_report,
    run_comparison,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "src" / "tw_gm" / "db" / "schema.sql"
SCRIPT = REPO_ROOT / "scripts" / "compare_price_sources.py"
FETCHED_AT = "2026-12-26T15:00:00+08:00"
DV = DEFAULT_DATA_VERSION  # "backfill-20261227"
BENCHMARK_DV = "twse_mfi94u-20261227"
NON_OFFICIAL = "2026-10-23"

OFFICIAL = [
    "2025-07-31",
    "2025-08-01",  # official trading day missing from daily_prices (and adjusted)
    "2025-08-04",
    "2025-08-05",
    "2025-08-06",
    "2025-12-30",
    "2025-12-31",
    "2026-10-22",
    "2026-10-27",
    "2026-12-01",
    "2026-12-02",
    "2026-12-09",
    "2026-12-10",
    "2026-12-11",
    "2026-12-24",
]
DAILY_OFFICIAL = [d for d in OFFICIAL if d != MISSING_DATE]

DAILY_CLOSE: dict[str, dict[str, float]] = {
    "2330": {
        "2025-07-31": 100.0,
        "2025-08-04": 102.0,
        "2025-08-05": 103.0,
        "2025-08-06": 104.0,
        "2025-12-30": 110.0,
        "2025-12-31": 111.0,
        "2026-10-22": 120.0,
        "2026-10-27": 121.0,
        "2026-12-01": 95.0,
        "2026-12-02": 96.0,
        "2026-12-09": 90.0,
        "2026-12-10": 92.0,
        "2026-12-11": 93.0,
        "2026-12-24": 94.0,
        "2026-10-23": 120.0,  # flat row equal to 2026-10-22 close
        "2026-12-28": 95.0,
        "2026-12-29": 96.0,
    },
    "2454": {
        "2025-07-31": 50.0,
        "2025-08-04": 51.0,
        "2025-08-05": 52.0,
        "2025-08-06": 53.0,
        "2025-12-30": 54.0,
        "2025-12-31": 55.0,
        "2026-10-22": 56.0,
        "2026-10-27": 57.0,
        "2026-12-01": 200.0,
        "2026-12-02": 201.0,
        "2026-12-09": 202.0,
        "2026-12-10": 203.0,
        "2026-12-11": 204.0,
        "2026-12-24": 205.0,
        "2026-10-23": 56.0,  # flat row equal to 2026-10-22 close
    },
    "8888": {"2026-12-01": 10.0},  # daily_prices-only ticker
}


def _new_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


def _insert_obs(conn: sqlite3.Connection, rows: list[tuple]) -> None:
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


def _raw_close(ticker: str, date: str):
    if ticker == "2330":
        if date == "2025-12-30":
            return None  # NULL close -> counted as NULL, never 0
        if date == "2025-08-06":
            return 104.000000002  # abs(diff) = 2e-9 > 1e-9 -> different
        if date == "2026-12-01":
            return 100.0  # ex-dividend: raw differs from daily/adjusted (95.0)
        if date == "2026-12-02":
            return 101.0
        if date == "2026-12-09":
            return 95.0
        if date == "2025-08-01":
            return 101.0  # no daily_prices row on 2025-08-01
        return DAILY_CLOSE["2330"][date]
    if date == "2025-08-01":
        return 50.5
    if date == "2025-08-04":
        return DAILY_CLOSE["2454"][date] + 5e-10  # abs(diff) <= 1e-9 -> equal
    return DAILY_CLOSE["2454"][date]


def _raw_ohlc(ticker: str, date: str) -> dict[str, float | None]:
    if date == "2025-08-01":
        base = 101.0 if ticker == "2330" else 50.5
        return {"open": base - 1.0, "high": base + 1.0, "low": base - 2.0}
    close = DAILY_CLOSE[ticker][date]
    values: dict[str, float | None] = {
        "open": close - 1.0,
        "high": close + 1.0,
        "low": close - 2.0,
    }
    if ticker == "2330" and date == "2025-07-31":
        values["open"] = 98.5
    if ticker == "2330" and date == "2025-08-05":
        values["high"] = 104.5
    if ticker == "2330" and date == "2025-08-06":
        values["low"] = 101.5
    if ticker == "2330" and date == "2025-12-30":
        values["open"] = None
    if ticker == "2454" and date == "2025-12-31":
        values["high"] = None
    return values


def _adjusted_values(ticker: str, date: str) -> dict[str, float]:
    if date == NON_OFFICIAL:
        return {field: 999.0 for field in PRICE_OBSERVATION_FIELDS}
    close = DAILY_CLOSE[ticker][date]
    values = {
        "open": close - 1.0,
        "high": close + 1.0,
        "low": close - 2.0,
        "close": close,
    }
    if ticker == "2330" and date == "2025-07-31":
        values["close"] = 100.5
    if ticker == "2454" and date == "2026-12-01":
        values["close"] = 198.0
    if ticker == "2454" and date == "2026-12-02":
        values["close"] = 199.0
    if ticker == "2454" and date == "2026-12-09":
        values["close"] = 200.0
    return values


def _seed(tmp_path: Path, name: str = "tw_gm.sqlite") -> Path:
    db_dir = tmp_path / "data"
    db_dir.mkdir(parents=True, exist_ok=True)
    path = db_dir / name
    _new_db(path)
    conn = sqlite3.connect(path)
    try:
        conn.executemany(
            "INSERT INTO benchmark_series (series_id, trade_date, value, source, data_version, "
            "fetched_at, quality_flags_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (TAIEX_TOTAL_RETURN_SERIES_ID, d, 1000.0 + i, "twse_taiex_total_return", BENCHMARK_DV, FETCHED_AT, "[]")
                for i, d in enumerate(OFFICIAL)
            ],
        )

        daily_rows = []
        for ticker, closes in DAILY_CLOSE.items():
            for date, close in closes.items():
                if date == NON_OFFICIAL:
                    daily_rows.append((ticker, date, close, close, close, close, 0.0, None))
                else:
                    daily_rows.append(
                        (ticker, date, close - 1.0, close + 1.0, close - 2.0, close, 100.0, None)
                    )
        conn.executemany(
            "INSERT INTO daily_prices (ticker, trade_date, open, high, low, close, volume, pe_ratio) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            daily_rows,
        )

        obs_rows: list[tuple] = []
        # raw: both tickers on every official date (including 2025-08-01).
        for ticker, source in (("2330", "twse"), ("2454", "tpex")):
            for date in OFFICIAL:
                ohlc = _raw_ohlc(ticker, date)
                for field in PRICE_OBSERVATION_FIELDS:
                    value = _raw_close(ticker, date) if field == "close" else ohlc[field]
                    obs_rows.append((ticker, date, field, "raw", value, source, DV))
        # adjusted: official dates except 2025-08-01, plus the non-official 2026-10-23 flat date.
        for ticker in ("2330", "2454"):
            for date in [*DAILY_OFFICIAL, NON_OFFICIAL]:
                values = _adjusted_values(ticker, date)
                for field in PRICE_OBSERVATION_FIELDS:
                    obs_rows.append((ticker, date, field, "adjusted", values[field], "yahoo", DV))
        # Another data_version must not leak into DV comparisons.
        obs_rows.append(("2330", "2026-12-01", "close", "raw", 12345.0, "twse", "other-version"))
        _insert_obs(conn, obs_rows)
        conn.commit()
    finally:
        conn.close()
    return path


def _build(tmp_path: Path, sample_limit: int = 20, name: str = "tw_gm.sqlite") -> dict:
    db = _seed(tmp_path, name)
    conn = connect_readonly(db)
    try:
        return build_comparison(
            conn,
            db_path=db,
            data_version=DV,
            series_id=TAIEX_TOTAL_RETURN_SERIES_ID,
            sample_limit=sample_limit,
        )
    finally:
        conn.close()


def _by_key(rows: list[dict], **key) -> dict:
    for row in rows:
        if all(row.get(k) == v for k, v in key.items()):
            return row
    raise AssertionError(f"no row matching {key} in {rows}")


# ---------------------------------------------------------------------------
# Section 1 / ticker sets
# ---------------------------------------------------------------------------


def test_overview_counts(tmp_path):
    summary = _build(tmp_path)
    ov = summary["overview"]

    assert ov["daily_prices"] == {
        "row_count": 33,
        "ticker_count": 3,
        "first_date": "2025-07-31",
        "last_date": "2026-12-29",
    }

    groups = ov["price_observations"]
    assert len(groups) == 4
    raw_twse = _by_key(groups, basis="raw", source="twse", data_version=DV)
    assert raw_twse["row_count"] == 60
    assert raw_twse["ticker_count"] == 1
    assert raw_twse["null_value_count"] == 2
    assert raw_twse["available_at_non_null_count"] == 0
    assert raw_twse["first_date"] == "2025-07-31"
    assert raw_twse["last_date"] == "2026-12-24"

    raw_tpex = _by_key(groups, basis="raw", source="tpex", data_version=DV)
    assert raw_tpex["row_count"] == 60
    assert raw_tpex["null_value_count"] == 1

    adj = _by_key(groups, basis="adjusted", source="yahoo", data_version=DV)
    assert adj["row_count"] == 120
    assert adj["ticker_count"] == 2
    assert adj["null_value_count"] == 0
    assert adj["adjustment_method"] == "yahoo_adj_close_ratio"

    other = _by_key(groups, basis="raw", source="twse", data_version="other-version")
    assert other["row_count"] == 1

    assert ov["price_observations_available_at_non_null_total"] == 0
    selected = ov["price_observations_selected_version"]
    assert selected["row_count"] == 240
    assert selected["ticker_count"] == 2
    assert selected["null_value_count"] == 3
    assert selected["available_at_non_null_count"] == 0
    assert selected["first_date"] == "2025-07-31"
    assert selected["last_date"] == "2026-12-24"

    assert len(ov["benchmark_series"]) == 1
    bench = ov["benchmark_series"][0]
    assert bench["series_id"] == TAIEX_TOTAL_RETURN_SERIES_ID
    assert bench["row_count"] == len(OFFICIAL)
    assert bench["first_date"] == "2025-07-31"
    assert bench["last_date"] == "2026-12-24"
    assert bench["null_value_count"] == 0
    assert ov["benchmark_selected_series"]["date_count"] == len(OFFICIAL)


def test_ticker_sets(tmp_path):
    ts = _build(tmp_path)["ticker_sets"]
    assert ts["daily_prices_count"] == 3
    assert ts["raw_count"] == 2
    assert ts["adjusted_count"] == 2
    assert ts["daily_only_vs_raw"] == ["8888"]
    assert ts["raw_only_vs_daily"] == []
    assert ts["daily_only_vs_adjusted"] == ["8888"]
    assert ts["adjusted_only_vs_daily"] == []
    assert ts["raw_only_vs_adjusted"] == []
    assert ts["adjusted_only_vs_raw"] == []
    assert ts["daily_raw_common_count"] == 2


# ---------------------------------------------------------------------------
# Section 2: calendar
# ---------------------------------------------------------------------------


def test_calendar_differences(tmp_path):
    cal = _build(tmp_path)["calendar"]
    assert cal["daily_prices"]["first_date"] == "2025-07-31"
    assert cal["daily_prices"]["last_date"] == "2026-12-29"
    assert cal["official"]["first_date"] == "2025-07-31"
    assert cal["official"]["last_date"] == "2026-12-24"
    assert cal["official"]["date_count"] == len(OFFICIAL)
    assert cal["overlap"] == {"start_date": "2025-07-31", "end_date": "2026-12-24"}

    assert cal["daily_only_dates_in_overlap"] == [{"trade_date": ANOMALY_DATE, "daily_rows": 2}]
    assert cal["official_dates_missing_in_daily"] == [MISSING_DATE]
    assert cal["daily_dates_after_official_max"] == [
        {"trade_date": "2026-12-28", "daily_rows": 1},
        {"trade_date": "2026-12-29", "daily_rows": 1},
    ]
    assert cal["daily_dates_before_official_min"] == []
    assert cal["raw_non_official_dates"] == []
    assert cal["adjusted_non_official_dates"] == [{"trade_date": NON_OFFICIAL, "row_count": 8}]
    assert cal["raw_date_count"] == len(OFFICIAL)
    assert cal["adjusted_date_count"] == len(OFFICIAL)


# ---------------------------------------------------------------------------
# Section 3 / 4: anomaly dates
# ---------------------------------------------------------------------------


def test_anomaly_2026_10_23(tmp_path):
    anomaly = _build(tmp_path)["anomaly_2026_10_23"]
    assert anomaly["date"] == ANOMALY_DATE
    assert anomaly["is_official_trading_day"] is False
    dp = anomaly["daily_prices"]
    assert dp["row_count"] == 2
    assert dp["ticker_count"] == 2
    assert dp["volume_zero_rows"] == 2
    assert dp["volume_null_rows"] == 0
    assert dp["turnover_zero_rows"] == 0
    assert dp["ohlc_all_equal_rows"] == 2
    assert dp["close_equals_prev_day_close_rows"] == 2
    assert dp["prev_day_close_compared_rows"] == 2
    assert dp["pe_ratio_non_null_rows"] == 0
    assert dp["pe_ratio_null_rows"] == 2

    by_basis = {r["basis"]: r for r in anomaly["price_observations_by_basis"]}
    assert by_basis["raw"]["row_count"] == 0
    assert by_basis["adjusted"]["row_count"] == 8
    assert by_basis["adjusted"]["ticker_count"] == 2
    assert anomaly["price_observations_flat"]["raw"]["tickers_with_all_four_fields"] == 0
    adj_flat = anomaly["price_observations_flat"]["adjusted"]
    assert adj_flat["tickers_with_all_four_fields"] == 2
    assert adj_flat["tickers_ohlc_all_equal"] == 2
    assert adj_flat["distinct_close_values"] == 1
    assert anomaly["benchmark_series_rows"] == 0
    assert "非交易日" in anomaly["conclusion"]
    assert "raw 正確無列" in anomaly["conclusion"]
    assert "adjusted 有平坦列" in anomaly["conclusion"]


def test_missing_2025_08_01(tmp_path):
    missing = _build(tmp_path)["missing_2025_08_01"]
    assert missing["date"] == MISSING_DATE
    assert missing["is_official_trading_day"] is True
    assert missing["daily_prices"]["row_count"] == 0
    by_basis = {r["basis"]: r for r in missing["price_observations_by_basis"]}
    assert by_basis["raw"]["row_count"] == 8
    assert by_basis["raw"]["ticker_count"] == 2
    assert by_basis["adjusted"]["row_count"] == 0
    assert missing["benchmark_series_rows"] == 1
    assert "daily_prices 0 列" in missing["conclusion"]
    assert "有部分列" in missing["conclusion"]


# ---------------------------------------------------------------------------
# Section 5: comparison
# ---------------------------------------------------------------------------


def test_comparison_raw_counts_and_tolerance(tmp_path):
    raw = _build(tmp_path)["comparison"]["raw"]
    close = raw["fields"]["close"]
    assert close == {"common": 28, "equal": 23, "diff": 4, "null": 1, "conflict": 0}
    assert close["equal"] + close["diff"] + close["null"] == close["common"]
    assert raw["close_diff_count"] == 4

    # 5e-10 <= 1e-9 -> equal; 2e-9 > 1e-9 -> different.
    assert raw["fields"]["open"] == {"common": 28, "equal": 26, "diff": 1, "null": 1, "conflict": 0}
    assert raw["fields"]["high"] == {"common": 28, "equal": 26, "diff": 1, "null": 1, "conflict": 0}
    assert raw["fields"]["low"] == {"common": 28, "equal": 27, "diff": 1, "null": 0, "conflict": 0}


def test_comparison_adjusted_counts(tmp_path):
    adjusted = _build(tmp_path)["comparison"]["adjusted"]
    assert adjusted["fields"]["close"] == {"common": 30, "equal": 24, "diff": 6, "null": 0, "conflict": 0}
    assert adjusted["fields"]["open"] == {"common": 30, "equal": 28, "diff": 2, "null": 0, "conflict": 0}
    assert adjusted["fields"]["high"] == {"common": 30, "equal": 28, "diff": 2, "null": 0, "conflict": 0}
    assert adjusted["fields"]["low"] == {"common": 30, "equal": 28, "diff": 2, "null": 0, "conflict": 0}


def test_comparison_close_by_year(tmp_path):
    comp = _build(tmp_path)["comparison"]
    raw_years = {r["year"]: r for r in comp["raw"]["close_by_year"]}
    assert raw_years["2025"] == {
        "year": "2025",
        "common": 12,
        "equal": 10,
        "diff": 1,
        "null": 1,
        "conflict": 0,
    }
    assert raw_years["2026"] == {
        "year": "2026",
        "common": 16,
        "equal": 13,
        "diff": 3,
        "null": 0,
        "conflict": 0,
    }
    adj_years = {r["year"]: r for r in comp["adjusted"]["close_by_year"]}
    assert adj_years["2025"]["common"] == 12
    assert adj_years["2025"]["diff"] == 1
    assert adj_years["2026"]["common"] == 18
    assert adj_years["2026"]["diff"] == 5


def test_comparison_samples(tmp_path):
    comp = _build(tmp_path)["comparison"]
    raw_samples = comp["raw"]["close_samples"]
    assert [(s["ticker"], s["trade_date"]) for s in raw_samples] == [
        ("2330", "2025-08-06"),
        ("2330", "2026-12-01"),
        ("2330", "2026-12-02"),
        ("2330", "2026-12-09"),
    ]
    assert raw_samples[0]["daily_close"] == 104.0
    assert raw_samples[0]["observation_close"] == 104.000000002
    assert raw_samples[0]["abs_diff"] == pytest.approx(2e-9, rel=1e-4)
    assert raw_samples[1]["daily_close"] == 95.0
    assert raw_samples[1]["observation_close"] == 100.0
    assert raw_samples[1]["abs_diff"] == 5.0

    adj_samples = comp["adjusted"]["close_samples"]
    assert [(s["ticker"], s["trade_date"]) for s in adj_samples] == [
        ("2330", "2025-07-31"),
        ("2330", "2026-10-23"),
        ("2454", "2026-10-23"),
        ("2454", "2026-12-01"),
        ("2454", "2026-12-02"),
        ("2454", "2026-12-09"),
    ]
    # sample_limit truncates the sample list but not the diff count.
    limited = _build(tmp_path / "limited", sample_limit=2, name="limited.sqlite")["comparison"]
    assert len(limited["adjusted"]["close_samples"]) == 2
    assert limited["adjusted"]["close_diff_count"] == 6
    assert len(limited["raw"]["close_samples"]) == 2
    assert limited["raw"]["close_diff_count"] == 4


# ---------------------------------------------------------------------------
# Section 6 / 7: ex-dividend samples and raw NULL summary
# ---------------------------------------------------------------------------


def test_ex_dividend_samples(tmp_path):
    ex = _build(tmp_path)["ex_dividend_samples"]
    assert ex["ticker"] == "2330"
    assert ex["dates"] == ["2026-12-01", "2026-12-09"]
    daily = {r["trade_date"]: r for r in ex["daily_prices"]}
    assert daily["2026-12-01"]["close"] == 95.0
    assert daily["2026-12-09"]["close"] == 90.0
    close_obs = {
        (r["trade_date"], r["basis"]): r["value"]
        for r in ex["price_observations"]
        if r["field"] == "close"
    }
    assert close_obs[("2026-12-01", "raw")] == 100.0
    assert close_obs[("2026-12-01", "adjusted")] == 95.0
    assert close_obs[("2026-12-09", "raw")] == 95.0
    assert close_obs[("2026-12-09", "adjusted")] == 90.0
    assert len(ex["price_observations"]) == 16  # 2 dates x 2 bases x 4 fields

    rc = ex["recombine"]
    assert rc["from_date"] == "2026-12-10"
    assert rc["compared_dates"] == 3  # 12-10, 12-11, 12-24
    assert rc["equal_dates"] == 3
    assert rc["diff_dates"] == 0
    assert rc["all_equal"] is True
    assert rc["last_diff_date"] == "2026-12-09"
    assert "無法由數值區分" in ex["note"]


def test_null_raw_summary(tmp_path):
    null_raw = _build(tmp_path)["null_raw"]
    assert null_raw["total"] == 3
    assert null_raw["by_source"] == [
        {
            "source": "twse",
            "null_rows": 2,
            "ticker_count": 1,
            "date_count": 1,
            "first_date": "2025-12-30",
            "last_date": "2025-12-30",
        },
        {
            "source": "tpex",
            "null_rows": 1,
            "ticker_count": 1,
            "date_count": 1,
            "first_date": "2025-12-31",
            "last_date": "2025-12-31",
        },
    ]
    assert len(null_raw["top_tickers"]) == 2
    assert null_raw["top_tickers"][0]["ticker"] == "2330"
    assert null_raw["top_tickers"][0]["null_rows"] == 2


# ---------------------------------------------------------------------------
# Section 8 / 9: coverage and limitations
# ---------------------------------------------------------------------------


def test_coverage_summary(tmp_path):
    cov = _build(tmp_path)["coverage"]
    assert cov["official_calendar_days"] == len(OFFICIAL)
    raw = cov["raw"]
    assert raw["ticker_count"] == 2
    assert raw["classification"] == {
        "complete": 2,
        "pre_listing_only": 0,
        "in_range_gaps": 0,
        "no_official_dates": 0,
    }
    assert raw["observed_ticker_days"] == 30
    assert raw["expected_ticker_days"] == 30
    assert raw["missing_ticker_days"] == 0
    assert raw["in_range_gap_ticker_days"] == 0
    assert raw["gap_tickers"] == []

    adjusted = cov["adjusted"]
    assert adjusted["ticker_count"] == 2
    assert adjusted["classification"] == {
        "complete": 0,
        "pre_listing_only": 0,
        "in_range_gaps": 2,
        "no_official_dates": 0,
    }
    assert adjusted["observed_ticker_days"] == 28
    assert adjusted["expected_ticker_days"] == 30
    assert adjusted["missing_ticker_days"] == 2
    assert adjusted["pre_listing_missing_ticker_days"] == 0
    assert adjusted["in_range_gap_ticker_days"] == 2
    assert adjusted["non_official_date_ticker_days"] == 2
    assert [g["ticker"] for g in adjusted["gap_tickers"]] == ["2330", "2454"]
    assert all(g["missing_days"] == 1 for g in adjusted["gap_tickers"])

    ref = cov["raw_gap_report_reference"]
    assert ref["complete"] == 29
    assert ref["pre_listing_only"] == 45
    assert ref["in_range_gaps"] == 15
    assert ref["in_range_gap_ticker_days"] == 236


def test_limitations_do_not_claim_strategy_valid(tmp_path):
    summary = _build(tmp_path)
    text = "\n".join(summary["limitations"])
    assert "反推 basis" in text
    assert "非 point-in-time" in text
    assert "2026-12-24" in text
    assert "volume" in text
    assert "讀取者未切換" in text
    assert "`daily_prices` 未修正" in text
    assert "NOT VERIFIED" in text
    assert "策略有效" not in text


# ---------------------------------------------------------------------------
# Report rendering
# ---------------------------------------------------------------------------


def test_report_contains_all_sections(tmp_path):
    summary = _build(tmp_path)
    report = render_report(summary)
    assert len(report.encode("utf-8")) < 100 * 1024
    for heading in (
        "## 1. 總覽",
        "## 2. 日曆差異",
        "## 3. `2026-10-23` 異常",
        "## 4. `2025-08-01` 缺列",
        "## 5. `daily_prices` vs raw 與 vs adjusted 比對",
        "## 6. 除權息差異樣例（2330）",
        "## 7. raw `value IS NULL` 摘要",
        "## 8. 覆蓋摘要（對官方日曆）",
        "## 9. 限制與結論",
    ):
        assert heading in report, heading
    assert "2026-10-23" in report
    assert "2025-08-01" in report
    assert "2026-12-28" in report
    assert "2026-12-29" in report
    assert "2272" not in report  # synthetic data, not canonical numbers
    assert "NOT VERIFIED" in report
    assert "讀取者未切換" in report
    assert "`daily_prices` 未修正" in report
    assert "RAW_GAP_REPORT" in report
    assert "29" in report and "236" in report


# ---------------------------------------------------------------------------
# CLI end-to-end
# ---------------------------------------------------------------------------


def _run_cli(db: Path, out_dir: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--db", str(db), "--out-dir", str(out_dir), *extra],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_cli_end_to_end_readonly_outputs(tmp_path):
    db = _seed(tmp_path)
    data_dir = db.parent
    assert sorted(p.name for p in data_dir.iterdir()) == ["tw_gm.sqlite"]
    db_sha = hashlib.sha256(db.read_bytes()).hexdigest()
    out_dir = tmp_path / "out"

    proc = _run_cli(db, out_dir, "--sample-limit", "3")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "comparison_summary.json" in proc.stdout
    assert "PRICE_COMPARISON_REPORT.md" in proc.stdout

    # DB untouched and no sidecars created.
    assert hashlib.sha256(db.read_bytes()).hexdigest() == db_sha
    assert sorted(p.name for p in data_dir.iterdir()) == ["tw_gm.sqlite"]
    assert not (data_dir / "tw_gm.sqlite-wal").exists()
    assert not (data_dir / "tw_gm.sqlite-shm").exists()

    # All expected outputs exist.
    summary_path = out_dir / SUMMARY_FILE
    report_path = out_dir / REPORT_FILE
    assert summary_path.is_file()
    assert report_path.is_file()
    report = report_path.read_text(encoding="utf-8")
    assert report_path.stat().st_size <= 100 * 1024
    assert "NOT VERIFIED" in report
    assert "## 9. 限制與結論" in report

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    meta = summary["meta"]
    assert meta["data_version"] == DEFAULT_DATA_VERSION
    assert meta["series_id"] == TAIEX_TOTAL_RETURN_SERIES_ID
    assert meta["sample_limit"] == 3
    assert meta["equal_tolerance"] == 1e-9
    assert meta["read_only_uri"] == "mode=ro&immutable=1"
    assert meta["generated_at_utc"].endswith("+00:00")
    assert meta["generated_at_taipei"].endswith("+08:00")
    assert meta["report_bytes"] == report_path.stat().st_size
    assert meta["elapsed_seconds"] is not None
    assert meta["db_path"].endswith("tw_gm.sqlite")
    assert meta["db_size_bytes"] == db.stat().st_size
    # Summary content matches the direct build for key numbers.
    assert summary["comparison"]["raw"]["fields"]["close"] == {
        "common": 28,
        "equal": 23,
        "diff": 4,
        "null": 1,
        "conflict": 0,
    }
    assert summary["anomaly_2026_10_23"]["daily_prices"]["row_count"] == 2
    assert summary["coverage"]["adjusted"]["in_range_gap_ticker_days"] == 2

    # Sample CSVs: row counts <= sample_limit (per category for calendar_diff).
    def read_csv(name: str) -> list[dict]:
        with (out_dir / name).open(encoding="utf-8", newline="") as fh:
            return list(csv.DictReader(fh))

    for name in (CSV_MISMATCH_RAW, CSV_MISMATCH_ADJUSTED):
        rows = read_csv(name)
        assert len(rows) == 3  # truncated from 4 and 6
        assert list(rows[0].keys()) == [
            "ticker",
            "trade_date",
            "daily_close",
            "observation_close",
            "observation_close_max",
            "n_values",
            "abs_diff",
        ]
    assert [r["trade_date"] for r in read_csv(CSV_MISMATCH_RAW)] == [
        "2025-08-06",
        "2026-12-01",
        "2026-12-02",
    ]
    null_rows = read_csv(CSV_NULL_RAW)
    assert len(null_rows) <= 3
    assert null_rows[0]["category"] == "total"
    assert null_rows[0]["null_rows"] == "3"
    cal_rows = read_csv(CSV_CALENDAR_DIFF)
    categories: dict[str, int] = {}
    for row in cal_rows:
        categories[row["category"]] = categories.get(row["category"], 0) + 1
    assert all(count <= 3 for count in categories.values())
    assert set(categories) == {
        "daily_only_in_overlap",
        "official_missing_in_daily",
        "daily_after_official_max_freshness",
        "adjusted_non_official",
    }
    # Only expected artefacts are written.
    assert sorted(p.name for p in out_dir.iterdir()) == sorted(
        [
            SUMMARY_FILE,
            REPORT_FILE,
            CSV_MISMATCH_RAW,
            CSV_MISMATCH_ADJUSTED,
            CSV_CALENDAR_DIFF,
            CSV_NULL_RAW,
        ]
    )


def test_cli_missing_db_returns_nonzero(tmp_path):
    proc = _run_cli(tmp_path / "nope.sqlite", tmp_path / "out")
    assert proc.returncode == 1
    assert "failed" in proc.stderr
    assert not (tmp_path / "out").exists()


def test_cli_forbidden_series_id_returns_nonzero(tmp_path):
    db = _seed(tmp_path)
    proc = _run_cli(db, tmp_path / "out", "--series-id", "^TWII")
    assert proc.returncode == 1
    assert "price-only" in proc.stderr
    assert not (tmp_path / "out").exists()


def test_cli_invalid_sample_limit_exits_nonzero(tmp_path):
    db = _seed(tmp_path)
    proc = _run_cli(db, tmp_path / "out", "--sample-limit", "0")
    assert proc.returncode == 2
    assert "--sample-limit" in proc.stderr


def test_cli_help_runs():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0
    for flag in ("--db", "--data-version", "--series-id", "--out-dir", "--sample-limit"):
        assert flag in proc.stdout


def test_run_comparison_default_out_dir(tmp_path, monkeypatch):
    db = _seed(tmp_path)
    monkeypatch.chdir(tmp_path)
    summary = run_comparison(db)
    out = tmp_path / "reports" / "price_comparison"
    assert (out / SUMMARY_FILE).is_file()
    assert (out / REPORT_FILE).is_file()
    assert (out / CSV_MISMATCH_RAW).is_file()
    assert summary["meta"]["data_version"] == DEFAULT_DATA_VERSION
    # DB still untouched after a direct run.
    assert sorted(p.name for p in db.parent.iterdir()) == ["tw_gm.sqlite"]
