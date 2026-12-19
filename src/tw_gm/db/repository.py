"""SQLite repository for market data, point-in-time financials, and live ledger."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Sequence

import pandas as pd

SCHEMA_PATH = Path(__file__).resolve().with_name("schema.sql")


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
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with self.connect() as conn:
            conn.executescript(sql)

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

    def load_ledger(self, limit: int | None = None) -> pd.DataFrame:
        lim = f"LIMIT {int(limit)}" if limit else ""
        sql = f"SELECT * FROM prediction_ledger ORDER BY as_of_date DESC, composite_score DESC {lim}"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn)

    def load_outcomes(self) -> pd.DataFrame:
        sql = "SELECT * FROM prediction_outcomes ORDER BY eval_date DESC"
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn)
