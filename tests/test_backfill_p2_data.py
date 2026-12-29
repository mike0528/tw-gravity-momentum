"""Tests for the P2 stage-B data backfill (TASK-20261226-007, SPEC §3.2 / §3.3).

All tests are offline: network fetchers are replaced by fake sessions / injected
callables, every database is a synthetic SQLite file under pytest ``tmp_path``
built from the real ``src/tw_gm/db/schema.sql``. Tests never read ``.env``, the
canonical ``data/`` directory, the legacy workspace or the network.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from tw_gm.data import price_backfill, taiex_total_return
from tw_gm.data.backfill_common import default_data_version, month_spans, parse_numeric_cell, validate_fetched_at
from tw_gm.data.price_backfill import (
    ADJUSTMENT_NONE,
    ADJUSTMENT_YAHOO_ADJ_CLOSE_RATIO,
    NoDataForPeriod,
    PriceSourceError,
)
from tw_gm.db.repository import TAIEX_TOTAL_RETURN_SERIES_ID, MarketRepository

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "backfill_p2_data.py"
FETCHED_AT = "2026-12-27T17:00:00+08:00"
DATA_VERSION = "test-version-1"
BENCHMARK_KEYS = {
    "ok", "mode", "source", "series_id", "rows_fetched", "rows_written",
    "date_range", "errors", "dry_run", "report_out",
}
PRICES_KEYS = {
    "ok", "mode", "dry_run", "tickers", "sources", "start", "end",
    "rows_fetched", "rows_written", "by_ticker", "errors", "report_out",
}


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------


def _load_script_module():
    spec = importlib.util.spec_from_file_location("backfill_p2_data", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cli():
    return _load_script_module()


class FakeResponse:
    def __init__(self, payload=None, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.text = ""

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    """Fake ``requests.Session``: handler(url, params) -> payload | Exception."""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[tuple[str, dict]] = []

    def get(self, url, params=None, timeout=None):
        params = dict(params or {})
        self.calls.append((url, params))
        result = self.handler(url, params)
        if isinstance(result, Exception):
            raise result
        if isinstance(result, FakeResponse):
            return result
        return FakeResponse(result)


def mfi94u_payload(rows, *, fields=("日　期", "發行量加權股價報酬指數"), stat="OK"):
    return {
        "stat": stat,
        "title": "115年12月 發行量加權股價報酬指數",
        "date": "20261201",
        "fields": list(fields),
        "data": [list(r) for r in rows],
    }


TWSE_FIELDS = ["日期", "成交股數", "成交金額", "開盤價", "最高價", "最低價", "收盤價", "漲跌價差", "成交筆數", "註記"]
TPEX_FIELDS = ["日 期", "成交張數", "成交仟元", "開盤", "最高", "最低", "收盤", "漲跌", "筆數"]


def twse_row(date, o, h, l, c, note=""):
    return [date, "1,000", "1,000,000", o, h, l, c, "0.00", "10", note]


def twse_payload(rows, *, fields=None, stat="OK", total=None):
    payload = {"stat": stat, "title": "115年12月 2330 台積電 各日成交資訊", "date": "20261201",
               "fields": list(TWSE_FIELDS if fields is None else fields), "data": [list(r) for r in rows]}
    if total is not None:
        payload["total"] = total
    return payload


def tpex_row(date, o, h, l, c):
    return [date, "1,000", "1,000,000", o, h, l, c, "0.00", "10"]


def tpex_payload(rows, *, fields=None, stat="ok", total_count=None):
    table = {"title": "個股日成交資訊", "subtitle": "6488 環球晶 115年12月", "date": "20261201",
             "fields": list(TPEX_FIELDS if fields is None else fields), "data": [list(r) for r in rows]}
    payload = {"tables": [table], "date": "20261201", "code": "6488", "name": "", "stat": stat}
    if total_count is not None:
        payload["totalCount"] = total_count
    return payload


def yahoo_day(date, close, *, adj_close=None, open_=None, high=None, low=None):
    return {
        "trade_date": date,
        "open": close if open_ is None else open_,
        "high": close if high is None else high,
        "low": close if low is None else low,
        "close": close,
        "adj_close": close if adj_close is None else adj_close,
        "dividends": 0.0,
        "stock_splits": 0.0,
    }


def make_db(path: Path, *, universe: dict[str, str] | None = None, trade_dates: list[str] | None = None):
    repo = MarketRepository(path)
    if universe:
        repo.upsert_dataframe(
            "universe_stocks",
            pd.DataFrame(
                [
                    {"ticker": t, "name": t, "market": m, "sector_key": "other", "is_core_pool": 1,
                     "is_watchlist": 0, "is_attention": 0, "updated_at": "2026-12-27T00:00:00"}
                    for t, m in universe.items()
                ]
            ),
            ["ticker"],
        )
    if trade_dates:
        repo.upsert_dataframe(
            "daily_prices",
            pd.DataFrame(
                [
                    {"ticker": "2330", "trade_date": d, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0,
                     "volume": 1.0, "turnover_twd": 1.0, "pe_ratio": None, "pb_ratio": None, "dividend_yield": None}
                    for d in trade_dates
                ]
            ),
            ["ticker", "trade_date"],
        )
    return repo


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sqlite_rows(db: Path, sql: str, params=()):
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


# ===========================================================================
# Benchmark: parsing the official MFI94U month payload
# ===========================================================================


def test_parse_mfi94u_month_normalises_roc_dates_and_comma_values():
    payload = mfi94u_payload([["115/12/02", "95,398.35"], ["115/12/01", "96,064.46"]])
    rows = taiex_total_return.parse_mfi94u_month(payload, year=2026, month=12)
    assert [r["trade_date"] for r in rows] == ["2026-12-01", "2026-12-02"]
    assert rows[0]["value"] == pytest.approx(96064.46)
    assert rows[1]["value"] == pytest.approx(95398.35)
    assert all(r["quality_flags"] == [] for r in rows)


def test_parse_mfi94u_month_missing_cells_become_null_and_flagged():
    payload = mfi94u_payload([["115/12/01", ""], ["115/12/02", "--"], ["115/12/03", "88,099.85"]])
    rows = taiex_total_return.parse_mfi94u_month(payload, year=2026, month=12)
    assert rows[0]["value"] is None
    assert rows[1]["value"] is None
    assert rows[2]["value"] == pytest.approx(88099.85)
    assert rows[0]["quality_flags"] == ["missing_source_value"]
    assert rows[1]["quality_flags"] == ["missing_source_value"]
    assert rows[2]["quality_flags"] == []


def test_parse_mfi94u_month_zero_is_a_real_value_not_missing():
    payload = mfi94u_payload([["115/12/01", "0.0"]])
    rows = taiex_total_return.parse_mfi94u_month(payload, year=2026, month=12)
    assert rows[0]["value"] == 0.0
    assert rows[0]["quality_flags"] == []


def test_parse_mfi94u_month_accepts_extra_columns_and_ascii_space_header():
    payload = mfi94u_payload(
        [["115/12/01", "x", "96,064.46"]],
        fields=("日 期", "備註", "發行量加權股價報酬指數"),
    )
    rows = taiex_total_return.parse_mfi94u_month(payload, year=2026, month=12)
    assert rows == [{"trade_date": "2026-12-01", "value": pytest.approx(96064.46), "quality_flags": []}]


def test_parse_mfi94u_month_rejects_missing_columns():
    no_value = mfi94u_payload([["115/12/01", "1"]], fields=("日　期", "收盤指數"))
    with pytest.raises(taiex_total_return.TotalReturnSourceError, match="missing total-return column"):
        taiex_total_return.parse_mfi94u_month(no_value, year=2026, month=12)
    no_date = mfi94u_payload([["1"]], fields=("指數", "發行量加權股價報酬指數"))
    with pytest.raises(taiex_total_return.TotalReturnSourceError, match="missing date column"):
        taiex_total_return.parse_mfi94u_month(no_date, year=2026, month=12)


def test_parse_mfi94u_month_rejects_invalid_dates():
    for bad in ("115/13/01", "115/12/32", "abc", "", "2026-12-01x"):
        payload = mfi94u_payload([[bad, "1.0"]])
        with pytest.raises(taiex_total_return.TotalReturnSourceError):
            taiex_total_return.parse_mfi94u_month(payload, year=2026, month=12)


def test_parse_mfi94u_month_rejects_date_outside_requested_month():
    payload = mfi94u_payload([["115/11/28", "95,092.04"]])
    with pytest.raises(taiex_total_return.TotalReturnSourceError, match="outside the requested month"):
        taiex_total_return.parse_mfi94u_month(payload, year=2026, month=12)


def test_parse_mfi94u_month_rejects_duplicate_dates():
    payload = mfi94u_payload([["115/12/01", "1.0"], ["115/12/02", "2.0"], ["115/12/01", "3.0"]])
    with pytest.raises(taiex_total_return.TotalReturnSourceError, match="duplicate trade_date"):
        taiex_total_return.parse_mfi94u_month(payload, year=2026, month=12)


def test_parse_mfi94u_month_rejects_non_numeric_value():
    for bad in ("abc", "96,064.4.6", "inf", "-inf"):
        payload = mfi94u_payload([["115/12/01", bad]])
        with pytest.raises(taiex_total_return.TotalReturnSourceError):
            taiex_total_return.parse_mfi94u_month(payload, year=2026, month=12)
    # "nan" is one of the documented missing tokens -> NULL, never 0 or a number.
    rows = taiex_total_return.parse_mfi94u_month(mfi94u_payload([["115/12/01", "nan"]]), year=2026, month=12)
    assert rows[0]["value"] is None and rows[0]["quality_flags"] == ["missing_source_value"]


def test_parse_mfi94u_month_rejects_non_ok_stat_and_malformed_payloads():
    with pytest.raises(taiex_total_return.TotalReturnSourceError, match="stat"):
        taiex_total_return.parse_mfi94u_month(mfi94u_payload([], stat="查詢日期大於今日"), year=2026, month=12)
    with pytest.raises(taiex_total_return.TotalReturnSourceError):
        taiex_total_return.parse_mfi94u_month(["not", "a", "dict"], year=2026, month=12)
    with pytest.raises(taiex_total_return.TotalReturnSourceError):
        taiex_total_return.parse_mfi94u_month({"stat": "OK", "fields": ["日　期"], "data": []}, year=2026, month=12)
    with pytest.raises(taiex_total_return.TotalReturnSourceError, match="malformed"):
        taiex_total_return.parse_mfi94u_month(mfi94u_payload([["115/12/01"]]), year=2026, month=12)
    with pytest.raises(taiex_total_return.TotalReturnSourceError, match="empty date"):
        taiex_total_return.parse_mfi94u_month(mfi94u_payload([["", "1.0"]]), year=2026, month=12)


# ===========================================================================
# Benchmark: series id guard, row builder, fetch loop
# ===========================================================================


@pytest.mark.parametrize("bad", ["^TWII", "TWII", "", "   ", None, "TAIEX_50_TOTAL_RETURN", "taiex_total_return"])
def test_validate_benchmark_series_id_rejects_twii_and_other_ids(bad):
    with pytest.raises(ValueError):
        taiex_total_return.validate_benchmark_series_id(bad)


def test_validate_benchmark_series_id_accepts_taiex_total_return():
    assert taiex_total_return.validate_benchmark_series_id(" TAIEX_TOTAL_RETURN ") == TAIEX_TOTAL_RETURN_SERIES_ID


def test_build_benchmark_rows_sets_provenance_and_rejects_twii():
    parsed = [{"trade_date": "2026-12-02", "value": 95398.35, "quality_flags": []},
              {"trade_date": "2026-12-01", "value": None, "quality_flags": ["missing_source_value"]}]
    rows = taiex_total_return.build_benchmark_rows(parsed, data_version="v1", fetched_at=FETCHED_AT)
    assert [r["trade_date"] for r in rows] == ["2026-12-01", "2026-12-02"]
    for r in rows:
        assert set(r) == {"series_id", "trade_date", "value", "source", "data_version", "fetched_at", "quality_flags_json"}
        assert r["series_id"] == TAIEX_TOTAL_RETURN_SERIES_ID
        assert r["source"] == taiex_total_return.BENCHMARK_SOURCE
        assert r["data_version"] == "v1"
        assert r["fetched_at"] == FETCHED_AT
    assert rows[0]["value"] is None
    assert rows[0]["quality_flags_json"] == '["missing_source_value"]'
    assert rows[1]["value"] == pytest.approx(95398.35)
    for forbidden in ("^TWII", "TWII"):
        with pytest.raises(ValueError):
            taiex_total_return.build_benchmark_rows(parsed, data_version="v1", fetched_at=FETCHED_AT, series_id=forbidden)


def test_build_benchmark_rows_rejects_bad_metadata_and_values():
    parsed = [{"trade_date": "2026-12-01", "value": 1.0}]
    with pytest.raises(ValueError):
        taiex_total_return.build_benchmark_rows(parsed, data_version="", fetched_at=FETCHED_AT)
    with pytest.raises(ValueError):
        taiex_total_return.build_benchmark_rows(parsed, data_version="v1", fetched_at="2026-12-27T17:00:00")
    with pytest.raises(ValueError):
        taiex_total_return.build_benchmark_rows(parsed, data_version="v1", fetched_at=FETCHED_AT, source="")
    with pytest.raises(ValueError):
        taiex_total_return.build_benchmark_rows([{"trade_date": "2026-12-01", "value": "abc"}], data_version="v1", fetched_at=FETCHED_AT)
    with pytest.raises(ValueError):
        taiex_total_return.build_benchmark_rows([{"trade_date": "2026-13-01", "value": 1.0}], data_version="v1", fetched_at=FETCHED_AT)


def test_fetch_taiex_total_return_iterates_months_and_filters_to_range():
    calls = []

    def handler(url, params):
        calls.append((url, params["date"]))
        if params["date"] == "20261101":
            return mfi94u_payload([["115/11/02", "103,873.24"], ["115/11/30", "95,092.04"]])
        return mfi94u_payload([["115/12/01", "96,064.46"], ["115/12/02", "95,398.35"]])

    session = FakeSession(handler)
    rows, errors, meta = taiex_total_return.fetch_taiex_total_return(
        "2026-11-03", "2026-12-01", session=session, sleep_sec=0
    )
    assert calls == [(taiex_total_return.TWSE_MFI94U_URL, "20261101"), (taiex_total_return.TWSE_MFI94U_URL, "20261201")]
    assert errors == []
    assert [r["trade_date"] for r in rows] == ["2026-11-30", "2026-12-01"]
    assert meta["months_requested"] == 2 and meta["months_ok"] == 2 and meta["months_failed"] == 0


def test_fetch_taiex_total_return_records_month_failure_and_keeps_other_months():
    def handler(url, params):
        if params["date"] == "20261101":
            return {"stat": "很抱歉，沒有符合條件的資料!", "total": 0}
        return mfi94u_payload([["115/12/01", "96,064.46"]])

    rows, errors, meta = taiex_total_return.fetch_taiex_total_return(
        "2026-11-01", "2026-12-01", session=FakeSession(handler), sleep_sec=0
    )
    assert [r["trade_date"] for r in rows] == ["2026-12-01"]
    assert len(errors) == 1 and "2026-11" in errors[0]
    assert meta["months_failed"] == 1 and meta["months_ok"] == 1


def test_fetch_taiex_total_return_records_http_and_json_failures():
    def handler(url, params):
        if params["date"] == "20261101":
            return RuntimeError("connection reset")
        return RuntimeError("boom")

    rows, errors, meta = taiex_total_return.fetch_taiex_total_return(
        "2026-11-01", "2026-12-01", session=FakeSession(handler), sleep_sec=0
    )
    assert rows == []
    assert len(errors) == 2 and meta["months_failed"] == 2

    def bad_json(url, params):
        return FakeResponse(ValueError("not json"))

    _, errors, _ = taiex_total_return.fetch_taiex_total_return(
        "2026-12-01", "2026-12-01", session=FakeSession(bad_json), sleep_sec=0
    )
    assert len(errors) == 1 and "not JSON" in errors[0]


def test_fetch_taiex_total_return_rejects_start_before_earliest_month():
    with pytest.raises(ValueError, match="earliest"):
        taiex_total_return.fetch_taiex_total_return("2002-12-01", "2026-12-01", session=FakeSession(lambda u, p: None), sleep_sec=0)
    with pytest.raises(ValueError):
        taiex_total_return.fetch_taiex_total_return("2026-12-02", "2026-12-01", session=FakeSession(lambda u, p: None), sleep_sec=0)


def test_fetch_taiex_total_return_rejects_payload_with_out_of_month_date():
    def handler(url, params):
        return mfi94u_payload([["115/12/01", "96,064.46"]])

    rows, errors, meta = taiex_total_return.fetch_taiex_total_return(
        "2026-11-01", "2026-12-01", session=FakeSession(handler), sleep_sec=0
    )
    # The November request returns a December date -> rejected as outside the requested
    # month (error recorded); the genuine December request is still parsed and kept.
    assert [r["trade_date"] for r in rows] == ["2026-12-01"]
    assert any("outside the requested month" in e for e in errors)
    assert meta["months_failed"] == 1 and meta["months_ok"] == 1


# ===========================================================================
# Benchmark: backfill_benchmark (DB writes, idempotency, dry-run, failures)
# ===========================================================================


def _patch_mfi94u(monkeypatch, mapping):
    """Patch fetch_mfi94u_month: mapping 'YYYYMM' -> payload | Exception."""
    def fake(session, year, month, *, timeout_sec=30):
        key = f"{year:04d}{month:02d}"
        value = mapping.get(key)
        if value is None:
            return mfi94u_payload([])
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(taiex_total_return, "fetch_mfi94u_month", fake)


def test_backfill_benchmark_writes_taiex_total_return_and_is_idempotent(tmp_path, monkeypatch):
    db = tmp_path / "bench.sqlite"
    make_db(db)
    _patch_mfi94u(monkeypatch, {
        "202611": mfi94u_payload([["115/11/02", "103,873.24"], ["115/11/30", "95,092.04"]]),
        "202612": mfi94u_payload([["115/12/01", "96,064.46"], ["115/12/02", ""], ["115/12/03", "97,227.89"]]),
    })
    report = taiex_total_return.backfill_benchmark(
        db, start_date="2026-11-01", end_date="2026-12-31", data_version="dv1",
        fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert report["ok"] is True and report["status"] == "OK"
    assert report["rows_fetched"] == 5 and report["rows_written"] == 5
    assert report["date_range"] == {"start": "2026-11-02", "end": "2026-12-03"}
    for key in BENCHMARK_KEYS:
        assert key in report
    assert report["mode"] == "benchmark"
    assert report["series_id"] == TAIEX_TOTAL_RETURN_SERIES_ID
    assert report["source"] == "twse_taiex_total_return"
    assert report["dry_run"] is False

    repo = MarketRepository(db)
    df = repo.load_benchmark_series(TAIEX_TOTAL_RETURN_SERIES_ID)
    assert len(df) == 5
    assert set(df["series_id"]) == {TAIEX_TOTAL_RETURN_SERIES_ID}
    assert set(df["source"]) == {"twse_taiex_total_return"}
    assert set(df["data_version"]) == {"dv1"}
    assert set(df["fetched_at"]) == {FETCHED_AT}
    assert df["trade_date"].tolist() == sorted(df["trade_date"].tolist())
    missing = df[df["trade_date"] == "2026-12-02"].iloc[0]
    assert pd.isna(missing["value"])  # NULL, never 0
    assert missing["quality_flags_json"] == '["missing_source_value"]'
    assert df[df["trade_date"] == "2026-12-01"].iloc[0]["value"] == pytest.approx(96064.46)

    # Re-run with the same data_version: same primary key -> no duplicates, value updated.
    _patch_mfi94u(monkeypatch, {
        "202611": mfi94u_payload([["115/11/02", "103,873.24"], ["115/11/30", "95,092.04"]]),
        "202612": mfi94u_payload([["115/12/01", "96,064.50"], ["115/12/02", ""], ["115/12/03", "97,227.89"]]),
    })
    report2 = taiex_total_return.backfill_benchmark(
        db, start_date="2026-11-01", end_date="2026-12-31", data_version="dv1",
        fetched_at="2026-12-27T18:00:00+08:00", sleep_sec=0,
    )
    assert report2["ok"] is True and report2["rows_written"] == 5
    df2 = repo.load_benchmark_series(TAIEX_TOTAL_RETURN_SERIES_ID)
    assert len(df2) == 5
    assert df2[df2["trade_date"] == "2026-12-01"].iloc[0]["value"] == pytest.approx(96064.50)
    assert set(df2["fetched_at"]) == {"2026-12-27T18:00:00+08:00"}

    # A different data_version is kept as a separate version (no overwrite).
    report3 = taiex_total_return.backfill_benchmark(
        db, start_date="2026-12-01", end_date="2026-12-31", data_version="dv2", fetched_at=FETCHED_AT, sleep_sec=0
    )
    assert report3["ok"] is True
    assert len(repo.load_benchmark_series(TAIEX_TOTAL_RETURN_SERIES_ID, data_version="dv1")) == 5
    assert len(repo.load_benchmark_series(TAIEX_TOTAL_RETURN_SERIES_ID, data_version="dv2")) == 3


def test_backfill_benchmark_never_stores_twii(tmp_path, monkeypatch):
    db = tmp_path / "bench.sqlite"
    make_db(db)
    _patch_mfi94u(monkeypatch, {"202612": mfi94u_payload([["115/12/01", "96,064.46"]])})
    report = taiex_total_return.backfill_benchmark(
        db, start_date="2026-12-01", end_date="2026-12-31", data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0
    )
    assert report["ok"] is True
    ids = {r[0] for r in sqlite_rows(db, "SELECT DISTINCT series_id FROM benchmark_series")}
    assert ids == {"TAIEX_TOTAL_RETURN"}
    assert not ({"^TWII", "TWII"} & ids)
    # Passing ^TWII/TWII as series_id is refused before any fetch or write.
    with pytest.raises(ValueError):
        taiex_total_return.backfill_benchmark(
            db, start_date="2026-12-01", end_date="2026-12-31", series_id="^TWII", sleep_sec=0
        )
    assert len(sqlite_rows(db, "SELECT * FROM benchmark_series")) == 1


def test_backfill_benchmark_dry_run_writes_nothing_and_does_not_touch_db(tmp_path, monkeypatch):
    db = tmp_path / "bench.sqlite"
    make_db(db)
    before = sha256(db)
    _patch_mfi94u(monkeypatch, {"202612": mfi94u_payload([["115/12/01", "96,064.46"], ["115/12/02", "95,398.35"]])})
    report = taiex_total_return.backfill_benchmark(
        db, start_date="2026-12-01", end_date="2026-12-31", data_version="dv1",
        fetched_at=FETCHED_AT, dry_run=True, sleep_sec=0,
    )
    assert report["ok"] is True and report["dry_run"] is True
    assert report["rows_fetched"] == 2 and report["rows_written"] == 0
    assert report["date_range"] == {"start": "2026-12-01", "end": "2026-12-02"}
    assert sha256(db) == before
    assert sqlite_rows(db, "SELECT COUNT(*) FROM benchmark_series") == [(0,)]

    # Dry-run with a non-existent DB path must not create the file.
    missing = tmp_path / "does-not-exist.sqlite"
    report2 = taiex_total_return.backfill_benchmark(
        missing, start_date="2026-12-01", end_date="2026-12-31", dry_run=True, fetched_at=FETCHED_AT, sleep_sec=0
    )
    assert report2["ok"] is True
    assert not missing.exists()


def test_backfill_benchmark_source_failure_writes_nothing(tmp_path, monkeypatch):
    db = tmp_path / "bench.sqlite"
    make_db(db)
    _patch_mfi94u(monkeypatch, {"202611": RuntimeError("connection reset"), "202612": RuntimeError("connection reset")})
    report = taiex_total_return.backfill_benchmark(
        db, start_date="2026-11-01", end_date="2026-12-31", data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0
    )
    assert report["ok"] is False and report["status"] == "FAILED"
    assert report["rows_fetched"] == 0 and report["rows_written"] == 0
    assert len(report["errors"]) == 2
    assert report["date_range"] == {"start": None, "end": None}
    assert sqlite_rows(db, "SELECT COUNT(*) FROM benchmark_series") == [(0,)]


def test_backfill_benchmark_partial_month_failure_reports_partial_and_writes_good_month(tmp_path, monkeypatch):
    db = tmp_path / "bench.sqlite"
    make_db(db)
    _patch_mfi94u(monkeypatch, {
        "202611": {"stat": "很抱歉，沒有符合條件的資料!", "total": 0},
        "202612": mfi94u_payload([["115/12/01", "96,064.46"]]),
    })
    report = taiex_total_return.backfill_benchmark(
        db, start_date="2026-11-01", end_date="2026-12-31", data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0
    )
    assert report["ok"] is False and report["status"] == "PARTIAL"
    assert report["rows_fetched"] == 1 and report["rows_written"] == 1
    assert report["months_failed"] == 1 and report["months_ok"] == 1
    assert len(report["errors"]) == 1
    assert sqlite_rows(db, "SELECT COUNT(*) FROM benchmark_series") == [(1,)]


def test_backfill_benchmark_missing_db_in_write_mode_reports_error_without_fetch(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(taiex_total_return, "fetch_mfi94u_month", lambda *a, **k: called.append(1))
    missing = tmp_path / "missing.sqlite"
    report = taiex_total_return.backfill_benchmark(
        missing, start_date="2026-12-01", end_date="2026-12-31", fetched_at=FETCHED_AT, sleep_sec=0
    )
    assert report["ok"] is False and report["status"] == "FAILED"
    assert any("db_missing" in e for e in report["errors"])
    assert called == []
    assert not missing.exists()


def test_backfill_benchmark_default_data_version_uses_fetch_date(tmp_path, monkeypatch):
    db = tmp_path / "bench.sqlite"
    make_db(db)
    _patch_mfi94u(monkeypatch, {"202612": mfi94u_payload([["115/12/01", "96,064.46"]])})
    report = taiex_total_return.backfill_benchmark(
        db, start_date="2026-12-01", end_date="2026-12-31", fetched_at=FETCHED_AT, dry_run=True, sleep_sec=0
    )
    assert report["data_version"] == "twse_mfi94u-20261227"
    assert default_data_version("twse_mfi94u", today="2026-12-27") == "twse_mfi94u-20261227"


# ===========================================================================
# Prices: TWSE / TPEx / Yahoo parsers
# ===========================================================================


def test_parse_twse_stock_month_normalises_rows_and_note():
    payload = twse_payload([
        twse_row("115/12/02", "2,340.00", "2,350.00", "2,280.00", "2,310.00"),
        twse_row("115/12/01", "2,270.00", "2,335.00", "2,270.00", "2,280.00", note="除息"),
    ])
    rows = price_backfill.parse_twse_stock_month(payload, ticker="2330", year=2026, month=12)
    assert [r["trade_date"] for r in rows] == ["2026-12-01", "2026-12-02"]
    assert rows[0] == {"trade_date": "2026-12-01", "open": 2270.0, "high": 2335.0, "low": 2270.0,
                       "close": 2280.0, "note": "除息"}
    assert rows[1]["close"] == pytest.approx(2310.0)
    assert rows[1]["note"] == ""


def test_parse_twse_stock_month_missing_tokens_become_none():
    payload = twse_payload([
        twse_row("115/12/01", "--", "--", "--", "--", note="停止交易"),
        twse_row("115/12/02", "2,340.00", "2,350.00", "2,280.00", "2,310.00"),
    ])
    rows = price_backfill.parse_twse_stock_month(payload, ticker="2330", year=2026, month=12)
    assert rows[0]["open"] is None and rows[0]["high"] is None and rows[0]["low"] is None and rows[0]["close"] is None
    assert rows[0]["note"] == "停止交易"
    assert rows[1]["close"] == pytest.approx(2310.0)


def test_parse_twse_stock_month_rejects_missing_columns():
    fields = [f for f in TWSE_FIELDS if f != "收盤價"]
    payload = twse_payload([twse_row("115/12/01", "1", "1", "1", "1")], fields=fields)
    with pytest.raises(PriceSourceError, match="missing column"):
        price_backfill.parse_twse_stock_month(payload, ticker="2330", year=2026, month=12)
    with pytest.raises(PriceSourceError, match="missing date column"):
        price_backfill.parse_twse_stock_month(twse_payload([["1"] * 10], fields=["x"] * 10), ticker="2330", year=2026, month=12)


def test_parse_twse_stock_month_rejects_bad_rows():
    bad_date = twse_payload([twse_row("115/13/01", "1", "1", "1", "1")])
    with pytest.raises(PriceSourceError, match="invalid date"):
        price_backfill.parse_twse_stock_month(bad_date, ticker="2330", year=2026, month=12)
    outside = twse_payload([twse_row("115/11/28", "1", "1", "1", "1")])
    with pytest.raises(PriceSourceError, match="outside the requested month"):
        price_backfill.parse_twse_stock_month(outside, ticker="2330", year=2026, month=12)
    dup = twse_payload([twse_row("115/12/01", "1", "1", "1", "1"), twse_row("115/12/01", "2", "2", "2", "2")])
    with pytest.raises(PriceSourceError, match="duplicate trade_date"):
        price_backfill.parse_twse_stock_month(dup, ticker="2330", year=2026, month=12)
    non_num = twse_payload([twse_row("115/12/01", "abc", "1", "1", "1")])
    with pytest.raises(PriceSourceError, match="non-numeric"):
        price_backfill.parse_twse_stock_month(non_num, ticker="2330", year=2026, month=12)
    short = twse_payload([["115/12/01", "1"]])
    with pytest.raises(PriceSourceError, match="malformed"):
        price_backfill.parse_twse_stock_month(short, ticker="2330", year=2026, month=12)
    with pytest.raises(PriceSourceError, match="missing 'fields'"):
        price_backfill.parse_twse_stock_month({"stat": "OK"}, ticker="2330", year=2026, month=12)


def test_parse_twse_stock_month_no_data_and_unexpected_stat():
    with pytest.raises(NoDataForPeriod):
        price_backfill.parse_twse_stock_month(
            {"stat": "很抱歉，沒有符合條件的資料!", "total": 0}, ticker="6488", year=2026, month=12
        )
    with pytest.raises(NoDataForPeriod):
        price_backfill.parse_twse_stock_month(twse_payload([]), ticker="2330", year=2026, month=12)
    with pytest.raises(PriceSourceError):
        price_backfill.parse_twse_stock_month({"stat": "系統忙碌中"}, ticker="2330", year=2026, month=12)
    with pytest.raises(PriceSourceError):
        price_backfill.parse_twse_stock_month("nope", ticker="2330", year=2026, month=12)


def test_parse_tpex_stock_month_normalises_rows():
    payload = tpex_payload([
        tpex_row("115/12/02", "641.00", "642.00", "560.00", "565.00"),
        tpex_row("115/12/01", "618.00", "618.00", "584.00", "618.00"),
    ])
    rows = price_backfill.parse_tpex_stock_month(payload, ticker="6488", year=2026, month=12)
    assert [r["trade_date"] for r in rows] == ["2026-12-01", "2026-12-02"]
    assert rows[0] == {"trade_date": "2026-12-01", "open": 618.0, "high": 618.0, "low": 584.0, "close": 618.0, "note": ""}
    assert rows[1]["close"] == pytest.approx(565.0)


def test_parse_tpex_stock_month_no_data_and_errors():
    with pytest.raises(NoDataForPeriod):
        price_backfill.parse_tpex_stock_month(tpex_payload([]), ticker="6488", year=2026, month=12)
    with pytest.raises(PriceSourceError):
        price_backfill.parse_tpex_stock_month({"stat": "error", "tables": []}, ticker="6488", year=2026, month=12)
    with pytest.raises(PriceSourceError, match="no 'tables'"):
        price_backfill.parse_tpex_stock_month({"stat": "ok"}, ticker="6488", year=2026, month=12)
    with pytest.raises(PriceSourceError, match="missing column"):
        price_backfill.parse_tpex_stock_month(
            tpex_payload([tpex_row("115/12/01", "1", "1", "1", "1")], fields=[f for f in TPEX_FIELDS if f != "收盤"]),
            ticker="6488", year=2026, month=12,
        )
    with pytest.raises(PriceSourceError):
        price_backfill.parse_tpex_stock_month("nope", ticker="6488", year=2026, month=12)


def test_parse_tpex_stock_month_strips_trailing_asterisk_from_dates():
    # TASK-20261229-002: TPEx month rows may carry a trailing '*' on the date cell.
    payload = tpex_payload([
        tpex_row("104/07/22*", "120.00", "125.00", "118.00", "124.00"),
        tpex_row("104/07/23", "124.00", "126.00", "122.00", "123.00"),
        tpex_row("104/07/24*", "123.00", "124.00", "121.00", "122.00"),
    ])
    rows = price_backfill.parse_tpex_stock_month(payload, ticker="3081", year=2015, month=7)
    assert [r["trade_date"] for r in rows] == ["2015-07-22", "2015-07-23", "2015-07-24"]
    # Only the date is parsed; no field/flag is added and the '*' is not recorded.
    assert rows[0] == {"trade_date": "2015-07-22", "open": 120.0, "high": 125.0, "low": 118.0,
                       "close": 124.0, "note": ""}
    assert rows[1] == {"trade_date": "2015-07-23", "open": 124.0, "high": 126.0, "low": 122.0,
                       "close": 123.0, "note": ""}
    assert price_backfill._parse_tpex_date("114/12/23*") == "2025-12-23"
    assert price_backfill._parse_tpex_date("114/12/23") == "2025-12-23"


def test_parse_tpex_stock_month_starred_date_matches_plain_date():
    starred = tpex_payload([tpex_row("114/12/23*", "618.00", "618.00", "584.00", "618.00")])
    plain = tpex_payload([tpex_row("114/12/23", "618.00", "618.00", "584.00", "618.00")])
    rows_starred = price_backfill.parse_tpex_stock_month(starred, ticker="6620", year=2025, month=12)
    rows_plain = price_backfill.parse_tpex_stock_month(plain, ticker="6620", year=2025, month=12)
    assert rows_starred == rows_plain
    assert rows_starred == [{"trade_date": "2025-12-23", "open": 618.0, "high": 618.0, "low": 584.0,
                             "close": 618.0, "note": ""}]


@pytest.mark.parametrize("bad", ["104/13/40", "104/13/40*", "abc", "abc*", "*", "104/07/22**", "104/07/22*x"])
def test_parse_tpex_stock_month_invalid_dates_still_rejected(bad):
    payload = tpex_payload([tpex_row(bad, "1", "1", "1", "1")])
    with pytest.raises(PriceSourceError, match="invalid date"):
        price_backfill.parse_tpex_stock_month(payload, ticker="6488", year=2015, month=7)


def test_parse_tpex_stock_month_starred_date_outside_month_still_rejected():
    payload = tpex_payload([tpex_row("104/08/03*", "1", "1", "1", "1")])
    with pytest.raises(PriceSourceError, match="outside the requested month"):
        price_backfill.parse_tpex_stock_month(payload, ticker="6488", year=2015, month=7)


def test_parse_twse_stock_month_does_not_strip_asterisk():
    # The '*' tolerance is TPEx-only; TWSE date parsing is unchanged.
    payload = twse_payload([twse_row("115/12/01*", "1", "1", "1", "1")])
    with pytest.raises(PriceSourceError, match="invalid date"):
        price_backfill.parse_twse_stock_month(payload, ticker="2330", year=2026, month=12)


def test_fetch_yahoo_history_converts_dataframe_and_flags_missing_columns(monkeypatch):
    frame = pd.DataFrame(
        {
            "Open": [2165.0, 2160.0],
            "High": [2180.0, 2200.0],
            "Low": [2135.0, 2145.0],
            "Close": [2145.0, 2195.0],
            "Adj Close": [2100.0, 2195.0],
            "Volume": [1000.0, 2000.0],
            "Dividends": [0.0, 0.0],
            "Stock Splits": [0.0, 0.0],
        },
        index=pd.to_datetime(["2026-12-22", "2026-12-21"]),
    )

    class FakeTicker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, **kwargs):
            FakeTicker.last_kwargs = kwargs
            return frame

    fake_yf = type("FakeYF", (), {"Ticker": FakeTicker})
    monkeypatch.setitem(sys.modules, "yfinance", fake_yf)
    rows = price_backfill.fetch_yahoo_history("2330.TW", "2026-12-01", "2026-12-22")
    assert [r["trade_date"] for r in rows] == ["2026-12-21", "2026-12-22"]
    assert rows[0]["adj_close"] == pytest.approx(2195.0)
    assert rows[1]["adj_close"] == pytest.approx(2100.0)
    assert FakeTicker.last_kwargs["auto_adjust"] is False
    assert FakeTicker.last_kwargs["end"] == "2026-12-23"  # Yahoo end is exclusive
    assert FakeTicker.last_kwargs["actions"] is True

    # Empty frame -> NoDataForPeriod
    frame = frame.iloc[0:0]
    with pytest.raises(NoDataForPeriod):
        price_backfill.fetch_yahoo_history("2330.TW", "2026-12-01", "2026-12-22")

    # Missing Adj Close column -> PriceSourceError
    frame = pd.DataFrame({"Open": [1.0], "High": [1.0], "Low": [1.0], "Close": [1.0]},
                         index=pd.to_datetime(["2026-12-22"]))
    with pytest.raises(PriceSourceError, match="missing columns"):
        price_backfill.fetch_yahoo_history("2330.TW", "2026-12-01", "2026-12-22")

    # Request exception -> PriceSourceError
    class BoomTicker:
        def __init__(self, symbol):
            pass

        def history(self, **kwargs):
            raise RuntimeError("network down")

    monkeypatch.setitem(sys.modules, "yfinance", type("FakeYF", (), {"Ticker": BoomTicker}))
    with pytest.raises(PriceSourceError, match="history request failed"):
        price_backfill.fetch_yahoo_history("2330.TW", "2026-12-01", "2026-12-22")


# ===========================================================================
# Prices: observation row builders
# ===========================================================================


def test_build_raw_observation_rows_provenance_and_flags():
    days = [
        {"trade_date": "2026-12-01", "open": 2270.0, "high": 2335.0, "low": 2270.0, "close": 2280.0, "note": "除息"},
        {"trade_date": "2026-12-02", "open": None, "high": None, "low": None, "close": None, "note": ""},
    ]
    rows = price_backfill.build_raw_observation_rows("2330", "twse", days, data_version="dv1", fetched_at=FETCHED_AT)
    assert len(rows) == 8
    first = rows[0]
    assert set(first) == {
        "ticker", "trade_date", "field", "basis", "value", "source", "source_field",
        "data_version", "adjustment_method", "available_at", "fetched_at", "quality_flags_json",
    }
    assert first["basis"] == "raw" and first["source"] == "twse"
    assert first["adjustment_method"] == ADJUSTMENT_NONE
    assert first["available_at"] is None
    assert first["fetched_at"] == FETCHED_AT and first["data_version"] == "dv1"
    by_field = {r["field"]: r for r in rows if r["trade_date"] == "2026-12-01"}
    assert by_field["open"]["source_field"] == "開盤價"
    assert by_field["high"]["source_field"] == "最高價"
    assert by_field["low"]["source_field"] == "最低價"
    assert by_field["close"]["source_field"] == "收盤價"
    assert by_field["close"]["value"] == pytest.approx(2280.0)
    assert json.loads(by_field["close"]["quality_flags_json"]) == ["twse_note:除息"]

    missing_rows = [r for r in rows if r["trade_date"] == "2026-12-02"]
    assert all(r["value"] is None for r in missing_rows)
    assert all(json.loads(r["quality_flags_json"]) == ["missing_source_value"] for r in missing_rows)


def test_build_raw_observation_rows_tpex_source_fields_and_validation():
    days = [{"trade_date": "2026-12-01", "open": 618.0, "high": 618.0, "low": 584.0, "close": 618.0, "note": ""}]
    rows = price_backfill.build_raw_observation_rows("6488", "tpex", days, data_version="dv1", fetched_at=FETCHED_AT)
    assert {r["source_field"] for r in rows} == {"開盤", "最高", "最低", "收盤"}
    assert all(r["source"] == "tpex" and r["basis"] == "raw" for r in rows)
    with pytest.raises(ValueError):
        price_backfill.build_raw_observation_rows("6488", "yahoo", days, data_version="dv1", fetched_at=FETCHED_AT)
    with pytest.raises(ValueError):
        price_backfill.build_raw_observation_rows("64", "tpex", days, data_version="dv1", fetched_at=FETCHED_AT)
    with pytest.raises(ValueError):
        price_backfill.build_raw_observation_rows("6488", "tpex", days, data_version="", fetched_at=FETCHED_AT)
    with pytest.raises(ValueError):
        price_backfill.build_raw_observation_rows("6488", "tpex", days, data_version="dv1", fetched_at="2026-12-27T17:00:00")


def test_build_adjusted_observation_rows_uses_adj_close_ratio():
    days = [
        yahoo_day("2026-12-09", 2110.0, adj_close=2100.0, open_=2120.0, high=2130.0, low=2090.0),
        yahoo_day("2026-12-10", 2110.0, adj_close=2110.0),
    ]
    rows = price_backfill.build_adjusted_observation_rows("2330", days, data_version="dv1", fetched_at=FETCHED_AT)
    assert len(rows) == 8
    assert all(r["basis"] == "adjusted" and r["source"] == "yahoo" for r in rows)
    assert all(r["adjustment_method"] == ADJUSTMENT_YAHOO_ADJ_CLOSE_RATIO for r in rows)
    assert all(r["available_at"] is None for r in rows)
    day1 = {r["field"]: r for r in rows if r["trade_date"] == "2026-12-09"}
    factor = 2100.0 / 2110.0
    assert day1["close"]["value"] == pytest.approx(2100.0)
    assert day1["close"]["source_field"] == "Adj Close"
    assert day1["open"]["value"] == pytest.approx(2120.0 * factor)
    assert day1["high"]["value"] == pytest.approx(2130.0 * factor)
    assert day1["low"]["value"] == pytest.approx(2090.0 * factor)
    assert day1["open"]["source_field"] == "Open*Adj Close/Close"
    flags1 = json.loads(day1["close"]["quality_flags_json"])
    assert "adjusted_not_point_in_time" in flags1
    assert "adjusted_for_subsequent_corporate_actions" in flags1

    day2 = {r["field"]: r for r in rows if r["trade_date"] == "2026-12-10"}
    flags2 = json.loads(day2["close"]["quality_flags_json"])
    assert "adjusted_not_point_in_time" in flags2
    assert "adjusted_for_subsequent_corporate_actions" not in flags2  # adj == close on this date
    assert day2["close"]["value"] == pytest.approx(2110.0)


def test_build_adjusted_observation_rows_missing_adj_close_stays_null():
    days = [{"trade_date": "2026-12-01", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0,
             "adj_close": None, "dividends": None, "stock_splits": None}]
    rows = price_backfill.build_adjusted_observation_rows("2330", days, data_version="dv1", fetched_at=FETCHED_AT)
    assert len(rows) == 4
    assert all(r["value"] is None for r in rows)  # NULL, never 0
    flags = json.loads(rows[0]["quality_flags_json"])
    assert "missing_adj_close" in flags and "missing_source_value" in flags
    assert "adjusted_not_point_in_time" in flags
    with pytest.raises(ValueError):
        price_backfill.build_adjusted_observation_rows("2330", days, data_version="dv1", fetched_at=FETCHED_AT, source="twse")


# ===========================================================================
# Prices: fetch helpers and routing
# ===========================================================================


def test_fetch_raw_days_twse_merges_months_filters_and_dedupes():
    def handler(url, params):
        assert url == price_backfill.TWSE_STOCK_DAY_URL
        if params["date"] == "20261101":
            return twse_payload([twse_row("115/11/02", "1", "1", "1", "1"), twse_row("115/11/30", "2", "2", "2", "2")])
        return twse_payload([twse_row("115/12/01", "3", "3", "3", "3")])

    session = FakeSession(handler)
    days, errors, notes = price_backfill.fetch_raw_days(
        "2330", "TWSE", "2026-11-03", "2026-12-01", session=session, sleep_sec=0
    )
    assert errors == [] and notes == []
    assert [d["trade_date"] for d in days] == ["2026-11-30", "2026-12-01"]
    assert [p["date"] for _, p in session.calls] == ["20261101", "20261201"]


def test_fetch_raw_days_twse_hard_failure_returns_no_days():
    def handler(url, params):
        if params["date"] == "20261101":
            return twse_payload([twse_row("115/11/02", "1", "1", "1", "1")])
        return RuntimeError("timeout")

    days, errors, notes = price_backfill.fetch_raw_days(
        "2330", "TWSE", "2026-11-01", "2026-12-01", session=FakeSession(handler), sleep_sec=0
    )
    assert days == []  # all-or-nothing: no partial rows on a hard failure
    assert len(errors) == 1 and "2026-12" in errors[0]


def test_fetch_raw_days_no_data_month_is_noted_not_an_error():
    def handler(url, params):
        if params["date"] == "20261101":
            return {"stat": "很抱歉，沒有符合條件的資料!", "total": 0}
        return twse_payload([twse_row("115/12/01", "3", "3", "3", "3")])

    days, errors, notes = price_backfill.fetch_raw_days(
        "2330", "TWSE", "2026-11-01", "2026-12-01", session=FakeSession(handler), sleep_sec=0
    )
    assert errors == []
    assert [d["trade_date"] for d in days] == ["2026-12-01"]
    assert any("no data" in n for n in notes)


def test_fetch_raw_days_tpex_and_market_validation():
    session = FakeSession(lambda url, params: tpex_payload([tpex_row("115/12/01", "618", "618", "584", "618")]))
    days, errors, _ = price_backfill.fetch_raw_days(
        "6488", "TPEX", "2026-12-01", "2026-12-31", session=session, sleep_sec=0
    )
    assert errors == [] and days[0]["close"] == pytest.approx(618.0)
    assert session.calls[0][0] == price_backfill.TPEX_TRADING_STOCK_URL
    assert session.calls[0][1] == {"code": "6488", "date": "2026/12/01", "response": "json"}
    with pytest.raises(ValueError):
        price_backfill.fetch_raw_days("6488", "OTC", "2026-12-01", "2026-12-31", session=session, sleep_sec=0)


def test_fetch_adjusted_days_uses_market_suffix_and_falls_back_only_on_no_data():
    seen = []

    def fetcher(symbol, start, end):
        seen.append(symbol)
        if symbol.endswith(".TWO"):
            return [yahoo_day("2026-12-01", 618.0)]
        return []

    days, errors, notes, symbol = price_backfill.fetch_adjusted_days(
        "6488", None, "2026-12-01", "2026-12-31", yahoo_fetcher=fetcher
    )
    assert errors == []
    assert seen == ["6488.TW", "6488.TWO"]
    assert symbol == "6488.TWO"
    assert days[0]["close"] == 618.0

    seen.clear()
    days, errors, notes, symbol = price_backfill.fetch_adjusted_days(
        "2330", "TWSE", "2026-12-01", "2026-12-31",
        yahoo_fetcher=lambda s, a, b: [yahoo_day("2026-12-01", 2145.0)],
    )
    assert seen == []  # known market -> direct symbol, no probing
    assert symbol == "2330.TW"

    # A hard error on .TW does not fall back to .TWO.
    def boom(symbol, start, end):
        raise PriceSourceError(f"yahoo {symbol}: missing columns")

    days, errors, notes, symbol = price_backfill.fetch_adjusted_days(
        "2330", None, "2026-12-01", "2026-12-31", yahoo_fetcher=boom
    )
    assert days == [] and len(errors) == 1 and symbol == "2330.TW"


# ===========================================================================
# Prices: backfill_prices orchestration
# ===========================================================================


def _patch_sources(monkeypatch, *, twse=None, tpex=None, yahoo=None):
    """Patch the module-level fetch functions used by backfill_prices."""
    if twse is not None:
        monkeypatch.setattr(price_backfill, "fetch_twse_stock_month", twse)
    if tpex is not None:
        monkeypatch.setattr(price_backfill, "fetch_tpex_stock_month", tpex)
    if yahoo is not None:
        monkeypatch.setattr(price_backfill, "fetch_yahoo_history", yahoo)


def _twse_fetch_factory(rows_by_ticker_date):
    """Return a fake fetch_twse_stock_month using payloads keyed by (ticker, YYYYMM)."""
    def fake(session, ticker, year, month, *, timeout_sec=30):
        key = (ticker, f"{year:04d}{month:02d}")
        value = rows_by_ticker_date.get(key)
        if value is None:
            return {"stat": "很抱歉，沒有符合條件的資料!", "total": 0}
        if isinstance(value, Exception):
            raise value
        return value
    return fake


DEC_DATES = ["2026-12-01", "2026-12-02", "2026-12-03"]


def _dec_twse_payload():
    return twse_payload([
        twse_row("115/12/01", "2,270.00", "2,335.00", "2,265.00", "2,280.00"),
        twse_row("115/12/02", "2,290.00", "2,350.00", "2,280.00", "2,310.00"),
        twse_row("115/12/03", "--", "--", "--", "--", note="停止交易"),
    ])


def _yahoo_fetcher_factory(days_by_symbol):
    def fake(symbol, start, end):
        value = days_by_symbol.get(symbol)
        if value is None:
            raise NoDataForPeriod(f"yahoo {symbol}: no rows returned")
        if isinstance(value, Exception):
            raise value
        return value
    return fake


def test_backfill_prices_writes_raw_and_adjusted_observations(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    make_db(db, universe={"2330": "TWSE"}, trade_dates=DEC_DATES)
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({("2330", "202612"): _dec_twse_payload()}),
        tpex=lambda *a, **k: (_ for _ in ()).throw(AssertionError("TPEx must not be called for a TWSE ticker")),
        yahoo=_yahoo_fetcher_factory({
            "2330.TW": [
                yahoo_day("2026-12-01", 2280.0, adj_close=2270.0, open_=2270.0, high=2335.0, low=2265.0),
                yahoo_day("2026-12-02", 2310.0, adj_close=2300.0, open_=2290.0, high=2350.0, low=2280.0),
                yahoo_day("2026-12-03", 2310.0, adj_close=2300.0, open_=2290.0, high=2350.0, low=2280.0),
            ]
        }),
    )
    report = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    for key in PRICES_KEYS:
        assert key in report
    assert report["ok"] is True and report["status"] == "OK"
    assert report["mode"] == "prices" and report["dry_run"] is False
    assert report["rows_fetched"] == 24 and report["rows_written"] == 24
    assert report["by_basis"]["raw"] == {"rows_fetched": 12, "rows_written": 12}
    assert report["by_basis"]["adjusted"] == {"rows_fetched": 12, "rows_written": 12}
    assert report["by_ticker"]["2330"]["market"] == "TWSE"
    units = report["by_ticker"]["2330"]["units"]
    assert set(units) == {"twse", "yahoo"}
    assert units["twse"]["date_range"] == {"start": "2026-12-01", "end": "2026-12-03"}
    assert units["twse"]["missing_dates"] == []
    assert units["yahoo"]["symbol"] == "2330.TW"

    repo = MarketRepository(db)
    obs = repo.load_price_observations(ticker="2330")
    assert len(obs) == 24
    assert set(obs["basis"]) == {"raw", "adjusted"}
    raw = obs[obs["basis"] == "raw"]
    adj = obs[obs["basis"] == "adjusted"]
    assert set(raw["source"]) == {"twse"} and set(adj["source"]) == {"yahoo"}
    assert set(raw["adjustment_method"]) == {"none"}
    assert set(adj["adjustment_method"]) == {"yahoo_adj_close_ratio"}
    assert set(obs["data_version"]) == {"dv1"}
    assert set(obs["fetched_at"]) == {FETCHED_AT}
    assert obs["available_at"].isna().all()

    # Missing TWSE fields on 2026-12-03 stay NULL (never 0) and are flagged.
    raw_1203 = raw[raw["trade_date"] == "2026-12-03"]
    assert len(raw_1203) == 4 and raw_1203["value"].isna().all()
    flags = json.loads(raw_1203.iloc[0]["quality_flags_json"])
    assert "missing_source_value" in flags and "twse_note:停止交易" in flags
    # Adjusted values use Yahoo Adj Close and the derived ratio.
    adj_1201 = adj[adj["trade_date"] == "2026-12-01"].set_index("field")
    assert adj_1201.loc["close", "value"] == pytest.approx(2270.0)
    assert adj_1201.loc["open", "value"] == pytest.approx(2270.0 * (2270.0 / 2280.0))
    assert adj_1201.loc["close", "source_field"] == "Adj Close"
    # Raw values are the unadjusted TWSE prices (not adjusted).
    raw_1201 = raw[raw["trade_date"] == "2026-12-01"].set_index("field")
    assert raw_1201.loc["close", "value"] == pytest.approx(2280.0)


def test_backfill_prices_does_not_write_zero_for_missing_and_never_falls_back_to_daily_prices(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    make_db(db, universe={"2330": "TWSE"}, trade_dates=DEC_DATES)
    before_prices = sqlite_rows(db, "SELECT * FROM daily_prices ORDER BY trade_date")
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({("2330", "202612"): _dec_twse_payload()}),
        yahoo=_yahoo_fetcher_factory({"2330.TW": [yahoo_day("2026-12-01", 2280.0)]}),
    )
    report = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        sources=["raw"], data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert report["ok"] is True
    zero_rows = sqlite_rows(db, "SELECT COUNT(*) FROM price_observations WHERE value = 0")[0][0]
    assert zero_rows == 0
    null_rows = sqlite_rows(db, "SELECT COUNT(*) FROM price_observations WHERE value IS NULL")[0][0]
    assert null_rows == 4
    # daily_prices is untouched (no fallback values were read into price_observations).
    assert sqlite_rows(db, "SELECT * FROM daily_prices ORDER BY trade_date") == before_prices
    raw_closes = sqlite_rows(
        db, "SELECT trade_date, value FROM price_observations WHERE field = 'close' AND trade_date = '2026-12-03'"
    )
    assert raw_closes == [("2026-12-03", None)]


def test_backfill_prices_source_failure_writes_nothing_and_reports_errors(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    make_db(db, universe={"2330": "TWSE"}, trade_dates=DEC_DATES)
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({("2330", "202612"): RuntimeError("timeout")}),
        yahoo=_yahoo_fetcher_factory({"2330.TW": [yahoo_day(d, 2280.0) for d in DEC_DATES]}),
    )
    report = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert report["ok"] is False and report["status"] == "PARTIAL"
    assert report["by_ticker"]["2330"]["units"]["twse"]["status"] == "FAILED"
    assert report["by_ticker"]["2330"]["units"]["twse"]["rows_written"] == 0
    assert report["by_ticker"]["2330"]["units"]["yahoo"]["status"] == "OK"
    assert report["rows_written"] == 12  # only the adjusted rows
    assert any(e.startswith("2330/twse:") for e in report["errors"])
    obs = MarketRepository(db).load_price_observations(ticker="2330")
    assert set(obs["basis"]) == {"adjusted"}  # no raw rows written on failure
    assert set(obs["source"]) == {"yahoo"}


def test_backfill_prices_adjusted_failure_keeps_raw_and_all_failure_writes_nothing(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    make_db(db, universe={"2330": "TWSE"}, trade_dates=DEC_DATES)
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({("2330", "202612"): _dec_twse_payload()}),
        yahoo=_yahoo_fetcher_factory({"2330.TW": PriceSourceError("yahoo 2330.TW: missing columns ['Adj Close']")}),
    )
    report = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert report["ok"] is False and report["status"] == "PARTIAL"
    assert report["by_ticker"]["2330"]["units"]["yahoo"]["status"] == "FAILED"
    assert report["rows_written"] == 12
    obs = MarketRepository(db).load_price_observations(ticker="2330")
    assert set(obs["basis"]) == {"raw"}

    # Every source fails -> nothing is written at all.
    db2 = tmp_path / "prices2.sqlite"
    make_db(db2, universe={"2330": "TWSE"}, trade_dates=DEC_DATES)
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({("2330", "202612"): RuntimeError("timeout")}),
        yahoo=_yahoo_fetcher_factory({"2330.TW": PriceSourceError("yahoo 2330.TW: boom")}),
    )
    report2 = price_backfill.backfill_prices(
        db2, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert report2["ok"] is False and report2["status"] == "FAILED"
    assert report2["rows_fetched"] == 0 and report2["rows_written"] == 0
    assert sqlite_rows(db2, "SELECT COUNT(*) FROM price_observations") == [(0,)]
    assert sqlite_rows(db2, "SELECT COUNT(*) FROM daily_prices") == [(3,)]


def test_backfill_prices_is_idempotent_for_same_data_version(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    make_db(db, universe={"2330": "TWSE"}, trade_dates=DEC_DATES)
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({("2330", "202612"): _dec_twse_payload()}),
        yahoo=_yahoo_fetcher_factory({"2330.TW": [yahoo_day(d, 2280.0) for d in DEC_DATES]}),
    )
    r1 = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    r2 = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        data_version="dv1", fetched_at="2026-12-27T18:00:00+08:00", sleep_sec=0,
    )
    assert r1["rows_written"] == r2["rows_written"] == 24
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations") == [(24,)]
    repo = MarketRepository(db)
    obs = repo.load_price_observations(ticker="2330", data_version="dv1")
    assert len(obs) == 24
    assert set(obs["fetched_at"]) == {"2026-12-27T18:00:00+08:00"}

    # A new data_version is stored separately (same primary key includes data_version).
    r3 = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        data_version="dv2", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert r3["rows_written"] == 24
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations") == [(48,)]


def test_backfill_prices_dry_run_writes_nothing(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    make_db(db, universe={"2330": "TWSE"}, trade_dates=DEC_DATES)
    before = sha256(db)
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({("2330", "202612"): _dec_twse_payload()}),
        yahoo=_yahoo_fetcher_factory({"2330.TW": [yahoo_day(d, 2280.0) for d in DEC_DATES]}),
    )
    report = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        data_version="dv1", fetched_at=FETCHED_AT, dry_run=True, sleep_sec=0,
    )
    assert report["ok"] is True and report["dry_run"] is True
    assert report["rows_fetched"] == 24 and report["rows_written"] == 0
    assert report["by_basis"]["raw"]["rows_written"] == 0
    assert sha256(db) == before
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations") == [(0,)]


def test_backfill_prices_routes_tpex_ticker_to_tpex(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    make_db(db, universe={"6488": "TPEx"}, trade_dates=DEC_DATES)
    tpex_calls = []

    def fake_tpex(session, ticker, year, month, *, timeout_sec=30):
        tpex_calls.append((ticker, year, month))
        return tpex_payload([
            tpex_row("115/12/01", "618.00", "618.00", "584.00", "618.00"),
            tpex_row("115/12/02", "641.00", "642.00", "560.00", "565.00"),
            tpex_row("115/12/03", "570.00", "608.00", "570.00", "602.00"),
        ])

    _patch_sources(
        monkeypatch,
        twse=lambda *a, **k: (_ for _ in ()).throw(AssertionError("TWSE must not be called for a TPEx ticker")),
        tpex=fake_tpex,
        yahoo=_yahoo_fetcher_factory({"6488.TWO": [yahoo_day(d, 600.0) for d in DEC_DATES]}),
    )
    report = price_backfill.backfill_prices(
        db, ["6488"], start_date="2026-12-01", end_date="2026-12-03",
        data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert report["ok"] is True
    assert tpex_calls == [("6488", 2026, 12)]
    units = report["by_ticker"]["6488"]["units"]
    assert set(units) == {"tpex", "yahoo"}
    assert units["tpex"]["source"] == "tpex" and units["tpex"]["market"] == "TPEX"
    assert units["yahoo"]["symbol"] == "6488.TWO"
    obs = MarketRepository(db).load_price_observations(ticker="6488", basis="raw")
    assert set(obs["source"]) == {"tpex"}
    assert set(obs["source_field"]) == {"開盤", "最高", "最低", "收盤"}


def test_backfill_prices_writes_tpex_raw_rows_with_asterisk_dates(tmp_path, monkeypatch):
    # TASK-20261229-002: a TPEx month with trailing '*' dates must backfill raw rows
    # exactly like a plain month (same report fields, data_version, no extra flags).
    db = tmp_path / "prices.sqlite"
    dates = ["2025-12-22", "2025-12-23", "2025-12-24"]
    make_db(db, universe={"6620": "TPEx"}, trade_dates=dates)
    before_prices = sqlite_rows(db, "SELECT * FROM daily_prices ORDER BY trade_date")
    tpex_calls = []

    def fake_tpex(session, ticker, year, month, *, timeout_sec=30):
        tpex_calls.append((ticker, year, month))
        return tpex_payload([
            tpex_row("114/12/22", "120.00", "121.00", "119.00", "120.50"),
            tpex_row("114/12/23*", "120.50", "123.00", "120.00", "122.00"),
            tpex_row("114/12/24*", "122.00", "124.00", "121.00", "123.50"),
        ])

    _patch_sources(
        monkeypatch,
        twse=lambda *a, **k: (_ for _ in ()).throw(AssertionError("TWSE must not be called for a TPEx ticker")),
        tpex=fake_tpex,
        yahoo=lambda *a, **k: (_ for _ in ()).throw(AssertionError("Yahoo must not be called for --sources raw")),
    )
    report = price_backfill.backfill_prices(
        db, ["6620"], start_date="2025-12-22", end_date="2025-12-24",
        sources=["raw"], data_version="backfill-20261227", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    for key in PRICES_KEYS:
        assert key in report
    assert report["ok"] is True and report["status"] == "OK"
    assert report["mode"] == "prices" and report["dry_run"] is False
    assert report["data_version"] == "backfill-20261227"
    assert report["tickers"] == ["6620"] and report["sources"] == ["raw"]
    assert report["rows_fetched"] == 12 and report["rows_written"] == 12
    assert report["by_basis"] == {"raw": {"rows_fetched": 12, "rows_written": 12}}
    assert report["errors"] == []
    assert tpex_calls == [("6620", 2025, 12)]
    unit = report["by_ticker"]["6620"]["units"]["tpex"]
    assert unit["status"] == "OK" and unit["source"] == "tpex" and unit["market"] == "TPEX"
    assert unit["rows_fetched"] == 12 and unit["rows_written"] == 12
    assert unit["date_range"] == {"start": "2025-12-22", "end": "2025-12-24"}
    assert unit["missing_dates"] == []
    assert unit["errors"] == []

    obs = MarketRepository(db).load_price_observations(ticker="6620", basis="raw")
    assert len(obs) == 12
    assert sorted(obs["trade_date"].unique()) == dates
    assert set(obs["source"]) == {"tpex"}
    assert set(obs["source_field"]) == {"開盤", "最高", "最低", "收盤"}
    assert set(obs["adjustment_method"]) == {"none"}
    assert set(obs["data_version"]) == {"backfill-20261227"}
    assert obs["available_at"].isna().all()
    # The '*' is stripped for date parsing only: it leaks into no value or flag.
    assert not obs["quality_flags_json"].str.contains(r"\*").any()
    close_1223 = obs[(obs["trade_date"] == "2025-12-23") & (obs["field"] == "close")].iloc[0]
    assert close_1223["value"] == pytest.approx(122.0)
    assert json.loads(close_1223["quality_flags_json"]) == []
    assert sqlite_rows(db, "SELECT * FROM daily_prices ORDER BY trade_date") == before_prices


def test_backfill_prices_unknown_market_probes_twse_then_tpex(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    make_db(db)  # no universe_stocks rows -> market unknown
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({}),  # TWSE reports no data for 6488
        tpex=lambda session, ticker, year, month, *, timeout_sec=30: tpex_payload(
            [tpex_row("115/12/01", "618", "618", "584", "618")]
        ),
    )
    report = price_backfill.backfill_prices(
        db, ["6488"], start_date="2026-12-01", end_date="2026-12-01",
        sources=["raw"], data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert report["ok"] is True
    unit = report["by_ticker"]["6488"]["units"]["tpex"]
    assert unit["market"] == "TPEX" and unit["source"] == "tpex"
    assert report["by_ticker"]["6488"]["market"] is None  # DB had no universe row
    obs = MarketRepository(db).load_price_observations(ticker="6488")
    assert set(obs["source"]) == {"tpex"}


def test_backfill_prices_reports_missing_dates_without_fabricating_rows(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    make_db(db, universe={"2330": "TWSE"}, trade_dates=DEC_DATES)
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({("2330", "202612"): twse_payload([
            twse_row("115/12/01", "1", "1", "1", "1"),
            twse_row("115/12/02", "2", "2", "2", "2"),
            # 2026-12-03 is in daily_prices but missing from the source response
        ])}),
    )
    report = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        sources=["raw"], data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert report["ok"] is True
    unit = report["by_ticker"]["2330"]["units"]["twse"]
    assert unit["missing_dates"] == ["2026-12-03"]
    assert any("missing_dates" in note for note in unit["notes"])
    obs = MarketRepository(db).load_price_observations(ticker="2330")
    assert sorted(obs["trade_date"].unique()) == ["2026-12-01", "2026-12-02"]
    assert len(obs) == 8  # 2 days x 4 fields; no fabricated row for 2026-12-03


def test_backfill_prices_lookback_trading_days_uses_distinct_daily_prices_dates(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    dates = ["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]
    make_db(db, universe={"2330": "TWSE"}, trade_dates=dates)
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({("2330", "202611"): twse_payload([twse_row("115/11/30", "1", "1", "1", "1")]),
                                   ("2330", "202612"): _dec_twse_payload()}),
    )
    report = price_backfill.backfill_prices(
        db, ["2330"], lookback_trading_days=3, sources=["raw"],
        data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    # end defaults to the latest daily_prices trade_date; 3 most recent distinct dates inclusive of end.
    assert report["end"] == "2026-12-03"
    assert report["start"] == "2026-12-01"
    assert report["ok"] is True
    assert report["by_ticker"]["2330"]["units"]["twse"]["date_range"] == {"start": "2026-12-01", "end": "2026-12-03"}

    # Insufficient trading dates -> honest error, nothing written, no fetch.
    called = []
    _patch_sources(monkeypatch, twse=lambda *a, **k: called.append(1))
    report2 = price_backfill.backfill_prices(
        db, ["2330"], lookback_trading_days=10, sources=["raw"],
        data_version="dv2", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert report2["ok"] is False and report2["status"] == "FAILED"
    assert any("insufficient_trading_dates" in e for e in report2["errors"])
    assert called == []
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations WHERE data_version = 'dv2'") == [(0,)]


def test_backfill_prices_missing_db_in_write_mode_reports_error_without_fetch(tmp_path, monkeypatch):
    called = []
    _patch_sources(monkeypatch, twse=lambda *a, **k: called.append(1), yahoo=lambda *a, **k: called.append(1))
    missing = tmp_path / "missing.sqlite"
    report = price_backfill.backfill_prices(
        missing, ["2330"], start_date="2026-12-01", end_date="2026-12-03",
        data_version="dv1", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert report["ok"] is False and report["status"] == "FAILED"
    assert any("db_missing" in e for e in report["errors"])
    assert called == []
    assert not missing.exists()


def test_backfill_prices_rejects_bad_parameters(tmp_path):
    db = tmp_path / "prices.sqlite"
    make_db(db)
    with pytest.raises(ValueError):
        price_backfill.backfill_prices(db, ["2330"])  # neither start nor lookback
    with pytest.raises(ValueError):
        price_backfill.backfill_prices(db, ["2330"], start_date="2026-12-01", lookback_trading_days=5)
    with pytest.raises(ValueError):
        price_backfill.backfill_prices(db, ["2330"], start_date="2026-12-03", end_date="2026-12-01")
    with pytest.raises(ValueError):
        price_backfill.backfill_prices(db, ["2330"], start_date="2026-12-01", end_date="2026-12-03", lookback_trading_days=0)
    with pytest.raises(ValueError):
        price_backfill.backfill_prices(db, [], start_date="2026-12-01", end_date="2026-12-03")
    with pytest.raises(ValueError):
        price_backfill.backfill_prices(db, ["23"], start_date="2026-12-01", end_date="2026-12-03")
    with pytest.raises(ValueError):
        price_backfill.backfill_prices(db, ["2330"], start_date="2026-12-01", end_date="2026-12-03", sources=["raw", "bogus"])
    with pytest.raises(ValueError):
        price_backfill.backfill_prices(db, ["2330"], start_date="2026-12-01", end_date="2026-12-03", fetched_at="2026-12-27T17:00:00")
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations") == [(0,)]


def test_parse_ticker_list_and_sources_arg_validation():
    assert price_backfill.parse_ticker_list("2330, 2317,2881,2330") == ["2330", "2317", "2881"]
    for bad in ("", "  ", "2330,", "ABC", "23301", "2330;DROP", None):
        with pytest.raises(ValueError):
            price_backfill.parse_ticker_list(bad)
    assert price_backfill.parse_sources_arg("raw") == ["raw"]
    assert price_backfill.parse_sources_arg("adjusted") == ["adjusted"]
    assert price_backfill.parse_sources_arg("raw,adjusted") == ["raw", "adjusted"]
    assert price_backfill.parse_sources_arg("all") == ["raw", "adjusted"]
    assert price_backfill.parse_sources_arg("RAW, raw") == ["raw"]
    for bad in ("", "raw,", "twse", "raw,bogus", None):
        with pytest.raises(ValueError):
            price_backfill.parse_sources_arg(bad)


def test_backfill_prices_source_subset_raw_only_and_adjusted_only(tmp_path, monkeypatch):
    db = tmp_path / "prices.sqlite"
    make_db(db, universe={"2330": "TWSE"}, trade_dates=DEC_DATES)
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory({("2330", "202612"): _dec_twse_payload()}),
        yahoo=_yahoo_fetcher_factory({"2330.TW": [yahoo_day(d, 2280.0) for d in DEC_DATES]}),
    )
    r_raw = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03", sources=["raw"],
        data_version="dv-raw", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert r_raw["ok"] is True and set(r_raw["by_ticker"]["2330"]["units"]) == {"twse"}
    r_adj = price_backfill.backfill_prices(
        db, ["2330"], start_date="2026-12-01", end_date="2026-12-03", sources=["adjusted"],
        data_version="dv-adj", fetched_at=FETCHED_AT, sleep_sec=0,
    )
    assert r_adj["ok"] is True and set(r_adj["by_ticker"]["2330"]["units"]) == {"yahoo"}
    obs = MarketRepository(db).load_price_observations(ticker="2330")
    assert set(zip(obs["basis"], obs["source"])) == {("raw", "twse"), ("adjusted", "yahoo")}


# ===========================================================================
# CLI: scripts/backfill_p2_data.py
# ===========================================================================


def _cli_env(tmp_path, monkeypatch, *, twse_rows=None, yahoo_days=None, mfi=None):
    db = tmp_path / "cli.sqlite"
    make_db(db, universe={"2330": "TWSE", "2317": "TWSE", "2881": "TWSE"}, trade_dates=DEC_DATES)
    if mfi is not None:
        _patch_mfi94u(monkeypatch, mfi)
    _patch_sources(
        monkeypatch,
        twse=_twse_fetch_factory(twse_rows if twse_rows is not None else {("2330", "202612"): _dec_twse_payload()}),
        tpex=lambda *a, **k: (_ for _ in ()).throw(AssertionError("unexpected TPEx call")),
        yahoo=_yahoo_fetcher_factory(yahoo_days if yahoo_days is not None else {
            "2330.TW": [yahoo_day(d, 2280.0, adj_close=2270.0) for d in DEC_DATES]
        }),
    )
    return db


def test_benchmark_cli_report_fields_stdout_equals_report_out(tmp_path, monkeypatch, capsys, cli):
    db = tmp_path / "bench.sqlite"
    make_db(db)
    _patch_mfi94u(monkeypatch, {"202612": mfi94u_payload([["115/12/01", "96,064.46"], ["115/12/02", "95,398.35"]])})
    out = tmp_path / "reports" / "bench_report.json"
    code = cli.main([
        "benchmark", "--db", str(db), "--start", "2026-12-01", "--end", "2026-12-31",
        "--data-version", "dv-cli", "--sleep-sec", "0", "--report-out", str(out),
    ])
    captured = capsys.readouterr()
    assert code == 0
    report = json.loads(captured.out)
    assert out.read_text(encoding="utf-8") == captured.out
    assert report["report_out"] == str(out)
    assert report["ok"] is True and report["mode"] == "benchmark"
    for key in BENCHMARK_KEYS:
        assert key in report
    assert report["rows_fetched"] == 2 and report["rows_written"] == 2
    assert report["series_id"] == "TAIEX_TOTAL_RETURN"
    assert report["source"] == "twse_taiex_total_return"
    assert report["data_version"] == "dv-cli"
    assert report["date_range"] == {"start": "2026-12-01", "end": "2026-12-02"}
    assert report["errors"] == [] and report["dry_run"] is False
    obs = MarketRepository(db).load_benchmark_series("TAIEX_TOTAL_RETURN")
    assert len(obs) == 2


def test_benchmark_cli_dry_run_and_twii_rejection(tmp_path, monkeypatch, capsys, cli):
    db = tmp_path / "bench.sqlite"
    make_db(db)
    _patch_mfi94u(monkeypatch, {"202612": mfi94u_payload([["115/12/01", "96,064.46"]])})
    code = cli.main([
        "benchmark", "--db", str(db), "--start", "2026-12-01", "--end", "2026-12-31",
        "--dry-run", "--sleep-sec", "0",
    ])
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and report["dry_run"] is True and report["rows_written"] == 0
    assert sqlite_rows(db, "SELECT COUNT(*) FROM benchmark_series") == [(0,)]

    for forbidden in ("^TWII", "TWII"):
        with pytest.raises(SystemExit) as exc:
            cli.main(["benchmark", "--db", str(db), "--series-id", forbidden, "--dry-run"])
        assert exc.value.code == 2
    capsys.readouterr()
    assert sqlite_rows(db, "SELECT COUNT(*) FROM benchmark_series") == [(0,)]

    # Bad dates / start before 2003 are usage errors (exit 2).
    with pytest.raises(SystemExit) as exc:
        cli.main(["benchmark", "--db", str(db), "--start", "2002-12-01", "--dry-run"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["benchmark", "--db", str(db), "--start", "2026-13-01", "--dry-run"])
    assert exc.value.code == 2


def test_benchmark_cli_source_failure_exit_1_and_missing_db_exit_1(tmp_path, monkeypatch, capsys, cli):
    db = tmp_path / "bench.sqlite"
    make_db(db)
    _patch_mfi94u(monkeypatch, {"202612": RuntimeError("connection reset")})
    code = cli.main([
        "benchmark", "--db", str(db), "--start", "2026-12-01", "--end", "2026-12-31", "--sleep-sec", "0",
    ])
    report = json.loads(capsys.readouterr().out)
    assert code == 1 and report["ok"] is False and report["status"] == "FAILED"
    assert report["rows_written"] == 0 and report["errors"]
    assert sqlite_rows(db, "SELECT COUNT(*) FROM benchmark_series") == [(0,)]

    code2 = cli.main([
        "benchmark", "--db", str(tmp_path / "missing.sqlite"), "--start", "2026-12-01", "--end", "2026-12-31",
        "--sleep-sec", "0",
    ])
    report2 = json.loads(capsys.readouterr().out)
    assert code2 == 1 and any("db_missing" in e for e in report2["errors"])


def test_prices_cli_end_to_end_writes_observations_and_report(tmp_path, monkeypatch, capsys, cli):
    db = _cli_env(tmp_path, monkeypatch)
    out = tmp_path / "reports" / "prices_report.json"
    code = cli.main([
        "prices", "--db", str(db), "--tickers", "2330", "--start", "2026-12-01", "--end", "2026-12-03",
        "--sources", "raw,adjusted", "--data-version", "dv-cli", "--sleep-sec", "0", "--report-out", str(out),
    ])
    captured = capsys.readouterr()
    assert code == 0
    report = json.loads(captured.out)
    assert out.read_text(encoding="utf-8") == captured.out
    for key in PRICES_KEYS:
        assert key in report
    assert report["ok"] is True and report["mode"] == "prices"
    assert report["rows_fetched"] == 24 and report["rows_written"] == 24
    assert report["data_version"] == "dv-cli"
    assert report["report_out"] == str(out)
    assert report["errors"] == []
    obs = MarketRepository(db).load_price_observations(ticker="2330")
    assert len(obs) == 24
    assert set(obs["basis"]) == {"raw", "adjusted"}


def test_prices_cli_dry_run_writes_nothing(tmp_path, monkeypatch, capsys, cli):
    db = _cli_env(tmp_path, monkeypatch)
    before = sha256(db)
    code = cli.main([
        "prices", "--db", str(db), "--tickers", "2330", "--start", "2026-12-01", "--end", "2026-12-03",
        "--dry-run", "--sleep-sec", "0",
    ])
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and report["dry_run"] is True
    assert report["rows_fetched"] == 24 and report["rows_written"] == 0
    assert sha256(db) == before
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations") == [(0,)]


def test_prices_cli_source_failure_exit_1(tmp_path, monkeypatch, capsys, cli):
    db = _cli_env(
        tmp_path, monkeypatch,
        twse_rows={("2330", "202612"): RuntimeError("timeout")},
    )
    code = cli.main([
        "prices", "--db", str(db), "--tickers", "2330", "--start", "2026-12-01", "--end", "2026-12-03",
        "--sources", "raw", "--sleep-sec", "0",
    ])
    report = json.loads(capsys.readouterr().out)
    assert code == 1 and report["ok"] is False and report["status"] == "FAILED"
    assert report["rows_written"] == 0
    assert any(e.startswith("2330/twse:") for e in report["errors"])
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations") == [(0,)]


def test_parse_tickers_file_skips_comments_blank_lines_and_dedupes(tmp_path, cli):
    path = tmp_path / "batch-01.txt"
    path.write_text(
        "# batch 01\n"
        "\n"
        "2330\n"
        "  2317  # inline comment\n"
        "2881\n"
        "2330\n"
        "   \n"
        "# trailing comment\n",
        encoding="utf-8",
    )
    assert cli.parse_tickers_file(str(path)) == ["2330", "2317", "2881"]


def test_parse_tickers_file_errors_are_clear(tmp_path, cli):
    missing = tmp_path / "missing.txt"
    with pytest.raises(ValueError, match="cannot read file"):
        cli.parse_tickers_file(str(missing))
    empty = tmp_path / "empty.txt"
    empty.write_text("\n# only comments\n   \n", encoding="utf-8")
    with pytest.raises(ValueError, match="no tickers found"):
        cli.parse_tickers_file(str(empty))
    bad = tmp_path / "bad.txt"
    bad.write_text("# header\n2330\n\nABC\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"line 4"):
        cli.parse_tickers_file(str(bad))
    two_per_line = tmp_path / "two.txt"
    two_per_line.write_text("2330 2317\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"line 1"):
        cli.parse_tickers_file(str(two_per_line))


def test_prices_cli_tickers_file_writes_same_as_tickers(tmp_path, monkeypatch, capsys, cli):
    db = _cli_env(tmp_path, monkeypatch)
    tickers_file = tmp_path / "batch.txt"
    tickers_file.write_text("# batch\n2330  # main\n\n", encoding="utf-8")
    out = tmp_path / "reports" / "prices_from_file.json"
    code = cli.main([
        "prices", "--db", str(db), "--tickers-file", str(tickers_file),
        "--start", "2026-12-01", "--end", "2026-12-03",
        "--sources", "raw,adjusted", "--data-version", "dv-cli", "--sleep-sec", "0", "--report-out", str(out),
    ])
    captured = capsys.readouterr()
    assert code == 0
    report = json.loads(captured.out)
    assert out.read_text(encoding="utf-8") == captured.out
    assert report["ok"] is True and report["mode"] == "prices"
    assert report["tickers"] == ["2330"]
    assert report["rows_fetched"] == 24 and report["rows_written"] == 24
    obs = MarketRepository(db).load_price_observations(ticker="2330")
    assert len(obs) == 24
    assert set(obs["basis"]) == {"raw", "adjusted"}


def test_prices_cli_tickers_file_dry_run_writes_nothing(tmp_path, monkeypatch, capsys, cli):
    db = _cli_env(tmp_path, monkeypatch)
    before = sha256(db)
    tickers_file = tmp_path / "batch.txt"
    tickers_file.write_text("2330\n", encoding="utf-8")
    code = cli.main([
        "prices", "--db", str(db), "--tickers-file", str(tickers_file),
        "--start", "2026-12-01", "--end", "2026-12-03", "--dry-run", "--sleep-sec", "0",
    ])
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and report["dry_run"] is True and report["tickers"] == ["2330"]
    assert report["rows_fetched"] == 24 and report["rows_written"] == 0
    assert sha256(db) == before
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations") == [(0,)]


def test_prices_cli_tickers_file_multiple_tickers_and_mutual_exclusion(tmp_path, monkeypatch, capsys, cli):
    db = _cli_env(
        tmp_path, monkeypatch,
        twse_rows={("2317", "202612"): _dec_twse_payload(), ("2881", "202612"): _dec_twse_payload()},
        yahoo_days={
            "2317.TW": [yahoo_day(d, 200.0) for d in DEC_DATES],
            "2881.TW": [yahoo_day(d, 80.0) for d in DEC_DATES],
        },
    )
    tickers_file = tmp_path / "batch.txt"
    tickers_file.write_text("# batch\n2317\n2881\n", encoding="utf-8")
    code = cli.main([
        "prices", "--db", str(db), "--tickers-file", str(tickers_file),
        "--start", "2026-12-01", "--end", "2026-12-03", "--sleep-sec", "0",
    ])
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and report["ok"] is True
    assert report["tickers"] == ["2317", "2881"]
    assert list(report["by_ticker"]) == ["2317", "2881"]
    assert report["rows_written"] == 48

    # --tickers and --tickers-file are mutually exclusive -> usage error (exit 2), nothing written.
    before = sqlite_rows(db, "SELECT COUNT(*) FROM price_observations")
    with pytest.raises(SystemExit) as exc:
        cli.main([
            "prices", "--db", str(db), "--tickers", "2330", "--tickers-file", str(tickers_file),
            "--start", "2026-12-01", "--end", "2026-12-03", "--sleep-sec", "0",
        ])
    assert exc.value.code == 2
    capsys.readouterr()
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations") == before


@pytest.mark.parametrize("kind", ["neither", "missing", "empty", "invalid", "both"])
def test_prices_cli_tickers_file_usage_errors_exit_2_without_writing(tmp_path, monkeypatch, capsys, cli, kind):
    db = _cli_env(tmp_path, monkeypatch)
    good = tmp_path / "good.txt"
    good.write_text("2330\n", encoding="utf-8")
    argv = ["prices", "--db", str(db), "--start", "2026-12-01", "--end", "2026-12-03", "--sleep-sec", "0"]
    if kind == "missing":
        argv += ["--tickers-file", str(tmp_path / "missing.txt")]
    elif kind == "empty":
        empty = tmp_path / "empty.txt"
        empty.write_text("# nothing\n\n", encoding="utf-8")
        argv += ["--tickers-file", str(empty)]
    elif kind == "invalid":
        bad = tmp_path / "bad.txt"
        bad.write_text("2330\nABC\n", encoding="utf-8")
        argv += ["--tickers-file", str(bad)]
    elif kind == "both":
        argv += ["--tickers", "2330", "--tickers-file", str(good)]
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2
    capsys.readouterr()
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations") == [(0,)]


def test_prices_help_lists_tickers_file(capsys, cli):
    with pytest.raises(SystemExit) as exc:
        cli.main(["prices", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--tickers-file" in out and "--tickers" in out


@pytest.mark.parametrize(
    "argv",
    [
        ["prices", "--tickers", "2330"],  # neither --start nor --lookback-trading-days
        ["prices", "--tickers", "2330", "--start", "2026-12-01", "--lookback-trading-days", "3"],
        ["prices", "--tickers", "ABC", "--start", "2026-12-01"],
        ["prices", "--tickers", "2330", "--start", "2026-12-01", "--sources", "raw,bogus"],
        ["prices", "--tickers", "2330", "--start", "2026-12-03", "--end", "2026-12-01"],
        ["prices", "--tickers", "2330", "--start", "2026-13-01"],
        ["prices", "--tickers", "2330", "--lookback-trading-days", "0"],
        ["prices", "--tickers", "2330", "--start", "2026-12-01", "--sleep-sec", "-1"],
        ["unknown-mode"],
    ],
)
def test_cli_usage_errors_exit_2_without_writing(tmp_path, monkeypatch, capsys, cli, argv):
    db = _cli_env(tmp_path, monkeypatch)
    with pytest.raises(SystemExit) as exc:
        cli.main([*argv, "--db", str(db)] if argv[0] != "unknown-mode" else argv)
    assert exc.value.code == 2
    capsys.readouterr()
    assert sqlite_rows(db, "SELECT COUNT(*) FROM price_observations") == [(0,)]
    assert sqlite_rows(db, "SELECT COUNT(*) FROM benchmark_series") == [(0,)]


def test_cli_script_runs_as_subprocess_help():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"], cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0
    assert "benchmark" in proc.stdout and "prices" in proc.stdout


# ===========================================================================
# Small pure helpers
# ===========================================================================


def test_month_spans_and_shared_helpers():
    assert month_spans("2026-11-30", "2026-12-01") == [(2026, 11), (2026, 12)]
    assert month_spans("2026-12-15", "2026-12-15") == [(2026, 12)]
    assert month_spans("2025-12-01", "2026-01-31") == [(2025, 12), (2026, 1)]
    with pytest.raises(ValueError):
        month_spans("2026-12-02", "2026-12-01")
    assert parse_numeric_cell("96,064.46", what="t") == (pytest.approx(96064.46), False)
    assert parse_numeric_cell("--", what="t") == (None, True)
    assert parse_numeric_cell("", what="t") == (None, True)
    assert parse_numeric_cell("0", what="t") == (0.0, False)
    with pytest.raises(ValueError):
        parse_numeric_cell("abc", what="t")
    assert validate_fetched_at("2026-12-27T17:00:00+08:00") == "2026-12-27T17:00:00+08:00"
    for bad in ("2026-12-27T17:00:00", "", None, "not-a-time+08:00"):
        with pytest.raises(ValueError):
            validate_fetched_at(bad)
