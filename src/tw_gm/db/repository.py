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
