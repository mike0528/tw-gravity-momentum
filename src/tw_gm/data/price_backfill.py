"""Controlled raw / adjusted price observation backfill for P2 (pilot).

Task TASK-20261226-007 (SPEC §3.3). Sources verified on 2026-12-27 (see
``docs/P2_DATA_SOURCES.md``):

- raw prices (basis ``raw``):
  - TWSE: ``GET https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?response=json&date=YYYYMM01&stockNo=2330``
    -> ``fields``: 日期, 成交股數, 成交金額, 開盤價, 最高價, 最低價, 收盤價, 漲跌價差, 成交筆數, 註記
  - TPEx: ``GET https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code=6488&date=YYYY/MM/01&response=json``
    -> ``tables[0].fields``: 日 期, 成交張數, 成交仟元, 開盤, 最高, 最低, 收盤, 漲跌, 筆數
- adjusted prices (basis ``adjusted``):
  - Yahoo Finance through ``yfinance`` (``Ticker.history(auto_adjust=False, actions=True)``):
    ``Close`` is the raw close, ``Adj Close`` is Yahoo's back-adjusted close. Adjusted
    open/high/low are derived as ``raw * (Adj Close / Close)``. Yahoo back-adjusts
    the whole history for every later dividend/split, so the adjusted series is
    NOT point-in-time: ``available_at`` stays NULL and every adjusted row carries
    the ``adjusted_not_point_in_time`` quality flag.

Rules (SPEC §3.3, §7)
---------------------
- Only ``price_observations`` is written (through the existing
  ``MarketRepository.upsert_price_observations``); ``daily_prices`` and
  ``forward_ledger`` are never read as a value fallback or modified.
- Missing values stay NULL and are flagged; they are never 0.
- Adjusted prices are never labelled raw and vice versa.
- A source failure for one ticker+source writes nothing for that ticker+source
  (no partial / fabricated values) and is listed in the report ``errors``.
- One request per ticker-month for TWSE/TPEx with a polite sleep between
  requests; the pilot is 3 tickers x 60 trading days.
- ``dry_run=True`` fetches/parses/validates but writes nothing (the database is
  only opened read-only for the trading calendar / market lookup).
"""

from __future__ import annotations

import datetime as dt
import json
import math
import sqlite3
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence
from urllib.parse import quote

from tw_gm.data.backfill_common import (
    default_data_version,
    month_spans,
    normalize_header,
    now_taipei_iso,
    parse_numeric_cell,
    taipei_today,
    validate_fetched_at,
)
from tw_gm.data.base import build_session, polite_sleep, roc_to_iso_date
from tw_gm.db.repository import MarketRepository, validate_iso_date

# --- source / basis codes (stored in price_observations.source / .basis) ------
SOURCE_TWSE = "twse"
SOURCE_TPEX = "tpex"
SOURCE_YAHOO = "yahoo"
RAW_SOURCE_CODES: tuple[str, ...] = (SOURCE_TWSE, SOURCE_TPEX)
ADJUSTED_SOURCE_CODES: tuple[str, ...] = (SOURCE_YAHOO,)
BASIS_RAW = "raw"
BASIS_ADJUSTED = "adjusted"
SOURCE_BASES: tuple[str, ...] = (BASIS_RAW, BASIS_ADJUSTED)
PRICE_FIELDS: tuple[str, ...] = ("open", "high", "low", "close")

#: adjustment_method values recorded in price_observations.
ADJUSTMENT_NONE = "none"
ADJUSTMENT_YAHOO_ADJ_CLOSE_RATIO = "yahoo_adj_close_ratio"

#: quality_flags_json values.
QUALITY_MISSING_SOURCE_VALUE = "missing_source_value"
QUALITY_MISSING_ADJ_CLOSE = "missing_adj_close"
QUALITY_ADJUSTED_NOT_POINT_IN_TIME = "adjusted_not_point_in_time"
QUALITY_ADJUSTED_FACTOR_APPLIED = "adjusted_for_subsequent_corporate_actions"

#: Verified endpoints (see docs/P2_DATA_SOURCES.md).
TWSE_STOCK_DAY_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY"
TPEX_TRADING_STOCK_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock"

TWSE_FIELD_MAP: dict[str, str] = {
    "open": "開盤價",
    "high": "最高價",
    "low": "最低價",
    "close": "收盤價",
}
TPEX_FIELD_MAP: dict[str, str] = {
    "open": "開盤",
    "high": "最高",
    "low": "最低",
    "close": "收盤",
}
#: source_field names for Yahoo-derived adjusted values (derived from Adj Close ratio).
YAHOO_ADJUSTED_SOURCE_FIELDS: dict[str, str] = {
    "open": "Open*Adj Close/Close",
    "high": "High*Adj Close/Close",
    "low": "Low*Adj Close/Close",
    "close": "Adj Close",
}

DEFAULT_SLEEP_SEC = 0.8
DEFAULT_TIMEOUT_SEC = 30
MARKETS: tuple[str, ...] = ("TWSE", "TPEX")

__all__ = [
    "ADJUSTED_SOURCE_CODES",
    "ADJUSTMENT_NONE",
    "ADJUSTMENT_YAHOO_ADJ_CLOSE_RATIO",
    "BASIS_ADJUSTED",
    "BASIS_RAW",
    "DEFAULT_SLEEP_SEC",
    "PRICE_FIELDS",
    "RAW_SOURCE_CODES",
    "SOURCE_TPEX",
    "SOURCE_TWSE",
    "SOURCE_YAHOO",
    "NoDataForPeriod",
    "PriceSourceError",
    "backfill_prices",
    "build_adjusted_observation_rows",
    "build_raw_observation_rows",
    "fetch_adjusted_days",
    "fetch_raw_days",
    "fetch_tpex_stock_month",
    "fetch_twse_stock_month",
    "fetch_yahoo_history",
    "lookup_market_from_db",
    "parse_sources_arg",
    "parse_ticker_list",
    "parse_tpex_stock_month",
    "parse_twse_stock_month",
    "resolve_end_date",
    "trading_dates_from_db",
    "validate_ticker",
]


class PriceSourceError(ValueError):
    """Raised when a price source fails or returns a malformed payload."""


class NoDataForPeriod(PriceSourceError):
    """Raised when a source cleanly reports that it has no rows for a period."""


# ---------------------------------------------------------------------------
# Parameter validation
# ---------------------------------------------------------------------------


def validate_ticker(value: Any) -> str:
    """Validate a Taiwan common-stock ticker: exactly 4 digits (e.g. ``2330``)."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"ticker must be a 4-digit TW stock code, got {value!r}")
    ticker = value.strip()
    if len(ticker) != 4 or not ticker.isdigit():
        raise ValueError(f"ticker must be a 4-digit TW stock code, got {value!r}")
    return ticker


def parse_ticker_list(text: Any) -> list[str]:
    """Parse ``--tickers`` (comma separated 4-digit codes) into a de-duplicated list."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("--tickers must be a non-empty comma-separated list of 4-digit codes")
    tickers: list[str] = []
    for part in text.split(","):
        token = part.strip()
        if not token:
            raise ValueError(f"--tickers contains an empty item: {text!r}")
        ticker = validate_ticker(token)
        if ticker not in tickers:
            tickers.append(ticker)
    return tickers


def parse_sources_arg(text: Any) -> list[str]:
    """Parse ``--sources`` into a subset of ``['raw', 'adjusted']`` (order kept).

    Accepted tokens: ``raw`` (TWSE/TPEx, routed by market), ``adjusted``
    (Yahoo), ``all`` (both). Anything else is rejected.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("--sources must be a non-empty comma-separated list (raw, adjusted or all)")
    out: list[str] = []
    for part in text.split(","):
        token = part.strip().lower()
        if token == "":
            raise ValueError(f"--sources contains an empty item: {text!r}")
        if token == "all":
            candidates = [BASIS_RAW, BASIS_ADJUSTED]
        elif token in SOURCE_BASES:
            candidates = [token]
        else:
            raise ValueError(f"unsupported source {token!r}; expected raw, adjusted or all")
        for candidate in candidates:
            if candidate not in out:
                out.append(candidate)
    return out


# ---------------------------------------------------------------------------
# Source parsers (pure; no network)
# ---------------------------------------------------------------------------


def _parse_tpex_date(raw_date: str) -> str:
    """Parse a TPEx ``tradingStock`` ROC date, tolerating a trailing ``*``.

    Some TPEx month rows carry a trailing ``*`` on the date cell (e.g.
    ``104/07/22*``, ``114/12/23*``). Only the trailing marker is stripped so
    the date itself can be parsed; its meaning is not interpreted or stored.
    Every other date format and every invalid date is handled exactly like
    :func:`roc_to_iso_date` (invalid dates still fail validation).
    """
    text = str(raw_date).strip()
    if text.endswith("*"):
        text = text[:-1].strip()
    return roc_to_iso_date(text)


def _parse_ohlc_table(
    fields: Sequence[Any],
    data: Sequence[Any],
    *,
    source_label: str,
    year: int,
    month: int,
    field_map: dict[str, str],
    note_col: str | None = None,
    date_parser: Callable[[str], str] = roc_to_iso_date,
) -> list[dict[str, Any]]:
    ym = f"{year:04d}-{month:02d}"
    norm = [normalize_header(f) for f in fields]
    if "日期" not in norm:
        raise PriceSourceError(f"{source_label} {ym}: missing date column '日期' in fields {list(fields)!r}")
    date_idx = norm.index("日期")
    idx: dict[str, int] = {}
    for key in PRICE_FIELDS:
        name = normalize_header(field_map[key])
        if name not in norm:
            raise PriceSourceError(
                f"{source_label} {ym}: missing column {field_map[key]!r} in fields {list(fields)!r}"
            )
        idx[key] = norm.index(name)
    note_idx: int | None = None
    if note_col is not None:
        note_norm = normalize_header(note_col)
        if note_norm in norm:
            note_idx = norm.index(note_norm)
    needed = [date_idx, *idx.values()] + ([note_idx] if note_idx is not None else [])
    min_len = max(needed) + 1

    rows: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for i, raw in enumerate(data):
        if not isinstance(raw, (list, tuple)) or len(raw) < min_len:
            raise PriceSourceError(f"{source_label} {ym}: row {i} is malformed: {raw!r}")
        raw_date = str(raw[date_idx]).strip()
        if not raw_date:
            raise PriceSourceError(f"{source_label} {ym}: row {i} has an empty date")
        try:
            trade_date = validate_iso_date(date_parser(raw_date), what=f"{source_label} {ym} row {i} date")
        except ValueError as exc:
            raise PriceSourceError(f"{source_label} {ym}: row {i} invalid date {raw_date!r}: {exc}") from exc
        if trade_date[:7] != ym:
            raise PriceSourceError(
                f"{source_label} {ym}: row {i} date {trade_date} is outside the requested month"
            )
        if trade_date in seen:
            raise PriceSourceError(
                f"{source_label} {ym}: duplicate trade_date {trade_date} (rows {seen[trade_date]} and {i})"
            )
        seen[trade_date] = i
        record: dict[str, Any] = {"trade_date": trade_date}
        for key in PRICE_FIELDS:
            try:
                value, _missing = parse_numeric_cell(raw[idx[key]], what=f"{source_label} {ym} row {i} {key}")
            except ValueError as exc:
                raise PriceSourceError(str(exc)) from exc
            record[key] = value
        record["note"] = str(raw[note_idx]).strip() if note_idx is not None else ""
        rows.append(record)
    rows.sort(key=lambda r: r["trade_date"])
    return rows


def parse_twse_stock_month(payload: Any, *, ticker: str, year: int, month: int) -> list[dict[str, Any]]:
    """Parse one month of TWSE ``STOCK_DAY`` JSON (raw prices, unadjusted)."""
    ym = f"{year:04d}-{month:02d}"
    label = f"twse {ticker}"
    if not isinstance(payload, dict):
        raise PriceSourceError(f"{label} {ym}: unexpected payload type {type(payload).__name__}")
    stat = str(payload.get("stat", "")).strip()
    if stat != "OK":
        if "沒有符合條件" in stat or payload.get("total") == 0:
            raise NoDataForPeriod(f"{label} {ym}: TWSE reports no data ({stat!r})")
        raise PriceSourceError(f"{label} {ym}: TWSE returned stat={stat!r} (expected 'OK')")
    fields = payload.get("fields")
    data = payload.get("data")
    if not isinstance(fields, list) or not isinstance(data, list):
        raise PriceSourceError(f"{label} {ym}: payload is missing 'fields'/'data' lists")
    if not data:
        raise NoDataForPeriod(f"{label} {ym}: TWSE returned an empty data list")
    return _parse_ohlc_table(
        fields, data, source_label=label, year=year, month=month, field_map=TWSE_FIELD_MAP, note_col="註記"
    )


def parse_tpex_stock_month(payload: Any, *, ticker: str, year: int, month: int) -> list[dict[str, Any]]:
    """Parse one month of TPEx ``tradingStock`` JSON (raw prices, unadjusted).

    TPEx date cells may carry a trailing ``*`` (e.g. ``104/07/22*``); the
    trailing marker is stripped for date parsing only (its meaning is not
    interpreted or recorded).
    """
    ym = f"{year:04d}-{month:02d}"
    label = f"tpex {ticker}"
    if not isinstance(payload, dict):
        raise PriceSourceError(f"{label} {ym}: unexpected payload type {type(payload).__name__}")
    stat = str(payload.get("stat", "")).strip()
    if stat.lower() not in {"ok", ""}:
        if "沒有符合" in stat or payload.get("totalCount") == 0:
            raise NoDataForPeriod(f"{label} {ym}: TPEx reports no data ({stat!r})")
        raise PriceSourceError(f"{label} {ym}: TPEx returned stat={stat!r} (expected 'ok')")
    tables = payload.get("tables")
    if not isinstance(tables, list) or not tables:
        raise PriceSourceError(f"{label} {ym}: payload has no 'tables' list")
    table = None
    for candidate in tables:
        if isinstance(candidate, dict) and isinstance(candidate.get("fields"), list):
            table = candidate
            break
    if table is None:
        raise PriceSourceError(f"{label} {ym}: no table with 'fields' in TPEx payload")
    data = table.get("data")
    if not isinstance(data, list):
        raise PriceSourceError(f"{label} {ym}: TPEx table is missing its 'data' list")
    if not data:
        raise NoDataForPeriod(f"{label} {ym}: TPEx returned an empty data list")
    return _parse_ohlc_table(
        table["fields"], data, source_label=label, year=year, month=month, field_map=TPEX_FIELD_MAP,
        date_parser=_parse_tpex_date,
    )


# ---------------------------------------------------------------------------
# Network fetchers (injectable for tests)
# ---------------------------------------------------------------------------


def _get_json(session: Any, url: str, params: dict[str, Any], *, timeout_sec: int, what: str) -> Any:
    try:
        resp = session.get(url, params=params, timeout=timeout_sec)
        resp.raise_for_status()
    except Exception as exc:  # requests.RequestException and friends
        raise PriceSourceError(f"{what}: request failed: {type(exc).__name__}: {exc}") from exc
    try:
        return resp.json()
    except ValueError as exc:
        raise PriceSourceError(f"{what}: response is not valid JSON") from exc


def fetch_twse_stock_month(
    session: Any, ticker: str, year: int, month: int, *, timeout_sec: int = DEFAULT_TIMEOUT_SEC
) -> Any:
    """Fetch the raw TWSE ``STOCK_DAY`` JSON payload for one ticker-month."""
    params = {"response": "json", "date": f"{year:04d}{month:02d}01", "stockNo": ticker}
    return _get_json(
        session, TWSE_STOCK_DAY_URL, params, timeout_sec=timeout_sec, what=f"twse {ticker} {year:04d}-{month:02d}"
    )


def fetch_tpex_stock_month(
    session: Any, ticker: str, year: int, month: int, *, timeout_sec: int = DEFAULT_TIMEOUT_SEC
) -> Any:
    """Fetch the raw TPEx ``tradingStock`` JSON payload for one ticker-month."""
    params = {"code": ticker, "date": f"{year:04d}/{month:02d}/01", "response": "json"}
    return _get_json(
        session, TPEX_TRADING_STOCK_URL, params, timeout_sec=timeout_sec, what=f"tpex {ticker} {year:04d}-{month:02d}"
    )


def _opt_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def fetch_yahoo_history(symbol: str, start_date: str, end_date: str) -> list[dict[str, Any]]:
    """Fetch raw + Yahoo-adjusted daily prices for one Yahoo symbol.

    Uses ``yfinance`` lazily (imported inside the function so the rest of the
    module works without it). ``auto_adjust=False`` keeps ``Close`` raw and
    ``Adj Close`` Yahoo-adjusted. Returns rows with ``trade_date``, raw
    ``open/high/low/close``, ``adj_close``, ``dividends`` and ``stock_splits``.
    Raises :class:`NoDataForPeriod` when Yahoo returns no rows and
    :class:`PriceSourceError` on request failure or missing columns.
    """
    import yfinance as yf  # local import: only the adjusted source needs it

    end_exclusive = (dt.date.fromisoformat(end_date) + dt.timedelta(days=1)).isoformat()
    try:
        frame = yf.Ticker(symbol).history(
            start=start_date, end=end_exclusive, auto_adjust=False, actions=True
        )
    except Exception as exc:
        raise PriceSourceError(f"yahoo {symbol}: history request failed: {type(exc).__name__}: {exc}") from exc
    if frame is None or len(frame) == 0:
        raise NoDataForPeriod(f"yahoo {symbol}: no rows returned for {start_date}..{end_date}")
    columns = list(frame.columns)
    required = ["Open", "High", "Low", "Close", "Adj Close"]
    missing = [c for c in required if c not in columns]
    if missing:
        raise PriceSourceError(f"yahoo {symbol}: missing columns {missing} (got {columns})")
    has_actions = "Dividends" in columns and "Stock Splits" in columns
    rows: list[dict[str, Any]] = []
    for ts, rec in frame.iterrows():
        trade_date = ts.strftime("%Y-%m-%d") if hasattr(ts, "strftime") else str(ts)[:10]
        rows.append(
            {
                "trade_date": trade_date,
                "open": _opt_float(rec.get("Open")),
                "high": _opt_float(rec.get("High")),
                "low": _opt_float(rec.get("Low")),
                "close": _opt_float(rec.get("Close")),
                "adj_close": _opt_float(rec.get("Adj Close")),
                "dividends": _opt_float(rec.get("Dividends")) if has_actions else None,
                "stock_splits": _opt_float(rec.get("Stock Splits")) if has_actions else None,
            }
        )
    rows.sort(key=lambda r: r["trade_date"])
    return rows


# ---------------------------------------------------------------------------
# Row builders
# ---------------------------------------------------------------------------


def build_raw_observation_rows(
    ticker: str,
    source: str,
    days: Iterable[dict[str, Any]],
    *,
    data_version: str,
    fetched_at: str,
) -> list[dict[str, Any]]:
    """Build ``price_observations`` rows for raw (unadjusted) TWSE/TPEx prices."""
    ticker = validate_ticker(ticker)
    if source not in RAW_SOURCE_CODES:
        raise ValueError(f"raw observation source must be one of {RAW_SOURCE_CODES}, got {source!r}")
    if not isinstance(data_version, str) or not data_version.strip():
        raise ValueError(f"data_version must be a non-empty string, got {data_version!r}")
    fetched = validate_fetched_at(fetched_at)
    field_map = TWSE_FIELD_MAP if source == SOURCE_TWSE else TPEX_FIELD_MAP
    out: list[dict[str, Any]] = []
    for i, day in enumerate(days):
        trade_date = validate_iso_date(day.get("trade_date"), what=f"day {i} trade_date")
        flags: list[str] = []
        if any(day.get(field) is None for field in PRICE_FIELDS):
            flags.append(QUALITY_MISSING_SOURCE_VALUE)
        note = str(day.get("note") or "").strip()
        if note:
            flags.append(f"{source}_note:{note}")
        flags_json = json.dumps(flags, ensure_ascii=False)
        for field in PRICE_FIELDS:
            value = day.get(field)
            out.append(
                {
                    "ticker": ticker,
                    "trade_date": trade_date,
                    "field": field,
                    "basis": BASIS_RAW,
                    "value": None if value is None else float(value),
                    "source": source,
                    "source_field": field_map[field],
                    "data_version": data_version.strip(),
                    "adjustment_method": ADJUSTMENT_NONE,
                    "available_at": None,
                    "fetched_at": fetched,
                    "quality_flags_json": flags_json,
                }
            )
    return out


def build_adjusted_observation_rows(
    ticker: str,
    days: Iterable[dict[str, Any]],
    *,
    data_version: str,
    fetched_at: str,
    source: str = SOURCE_YAHOO,
) -> list[dict[str, Any]]:
    """Build ``price_observations`` rows for Yahoo-adjusted prices.

    ``Adj Close`` is stored as the adjusted ``close``; adjusted ``open`` /
    ``high`` / ``low`` are ``raw * (Adj Close / Close)``. Every adjusted row is
    flagged ``adjusted_not_point_in_time`` (Yahoo back-adjusts the whole history
    for later corporate actions) and ``available_at`` stays NULL.
    """
    ticker = validate_ticker(ticker)
    if source not in ADJUSTED_SOURCE_CODES:
        raise ValueError(f"adjusted observation source must be one of {ADJUSTED_SOURCE_CODES}, got {source!r}")
    if not isinstance(data_version, str) or not data_version.strip():
        raise ValueError(f"data_version must be a non-empty string, got {data_version!r}")
    fetched = validate_fetched_at(fetched_at)
    out: list[dict[str, Any]] = []
    for i, day in enumerate(days):
        trade_date = validate_iso_date(day.get("trade_date"), what=f"day {i} trade_date")
        raw_close = _opt_float(day.get("close"))
        adj_close = _opt_float(day.get("adj_close"))
        factor: float | None = None
        if adj_close is not None and raw_close is not None and raw_close > 0:
            factor = adj_close / raw_close
        values: dict[str, float | None] = {"close": adj_close}
        for field in ("open", "high", "low"):
            raw_value = _opt_float(day.get(field))
            values[field] = (
                raw_value * factor if (factor is not None and raw_value is not None) else None
            )
        flags: list[str] = [QUALITY_ADJUSTED_NOT_POINT_IN_TIME]
        if factor is not None and raw_close is not None and adj_close is not None and abs(adj_close - raw_close) > 1e-9:
            flags.append(QUALITY_ADJUSTED_FACTOR_APPLIED)
        if adj_close is None:
            flags.append(QUALITY_MISSING_ADJ_CLOSE)
        if any(values[field] is None for field in PRICE_FIELDS):
            flags.append(QUALITY_MISSING_SOURCE_VALUE)
        flags_json = json.dumps(flags, ensure_ascii=False)
        for field in PRICE_FIELDS:
            out.append(
                {
                    "ticker": ticker,
                    "trade_date": trade_date,
                    "field": field,
                    "basis": BASIS_ADJUSTED,
                    "value": values[field],
                    "source": source,
                    "source_field": YAHOO_ADJUSTED_SOURCE_FIELDS[field],
                    "data_version": data_version.strip(),
                    "adjustment_method": ADJUSTMENT_YAHOO_ADJ_CLOSE_RATIO,
                    "available_at": None,
                    "fetched_at": fetched,
                    "quality_flags_json": flags_json,
                }
            )
    return out


# ---------------------------------------------------------------------------
# Read-only DB lookups (never write; never fall back to daily_prices values)
# ---------------------------------------------------------------------------


def _read_only_conn(db_path: str | Path) -> sqlite3.Connection | None:
    path = Path(db_path)
    if not path.is_file():
        return None
    uri = f"file:{quote(str(path.resolve()))}?mode=ro"
    try:
        return sqlite3.connect(uri, uri=True)
    except sqlite3.Error:
        return None


def lookup_market_from_db(db_path: str | Path, ticker: str) -> str | None:
    """Return ``'TWSE'`` / ``'TPEX'`` from ``universe_stocks`` (read-only), else None."""
    conn = _read_only_conn(db_path)
    if conn is None:
        return None
    try:
        row = conn.execute("SELECT market FROM universe_stocks WHERE ticker = ?", (ticker,)).fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if not row or row[0] is None:
        return None
    market = str(row[0]).strip().upper()
    if market in MARKETS:
        return market
    return None


def trading_dates_from_db(db_path: str | Path, start_date: str, end_date: str) -> list[str]:
    """Distinct ``daily_prices.trade_date`` in ``[start_date, end_date]`` (read-only).

    Used only as the trading-calendar proxy for the report (``missing_dates`` /
    ``--lookback-trading-days``); never used as a price value fallback.
    """
    start = validate_iso_date(start_date, what="start_date")
    end = validate_iso_date(end_date, what="end_date")
    conn = _read_only_conn(db_path)
    if conn is None:
        return []
    try:
        rows = conn.execute(
            "SELECT DISTINCT trade_date FROM daily_prices "
            "WHERE trade_date IS NOT NULL AND trade_date != '' "
            "AND trade_date >= ? AND trade_date <= ? ORDER BY trade_date ASC",
            (start, end),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return [str(r[0]) for r in rows if r and r[0]]


def resolve_end_date(db_path: str | Path) -> str:
    """Default end date: latest ``daily_prices.trade_date`` in the DB, else Taipei today."""
    conn = _read_only_conn(db_path)
    if conn is not None:
        try:
            row = conn.execute("SELECT MAX(trade_date) FROM daily_prices").fetchone()
        except sqlite3.Error:
            row = None
        finally:
            conn.close()
        if row and row[0]:
            try:
                return validate_iso_date(str(row[0]), what="daily_prices max trade_date")
            except ValueError:
                pass
    return taipei_today()


# ---------------------------------------------------------------------------
# Fetch orchestration per ticker + source (network; injectable)
# ---------------------------------------------------------------------------


def fetch_raw_days(
    ticker: str,
    market: str,
    start_date: str,
    end_date: str,
    *,
    session: Any,
    sleep_sec: float = DEFAULT_SLEEP_SEC,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Fetch raw daily prices for one ticker from TWSE or TPEx over a date range.

    Returns ``(days, errors, notes)``. On any hard failure (HTTP, malformed
    payload, duplicate date) ``days`` is empty and ``errors`` explains why -- no
    partial rows are returned for that ticker+source. Months for which the
    source cleanly reports "no data" are noted, not invented.
    """
    if market not in MARKETS:
        raise ValueError(f"market must be one of {MARKETS}, got {market!r}")
    months = month_spans(start_date, end_date)
    days: list[dict[str, Any]] = []
    errors: list[str] = []
    notes: list[str] = []
    seen: dict[str, str] = {}
    for year, month in months:
        ym = f"{year:04d}-{month:02d}"
        polite_sleep(sleep_sec)
        try:
            if market == "TWSE":
                payload = fetch_twse_stock_month(session, ticker, year, month, timeout_sec=timeout_sec)
                parsed = parse_twse_stock_month(payload, ticker=ticker, year=year, month=month)
            else:
                payload = fetch_tpex_stock_month(session, ticker, year, month, timeout_sec=timeout_sec)
                parsed = parse_tpex_stock_month(payload, ticker=ticker, year=year, month=month)
        except NoDataForPeriod as exc:
            notes.append(str(exc))
            continue
        except PriceSourceError as exc:
            errors.append(str(exc))
            return [], errors, notes
        except Exception as exc:  # defensive: no partial/fabricated rows on any failure
            errors.append(f"{market.lower()} {ticker} {ym}: unexpected error {type(exc).__name__}: {exc}")
            return [], errors, notes
        for day in parsed:
            trade_date = day["trade_date"]
            if trade_date < start_date or trade_date > end_date:
                continue
            if trade_date in seen:
                errors.append(
                    f"{market.lower()} {ticker}: duplicate trade_date {trade_date} "
                    f"in months {seen[trade_date]} and {ym}"
                )
                return [], errors, notes
            seen[trade_date] = ym
            days.append(day)
    days.sort(key=lambda r: r["trade_date"])
    return days, errors, notes


def fetch_adjusted_days(
    ticker: str,
    market: str | None,
    start_date: str,
    end_date: str,
    *,
    yahoo_fetcher: Callable[[str, str, str], list[dict[str, Any]]] | None = None,
) -> tuple[list[dict[str, Any]], list[str], list[str], str | None]:
    """Fetch Yahoo raw+adjusted daily rows for one ticker.

    Returns ``(days, errors, notes, symbol)``. The Yahoo symbol suffix follows
    the market (``.TW`` for TWSE, ``.TWO`` for TPEx); when the market is unknown
    ``.TW`` is tried first and ``.TWO`` only when ``.TW`` cleanly has no rows.
    """
    fetcher = yahoo_fetcher if yahoo_fetcher is not None else fetch_yahoo_history
    if market == "TPEX":
        symbols = [f"{ticker}.TWO"]
    elif market == "TWSE":
        symbols = [f"{ticker}.TW"]
    else:
        symbols = [f"{ticker}.TW", f"{ticker}.TWO"]
    notes: list[str] = []
    for symbol in symbols:
        try:
            raw_days = fetcher(symbol, start_date, end_date)
        except NoDataForPeriod as exc:
            notes.append(str(exc))
            continue
        except PriceSourceError as exc:
            return [], [str(exc)], notes, symbol
        except Exception as exc:  # defensive: injected / library failure
            return [], [f"yahoo {symbol}: {type(exc).__name__}: {exc}"], notes, symbol
        if not raw_days:
            notes.append(f"yahoo {symbol}: no rows returned for {start_date}..{end_date}")
            continue
        filtered: list[dict[str, Any]] = []
        seen: set[str] = set()
        for i, day in enumerate(raw_days):
            try:
                trade_date = validate_iso_date(str(day.get("trade_date", "")), what=f"yahoo {symbol} row {i}")
            except ValueError as exc:
                return [], [f"yahoo {symbol}: {exc}"], notes, symbol
            if trade_date < start_date or trade_date > end_date:
                continue
            if trade_date in seen:
                return [], [f"yahoo {symbol}: duplicate trade_date {trade_date}"], notes, symbol
            seen.add(trade_date)
            filtered.append({**day, "trade_date": trade_date})
        if not filtered:
            notes.append(f"yahoo {symbol}: no rows inside {start_date}..{end_date}")
            continue
        filtered.sort(key=lambda r: r["trade_date"])
        return filtered, [], notes, symbol
    return [], [], notes, None


# ---------------------------------------------------------------------------
# Backfill orchestration
# ---------------------------------------------------------------------------


def _empty_unit(basis: str, source: str, *, market: str | None = None, symbol: str | None = None) -> dict[str, Any]:
    return {
        "basis": basis,
        "source": source,
        "market": market,
        "symbol": symbol,
        "status": "FAILED",
        "rows_fetched": 0,
        "rows_written": 0,
        "date_range": {"start": None, "end": None},
        "missing_dates": [],
        "errors": [],
        "notes": [],
    }


def _run_raw_unit(
    ticker: str,
    market: str | None,
    start_date: str,
    end_date: str,
    *,
    session: Any,
    sleep_sec: float,
    timeout_sec: int,
    data_version: str,
    fetched_at: str,
    trading_dates: Sequence[str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    candidates: list[str] = [market] if market in MARKETS else ["TWSE", "TPEX"]
    used_market = candidates[0]
    days: list[dict[str, Any]] = []
    errors: list[str] = []
    notes: list[str] = []
    for candidate in candidates:
        used_market = candidate
        days, errors, notes = fetch_raw_days(
            ticker, candidate, start_date, end_date, session=session, sleep_sec=sleep_sec, timeout_sec=timeout_sec
        )
        if errors:
            break
        if days:
            break
    source = SOURCE_TWSE if used_market == "TWSE" else SOURCE_TPEX
    unit = _empty_unit(BASIS_RAW, source, market=used_market)
    unit["notes"] = notes
    if errors:
        unit["errors"] = errors
        return unit, []
    if not days:
        unit["errors"] = [f"no_data: {source} returned no rows for {ticker} in {start_date}..{end_date}"]
        return unit, []
    rows = build_raw_observation_rows(ticker, source, days, data_version=data_version, fetched_at=fetched_at)
    dates = [d["trade_date"] for d in days]
    unit["rows_fetched"] = len(rows)
    unit["date_range"] = {"start": dates[0], "end": dates[-1]}
    unit["missing_dates"] = [d for d in trading_dates if d not in set(dates)]
    return unit, rows


def _run_adjusted_unit(
    ticker: str,
    market: str | None,
    start_date: str,
    end_date: str,
    *,
    yahoo_fetcher: Callable[[str, str, str], list[dict[str, Any]]] | None,
    data_version: str,
    fetched_at: str,
    trading_dates: Sequence[str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    days, errors, notes, symbol = fetch_adjusted_days(
        ticker, market, start_date, end_date, yahoo_fetcher=yahoo_fetcher
    )
    unit = _empty_unit(BASIS_ADJUSTED, SOURCE_YAHOO, market=market, symbol=symbol)
    unit["notes"] = notes
    if errors:
        unit["errors"] = errors
        return unit, []
    if not days:
        unit["errors"] = [
            f"no_data: yahoo returned no rows for {ticker} in {start_date}..{end_date} (symbols tried: {symbol or 'n/a'})"
        ]
        return unit, []
    rows = build_adjusted_observation_rows(ticker, days, data_version=data_version, fetched_at=fetched_at)
    dates = [d["trade_date"] for d in days]
    unit["rows_fetched"] = len(rows)
    unit["date_range"] = {"start": dates[0], "end": dates[-1]}
    unit["missing_dates"] = [d for d in trading_dates if d not in set(dates)]
    return unit, rows


def backfill_prices(
    db_path: str | Path,
    tickers: Sequence[str],
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    lookback_trading_days: int | None = None,
    sources: Sequence[str] = (BASIS_RAW, BASIS_ADJUSTED),
    dry_run: bool = False,
    data_version: str | None = None,
    fetched_at: str | None = None,
    session: Any | None = None,
    yahoo_fetcher: Callable[[str, str, str], list[dict[str, Any]]] | None = None,
    sleep_sec: float = DEFAULT_SLEEP_SEC,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    report_out: str | Path | None = None,
) -> dict[str, Any]:
    """Backfill raw (TWSE/TPEx) and/or adjusted (Yahoo) prices into ``price_observations``.

    Exactly one of ``start_date`` or ``lookback_trading_days`` must be given.
    ``end_date`` defaults to the latest ``daily_prices.trade_date`` in the DB
    (else Taipei today). ``lookback_trading_days=N`` derives the start date
    from the N most recent distinct ``daily_prices.trade_date`` values ``<= end``
    (inclusive of ``end``), matching the SPEC §3.3 60-trading-day pilot.

    Returns the JSON-serialisable report (``ok``, ``mode``, ``dry_run``,
    ``tickers``, ``sources``, ``start``, ``end``, ``rows_fetched``,
    ``rows_written``, ``by_ticker``, ``errors``, ``report_out`` ...).
    """
    parsed_tickers = [validate_ticker(t) for t in tickers]
    if not parsed_tickers:
        raise ValueError("at least one ticker is required")
    if (start_date is None) == (lookback_trading_days is None):
        raise ValueError("provide exactly one of start_date or lookback_trading_days")
    if lookback_trading_days is not None and (
        not isinstance(lookback_trading_days, int) or isinstance(lookback_trading_days, bool) or lookback_trading_days < 1
    ):
        raise ValueError(f"lookback_trading_days must be an integer >= 1, got {lookback_trading_days!r}")
    tokens = parse_sources_arg(",".join(sources)) if not isinstance(sources, str) else parse_sources_arg(sources)
    if end_date is not None:
        end = validate_iso_date(end_date, what="end_date")
    else:
        end = resolve_end_date(db_path)
    fetched = validate_fetched_at(fetched_at) if fetched_at else now_taipei_iso()
    version = (data_version or "").strip() or default_data_version("backfill", today=fetched[:10])
    db = Path(db_path)

    report: dict[str, Any] = {
        "ok": False,
        "status": "FAILED",
        "mode": "prices",
        "db": str(db),
        "data_version": version,
        "fetched_at": fetched,
        "dry_run": bool(dry_run),
        "tickers": parsed_tickers,
        "sources": tokens,
        "start": None,
        "end": end,
        "rows_fetched": 0,
        "rows_written": 0,
        "by_ticker": {},
        "by_basis": {basis: {"rows_fetched": 0, "rows_written": 0} for basis in tokens},
        "errors": [],
        "notes": [],
        "report_out": str(report_out) if report_out else None,
    }

    if not dry_run and not db.is_file():
        report["errors"].append(f"db_missing: database file not found: {db}")
        return report

    if start_date is not None:
        start = validate_iso_date(start_date, what="start_date")
        if start > end:
            raise ValueError(f"start_date {start} is after end_date {end}")
    else:
        all_dates = trading_dates_from_db(db, "0001-01-01", end)
        if len(all_dates) < int(lookback_trading_days):
            report["errors"].append(
                f"insufficient_trading_dates: lookback_trading_days={lookback_trading_days} "
                f"requested but daily_prices has only {len(all_dates)} trade dates <= {end}"
            )
            return report
        start = all_dates[-int(lookback_trading_days)]
    report["start"] = start

    sess = session if session is not None else build_session(timeout_sec=timeout_sec)
    trading_dates = trading_dates_from_db(db, start, end) if db.is_file() else []
    if db.is_file() and not trading_dates:
        report["notes"].append(
            "trading_calendar_unavailable: daily_prices has no trade_date rows in "
            f"{start}..{end} (or the table is missing); missing_dates not computed"
        )
    repo = None if dry_run else MarketRepository(db)

    total_fetched = 0
    total_written = 0
    for ticker in parsed_tickers:
        market = lookup_market_from_db(db, ticker) if db.is_file() else None
        entry: dict[str, Any] = {"market": market, "units": {}}
        report["by_ticker"][ticker] = entry
        for basis in tokens:
            if basis == BASIS_RAW:
                unit, rows = _run_raw_unit(
                    ticker, market, start, end,
                    session=sess, sleep_sec=sleep_sec, timeout_sec=timeout_sec,
                    data_version=version, fetched_at=fetched, trading_dates=trading_dates,
                )
            else:
                unit, rows = _run_adjusted_unit(
                    ticker, market, start, end,
                    yahoo_fetcher=yahoo_fetcher, data_version=version, fetched_at=fetched,
                    trading_dates=trading_dates,
                )
            source_key = unit["source"]
            if unit["errors"]:
                unit["status"] = "FAILED"
                unit["rows_written"] = 0
                for message in unit["errors"]:
                    report["errors"].append(f"{ticker}/{source_key}: {message}")
            else:
                unit["status"] = "OK"
                if dry_run:
                    unit["rows_written"] = 0
                else:
                    try:
                        unit["rows_written"] = int(repo.upsert_price_observations(rows))  # type: ignore[union-attr]
                    except Exception as exc:  # sqlite / repository validation failure
                        unit["status"] = "FAILED"
                        unit["rows_written"] = 0
                        unit["errors"] = [f"db_write_failed: {type(exc).__name__}: {exc}"]
                        report["errors"].append(f"{ticker}/{source_key}: {unit['errors'][0]}")
                if unit["missing_dates"]:
                    unit["notes"].append(
                        f"missing_dates: {len(unit['missing_dates'])} daily_prices trade date(s) in "
                        f"{start}..{end} have no {source_key} observation (not filled)"
                    )
            report["by_basis"][basis]["rows_fetched"] += unit["rows_fetched"]
            report["by_basis"][basis]["rows_written"] += unit["rows_written"]
            total_fetched += unit["rows_fetched"]
            total_written += unit["rows_written"]
            entry["units"][source_key] = unit

    report["rows_fetched"] = total_fetched
    report["rows_written"] = total_written
    report["ok"] = not report["errors"]
    if report["ok"]:
        report["status"] = "OK"
    elif total_written > 0 or (dry_run and total_fetched > 0):
        report["status"] = "PARTIAL"
    else:
        report["status"] = "FAILED"
    return report
