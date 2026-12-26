"""SQLite repository for market data, point-in-time financials, and live ledger."""

from __future__ import annotations

import datetime
import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

import pandas as pd

SCHEMA_PATH = Path(__file__).resolve().with_name("schema.sql")

# --- P2 data contracts: price observations & benchmark series -----------------
PRICE_OBSERVATION_FIELDS: tuple[str, ...] = ("open", "high", "low", "close")
PRICE_OBSERVATION_BASES: tuple[str, ...] = ("raw", "adjusted")

# Price observation columns in insertion order (PK first).
PRICE_OBSERVATION_COLUMNS: tuple[str, ...] = (
    "ticker", "trade_date", "field", "basis", "value", "source", "source_field",
    "data_version", "adjustment_method", "available_at", "fetched_at", "quality_flags_json",
)

# Benchmark series columns in insertion order (PK first).
BENCHMARK_SERIES_COLUMNS: tuple[str, ...] = (
    "series_id", "trade_date", "value", "source", "data_version", "fetched_at", "quality_flags_json",
)

# 臺灣證券交易所發行量加權股價報酬指數（含息）. Never substitute ^TWII (price-only).
TAIEX_TOTAL_RETURN_SERIES_ID = "TAIEX_TOTAL_RETURN"
# Price-only index ids that must never be written into benchmark_series.
FORBIDDEN_BENCHMARK_SERIES_IDS: tuple[str, ...] = ("^TWII", "TWII")

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_iso_date(value: Any, *, what: str = "trade_date") -> str:
    """Validate a strict ``YYYY-MM-DD`` calendar date string and return it."""
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value.strip()):
        raise ValueError(f"{what} must be a YYYY-MM-DD string, got {value!r}")
    text = value.strip()
    year, month, day = (int(p) for p in text.split("-"))
    try:
        datetime.date(year, month, day)
    except ValueError as exc:
        raise ValueError(f"{what} is not a valid calendar date: {value!r}") from exc
    return text


def _is_missing(value: Any) -> bool:
    """True for None / NaN / NaT / pandas NA scalars (never for 0 or empty string)."""
    if value is None:
        return True
    if isinstance(value, (list, dict, tuple, str, bytes)):
        return False
    try:
        missing = pd.isna(value)
    except (TypeError, ValueError):
        return False
    return bool(missing)


def _as_row_dicts(rows: Any) -> list[dict[str, Any]]:
    """Normalise a DataFrame or an iterable of mappings into a list of dicts."""
    if rows is None:
        return []
    if isinstance(rows, pd.DataFrame):
        if rows.empty:
            return []
        return rows.to_dict(orient="records")
    return [dict(r) for r in rows]


def _required_text(row: dict[str, Any], key: str, *, index: int, table: str) -> str:
    value = row.get(key)
    if _is_missing(value) or not isinstance(value, str) or not value.strip():
        raise ValueError(f"{table} row {index}: required non-empty text column {key!r} is missing or invalid ({value!r})")
    return value.strip()


def _optional_float(row: dict[str, Any], key: str, *, index: int, table: str) -> float | None:
    value = row.get(key)
    if _is_missing(value) or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{table} row {index}: column {key!r} must be numeric or NULL, got {value!r}")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{table} row {index}: column {key!r} must be numeric or NULL, got {value!r}") from exc


def _optional_text(row: dict[str, Any], key: str, default: str | None) -> str | None:
    value = row.get(key, default)
    if _is_missing(value):
        return default
    if not isinstance(value, str):
        value = str(value)
    return value


def _quality_flags_json(row: dict[str, Any], *, index: int, table: str) -> str:
    if "quality_flags_json" in row and not _is_missing(row.get("quality_flags_json")):
        value = row["quality_flags_json"]
    elif "quality_flags" in row and not _is_missing(row.get("quality_flags")):
        value = row["quality_flags"]
    else:
        return "[]"
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{table} row {index}: quality_flags_json is not valid JSON ({value!r})") from exc
        if not isinstance(parsed, list):
            raise ValueError(f"{table} row {index}: quality_flags_json must be a JSON array, got {type(parsed).__name__}")
        return json.dumps(parsed, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return json.dumps(list(value), ensure_ascii=False)
    raise ValueError(f"{table} row {index}: quality flags must be a list or JSON array string, got {value!r}")



class MarketRepository:
    """Thin, safe SQLite repository with batch upsert and PIT queries."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def upsert_chips_preserve_existing(self, df: pd.DataFrame) -> int:
        """Upsert daily_chips without overwriting existing non-null day_trade_ratio or non-zero gov_bank_est_net."""
        if df is None or df.empty:
            return 0
        cols = [
            "ticker", "trade_date", "foreign_net", "trust_net", "dealer_net",
            "margin_balance", "margin_change", "short_balance", "day_trade_ratio", "gov_bank_est_net",
        ]
        sql = """
        INSERT INTO daily_chips (
            ticker, trade_date, foreign_net, trust_net, dealer_net,
            margin_balance, margin_change, short_balance, day_trade_ratio, gov_bank_est_net
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(ticker, trade_date) DO UPDATE SET
            foreign_net = excluded.foreign_net,
            trust_net = excluded.trust_net,
            dealer_net = excluded.dealer_net,
            margin_balance = COALESCE(excluded.margin_balance, daily_chips.margin_balance),
            margin_change = COALESCE(excluded.margin_change, daily_chips.margin_change),
            short_balance = COALESCE(excluded.short_balance, daily_chips.short_balance),
            day_trade_ratio = COALESCE(excluded.day_trade_ratio, daily_chips.day_trade_ratio),
            gov_bank_est_net = CASE
                WHEN excluded.gov_bank_est_net != 0 THEN excluded.gov_bank_est_net
                ELSE daily_chips.gov_bank_est_net
            END
        """
        records = [
            tuple(None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in row)
            for row in df[cols].itertuples(index=False, name=None)
        ]
        with self.connect() as conn:
            conn.executemany(sql, records)
        return len(records)

    def init_schema(self) -> None:
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with self.connect() as conn:
            conn.executescript(sql)
            # Mark existing legacy prediction_ledger rows explicitly (non-forward evidence)
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(prediction_ledger)").fetchall()}
            if cols and "model_version" not in cols:
                conn.execute("ALTER TABLE prediction_ledger ADD COLUMN model_version TEXT NOT NULL DEFAULT 'legacy';")
            if cols and "is_forward_evidence" not in cols:
                conn.execute("ALTER TABLE prediction_ledger ADD COLUMN is_forward_evidence INTEGER NOT NULL DEFAULT 0;")

    def load_forward_ledger(
        self,
        as_of_date: str | None = None,
        model_version: str | None = None,
        data_version: str | None = None,
        horizon_days: int | None = None,
    ) -> pd.DataFrame:
        clauses: list[str] = []
        params: list[object] = []
        if as_of_date:
            clauses.append("as_of_date = ?")
            params.append(as_of_date)
        if model_version:
            clauses.append("model_version = ?")
            params.append(model_version)
        if data_version:
            clauses.append("data_version = ?")
            params.append(data_version)
        if horizon_days is not None:
            clauses.append("horizon_days = ?")
            params.append(int(horizon_days))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM forward_ledger {where} ORDER BY rowid ASC"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn, params=params)

    def load_forward_outcomes(self) -> pd.DataFrame:
        sql = "SELECT * FROM forward_ledger_outcomes ORDER BY rowid ASC"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn)

    def upsert_dataframe(
        self,
        table: str,
        df: pd.DataFrame,
        pk_cols: Sequence[str],
    ) -> int:
        if df is None or df.empty:
            return 0
        cols = list(df.columns)
        placeholders = ", ".join(["?"] * len(cols))
        col_list = ", ".join(cols)
        update_cols = [c for c in cols if c not in pk_cols]
        if update_cols:
            updates = ", ".join(f"{c}=excluded.{c}" for c in update_cols)
            conflict = f"ON CONFLICT({', '.join(pk_cols)}) DO UPDATE SET {updates}"
        else:
            conflict = f"ON CONFLICT({', '.join(pk_cols)}) DO NOTHING"

        sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) {conflict}"
        records = [
            tuple(None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in row)
            for row in df.itertuples(index=False, name=None)
        ]
        with self.connect() as conn:
            conn.executemany(sql, records)
        return len(records)

    def get_latest_date(self, table: str, date_col: str = "trade_date") -> str | None:
        with self.connect() as conn:
            row = conn.execute(f"SELECT MAX({date_col}) AS max_d FROM {table}").fetchone()
            return row["max_d"] if row and row["max_d"] else None

    def load_universe(self, core_only: bool = True) -> pd.DataFrame:
        where = "WHERE is_core_pool = 1 OR is_watchlist = 1" if core_only else ""
        with self.connect() as conn:
            return pd.read_sql_query(f"SELECT * FROM universe_stocks {where}", conn)

    def load_prices(
        self,
        tickers: Sequence[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        clauses: list[str] = []
        params: list[str] = []
        if tickers:
            ph = ",".join(["?"] * len(tickers))
            clauses.append(f"ticker IN ({ph})")
            params.extend(tickers)
        if start_date:
            clauses.append("trade_date >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("trade_date <= ?")
            params.append(end_date)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM daily_prices {where} ORDER BY ticker, trade_date"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn, params=params)

    def load_chips(
        self,
        tickers: Sequence[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        clauses: list[str] = []
        params: list[str] = []
        if tickers:
            ph = ",".join(["?"] * len(tickers))
            clauses.append(f"ticker IN ({ph})")
            params.extend(tickers)
        if start_date:
            clauses.append("trade_date >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("trade_date <= ?")
            params.append(end_date)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM daily_chips {where} ORDER BY ticker, trade_date"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn, params=params)

    def load_revenues(
        self,
        tickers: Sequence[str] | None = None,
        as_of_date: str | None = None,
    ) -> pd.DataFrame:
        clauses: list[str] = []
        params: list[str] = []
        if tickers:
            ph = ",".join(["?"] * len(tickers))
            clauses.append(f"ticker IN ({ph})")
            params.extend(tickers)
        if as_of_date:
            clauses.append("publish_date <= ?")
            params.append(as_of_date)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM monthly_revenues {where} ORDER BY ticker, rev_month"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn, params=params)

    def load_financials(
        self,
        tickers: Sequence[str] | None = None,
        as_of_date: str | None = None,
    ) -> pd.DataFrame:
        clauses: list[str] = []
        params: list[str] = []
        if tickers:
            ph = ",".join(["?"] * len(tickers))
            clauses.append(f"ticker IN ({ph})")
            params.extend(tickers)
        if as_of_date:
            clauses.append("publish_date <= ?")
            params.append(as_of_date)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM quarterly_financials {where} ORDER BY ticker, fiscal_quarter"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn, params=params)

    def load_macro(
        self,
        series_ids: Sequence[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        clauses: list[str] = []
        params: list[str] = []
        if series_ids:
            ph = ",".join(["?"] * len(series_ids))
            clauses.append(f"series_id IN ({ph})")
            params.extend(series_ids)
        if start_date:
            clauses.append("trade_date >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("trade_date <= ?")
            params.append(end_date)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM macro_series {where} ORDER BY series_id, trade_date"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn, params=params)

    def reset_core_pool(self) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE universe_stocks SET is_core_pool = 0;")

    def load_modeling_frames(self, as_of_date: str | None = None):
        """Return (univ_all, prices_core, chips, revs, fins, macro) consistently across CLI and UI."""
        univ_all = self.load_universe(core_only=False)
        prices = self.load_prices()
        if not univ_all.empty and not prices.empty:
            core_mask = (univ_all["is_core_pool"] == 1) | (univ_all["is_watchlist"] == 1)
            core_tickers = set(univ_all.loc[core_mask, "ticker"].tolist())
            prices_core = prices[prices["ticker"].isin(core_tickers)].copy() if core_tickers else prices
        else:
            prices_core = prices
        chips = self.load_chips()
        revs = self.load_revenues(as_of_date=as_of_date)
        fins = self.load_financials(as_of_date=as_of_date)
        macro = self.load_macro()
        return univ_all, prices_core, chips, revs, fins, macro

    def load_ledger(self, limit: int | None = None, limit_runs: int | None = None) -> pd.DataFrame:
        if limit_runs is not None:
            sql = """
            SELECT * FROM prediction_ledger
            WHERE run_id IN (
                SELECT run_id FROM (
                    SELECT run_id, MAX(created_at) AS mc
                    FROM prediction_ledger
                    GROUP BY run_id
                    ORDER BY mc DESC
                    LIMIT ?
                )
            )
            ORDER BY as_of_date DESC, composite_score DESC
            """
            with self.connect() as conn:
                return pd.read_sql_query(sql, conn, params=[int(limit_runs)])
        lim = f"LIMIT {int(limit)}" if limit else ""
        sql = f"SELECT * FROM prediction_ledger ORDER BY as_of_date DESC, composite_score DESC {lim}"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn)

    def load_outcomes(self) -> pd.DataFrame:
        sql = "SELECT * FROM prediction_outcomes ORDER BY eval_date DESC"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn)

    # --- P2: price observations (raw / adjusted kept separate) -----------------

    def upsert_price_observations(self, rows: Any) -> int:
        """Upsert rows into ``price_observations`` only (never touches ``daily_prices``).

        ``rows`` may be a DataFrame or an iterable of mappings with columns
        ``ticker, trade_date, field, basis, value, source, source_field,
        data_version, adjustment_method, available_at, fetched_at,
        quality_flags_json``. ``field`` must be one of open/high/low/close and
        ``basis`` one of raw/adjusted (ValueError otherwise). NULL/NaN values are
        stored as SQL NULL -- never coerced to 0.
        """
        dicts = _as_row_dicts(rows)
        if not dicts:
            return 0
        records: list[tuple[Any, ...]] = []
        for i, row in enumerate(dicts):
            field = row.get("field")
            if _is_missing(field) or field not in PRICE_OBSERVATION_FIELDS:
                raise ValueError(
                    f"price_observations row {i}: invalid field {field!r}; expected one of {PRICE_OBSERVATION_FIELDS}"
                )
            basis = row.get("basis")
            if _is_missing(basis) or basis not in PRICE_OBSERVATION_BASES:
                raise ValueError(
                    f"price_observations row {i}: invalid basis {basis!r}; expected one of {PRICE_OBSERVATION_BASES}"
                )
            ticker = _required_text(row, "ticker", index=i, table="price_observations")
            trade_date = _required_text(row, "trade_date", index=i, table="price_observations")
            source = _required_text(row, "source", index=i, table="price_observations")
            data_version = _required_text(row, "data_version", index=i, table="price_observations")
            fetched_at = _required_text(row, "fetched_at", index=i, table="price_observations")
            value = _optional_float(row, "value", index=i, table="price_observations")
            source_field = _optional_text(row, "source_field", "") or ""
            adjustment_method = _optional_text(row, "adjustment_method", "unknown") or "unknown"
            available_at = _optional_text(row, "available_at", None)
            if available_at is not None and not available_at.strip():
                available_at = None
            flags = _quality_flags_json(row, index=i, table="price_observations")
            records.append(
                (
                    ticker, trade_date, field, basis, value, source, source_field,
                    data_version, adjustment_method, available_at, fetched_at, flags,
                )
            )
        sql = """
        INSERT INTO price_observations (
            ticker, trade_date, field, basis, value, source, source_field,
            data_version, adjustment_method, available_at, fetched_at, quality_flags_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(ticker, trade_date, field, basis, source, data_version) DO UPDATE SET
            value = excluded.value,
            source_field = excluded.source_field,
            adjustment_method = excluded.adjustment_method,
            available_at = excluded.available_at,
            fetched_at = excluded.fetched_at,
            quality_flags_json = excluded.quality_flags_json
        """
        with self.connect() as conn:
            conn.executemany(sql, records)
        return len(records)

    def load_price_observations(
        self,
        ticker: str | Sequence[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        basis: str | None = None,
        field: str | None = None,
        source: str | None = None,
        data_version: str | None = None,
    ) -> pd.DataFrame:
        """Load observations from ``price_observations`` only (never falls back to ``daily_prices``).

        ``basis`` is never guessed: when it is ``None`` the result contains the
        observations of ALL bases together with the ``basis`` column, and the
        caller must filter explicitly (e.g. ``basis="raw"`` for tradability,
        ``basis="adjusted"`` for return calculations). Invalid ``basis``/``field``
        filter values raise ValueError instead of silently returning nothing.
        """
        clauses: list[str] = []
        params: list[Any] = []
        if ticker is not None:
            tickers = [ticker] if isinstance(ticker, str) else list(ticker)
            if tickers:
                ph = ",".join(["?"] * len(tickers))
                clauses.append(f"ticker IN ({ph})")
                params.extend(tickers)
        if start_date:
            clauses.append("trade_date >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("trade_date <= ?")
            params.append(end_date)
        if basis is not None:
            if basis not in PRICE_OBSERVATION_BASES:
                raise ValueError(f"invalid basis filter {basis!r}; expected one of {PRICE_OBSERVATION_BASES}")
            clauses.append("basis = ?")
            params.append(basis)
        if field is not None:
            if field not in PRICE_OBSERVATION_FIELDS:
                raise ValueError(f"invalid field filter {field!r}; expected one of {PRICE_OBSERVATION_FIELDS}")
            clauses.append("field = ?")
            params.append(field)
        if source:
            clauses.append("source = ?")
            params.append(source)
        if data_version:
            clauses.append("data_version = ?")
            params.append(data_version)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT ticker, trade_date, field, basis, value, source, source_field, "
            "data_version, adjustment_method, available_at, fetched_at, quality_flags_json "
            f"FROM price_observations {where} ORDER BY ticker, trade_date, field, basis, source, data_version"
        )
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn, params=params)

    # --- P2: benchmark series (e.g. TAIEX_TOTAL_RETURN, total-return index) -----

    def upsert_benchmark_series(self, rows: Any) -> int:
        """Upsert rows into ``benchmark_series``.

        Required: ``series_id``, ``trade_date`` (``YYYY-MM-DD``), ``source``,
        ``data_version``, ``fetched_at``. ``value`` may be NULL/NaN (stored as SQL
        NULL, never 0). Price-only index ids (``^TWII``, ``TWII``) are rejected so
        the ex-dividend price index can never be mixed into a total-return series.
        """
        dicts = _as_row_dicts(rows)
        if not dicts:
            return 0
        records: list[tuple[Any, ...]] = []
        for i, row in enumerate(dicts):
            series_id = _required_text(row, "series_id", index=i, table="benchmark_series")
            if series_id in FORBIDDEN_BENCHMARK_SERIES_IDS:
                raise ValueError(
                    f"benchmark_series row {i}: series_id {series_id!r} is a price-only index "
                    "(ex-dividend) and must not be stored as a benchmark series"
                )
            trade_date = validate_iso_date(
                _required_text(row, "trade_date", index=i, table="benchmark_series"),
                what=f"benchmark_series row {i} trade_date",
            )
            source = _required_text(row, "source", index=i, table="benchmark_series")
            data_version = _required_text(row, "data_version", index=i, table="benchmark_series")
            fetched_at = _required_text(row, "fetched_at", index=i, table="benchmark_series")
            value = _optional_float(row, "value", index=i, table="benchmark_series")
            flags = _quality_flags_json(row, index=i, table="benchmark_series")
            records.append((series_id, trade_date, value, source, data_version, fetched_at, flags))
        sql = """
        INSERT INTO benchmark_series (
            series_id, trade_date, value, source, data_version, fetched_at, quality_flags_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(series_id, trade_date, source, data_version) DO UPDATE SET
            value = excluded.value,
            fetched_at = excluded.fetched_at,
            quality_flags_json = excluded.quality_flags_json
        """
        with self.connect() as conn:
            conn.executemany(sql, records)
        return len(records)

    def load_benchmark_series(
        self,
        series_id: str,
        start_date: str | None = None,
        end_date: str | None = None,
        source: str | None = None,
        data_version: str | None = None,
    ) -> pd.DataFrame:
        """Load one benchmark series; ``series_id`` is mandatory (no default, no mixing)."""
        if not isinstance(series_id, str) or not series_id.strip():
            raise ValueError("series_id is required to load benchmark_series rows")
        series_id = series_id.strip()
        if series_id in FORBIDDEN_BENCHMARK_SERIES_IDS:
            raise ValueError(
                f"series_id {series_id!r} is a price-only index and is not a total-return benchmark series"
            )
        clauses = ["series_id = ?"]
        params: list[Any] = [series_id]
        if start_date:
            clauses.append("trade_date >= ?")
            params.append(validate_iso_date(start_date, what="start_date"))
        if end_date:
            clauses.append("trade_date <= ?")
            params.append(validate_iso_date(end_date, what="end_date"))
        if source:
            clauses.append("source = ?")
            params.append(source)
        if data_version:
            clauses.append("data_version = ?")
            params.append(data_version)
        sql = (
            "SELECT series_id, trade_date, value, source, data_version, fetched_at, quality_flags_json "
            f"FROM benchmark_series WHERE {' AND '.join(clauses)} ORDER BY trade_date, source, data_version"
        )
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn, params=params)
