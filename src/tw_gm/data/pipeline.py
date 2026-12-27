"""Two-stage universe funnel and incremental synchronization pipeline."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Dict

import pandas as pd

from tw_gm.config import AppConfig
from tw_gm.data.finmind_client import FinMindClient, FinMindRateLimitError
from tw_gm.data.twse_tpex import TwseTpexClient
from tw_gm.data.us_macro import UsMacroClient
from tw_gm.db.repository import MarketRepository

logger = logging.getLogger(__name__)


class DataPipeline:
    """Orchestrates Stage-1 market screening and Stage-2 core historical/daily sync."""

    def __init__(self, cfg: AppConfig, repo: MarketRepository) -> None:
        self.cfg = cfg
        self.repo = repo
        self.twse = TwseTpexClient(
            timeout_sec=cfg.data.request_timeout_sec,
            sleep_sec=cfg.data.twse_sleep_sec,
        )
        self.finmind = FinMindClient(
            token=cfg.data.finmind_token,
            timeout_sec=cfg.data.request_timeout_sec,
            sleep_sec=cfg.data.finmind_sleep_sec,
        )
        self.macro = UsMacroClient(
            fallback=cfg.macro_fallback,
            timeout_sec=cfg.data.request_timeout_sec,
        )

    def sync_all(
        self,
        backfill_finmind: bool = True,
        max_finmind_tickers: int = 80,
        full_refresh: bool = False,
        refresh_universe: bool = True,
    ) -> Dict[str, int]:
        """Run full incremental sync: market screen -> core pool -> US/macro -> chips/financials.

        When ``refresh_universe`` is False, the existing ``universe_stocks`` rows are
        kept as-is (no ``_build_universe`` rebuild and no ``_seed_universe_from_config``
        seeding); the latest market snapshot is still filtered by the existing core
        pool (``core_only=True``) and upserted into ``daily_prices``. Defaults to True
        (previous behaviour).
        """
        stats: Dict[str, int] = {}
        start_hist = (date.today() - timedelta(days=365 * self.cfg.data.history_years)).isoformat()

        # 1. Stage-1: Market-wide TWSE + TPEx snapshot & two-stage funnel universe selection
        twse_df = pd.DataFrame()
        tpex_df = pd.DataFrame()
        try:
            twse_df = self.twse.fetch_twse_daily_all()
        except Exception as exc:
            logger.warning("TWSE daily snapshot failed: %s", exc)
        try:
            tpex_df = self.twse.fetch_tpex_daily_all()
        except Exception as exc:
            logger.warning("TPEx daily snapshot failed: %s", exc)

        mkt_df = pd.concat([twse_df, tpex_df], ignore_index=True)
        if not mkt_df.empty:
            stats["market_snapshot_rows"] = len(mkt_df)
            if refresh_universe:
                self._build_universe(mkt_df)
            price_cols = [
                "ticker", "trade_date", "open", "high", "low", "close",
                "volume", "turnover_twd", "pe_ratio", "pb_ratio", "dividend_yield",
            ]
            # Filter to core pool + watchlist before storing daily snapshot
            univ = self.repo.load_universe(core_only=True)
            core_set = set(univ["ticker"].tolist()) if not univ.empty else set()
            core_snap = mkt_df[mkt_df["ticker"].isin(core_set)][price_cols]
            self.repo.upsert_dataframe("daily_prices", core_snap, ["ticker", "trade_date"])
        else:
            # Ensure at least sector-mapped & watchlist tickers exist in universe
            if refresh_universe:
                self._seed_universe_from_config()

        univ = self.repo.load_universe(core_only=True)
        core_pairs = list(zip(univ["ticker"].tolist(), univ["market"].tolist()))
        core_tickers = univ["ticker"].tolist()
        stats["core_pool_size"] = len(core_tickers)

        # 2. US & Macro series (check each symbol individually so new symbols like MU get full backfill)
        from tw_gm.data.us_macro import US_MACRO_SYMBOLS

        existing_macro = self.repo.load_macro(series_ids=US_MACRO_SYMBOLS)
        counts_by_sym = (
            existing_macro.groupby("series_id")["trade_date"].count().to_dict()
            if not existing_macro.empty
            else {}
        )
        max_by_sym = (
            existing_macro.groupby("series_id")["trade_date"].max().to_dict()
            if not existing_macro.empty
            else {}
        )
        need_backfill = [s for s in US_MACRO_SYMBOLS if full_refresh or counts_by_sym.get(s, 0) < 60]
        need_inc = [s for s in US_MACRO_SYMBOLS if s not in need_backfill]

        total_macro_rows = 0
        if need_backfill:
            try:
                bf_df = self.macro.fetch_yfinance_macro(start_date=start_hist, symbols=need_backfill)
                total_macro_rows += self.repo.upsert_dataframe("macro_series", bf_df, ["series_id", "trade_date"])
                logger.info("Backfilled %d rows for symbols: %s", len(bf_df), need_backfill)
            except Exception as exc:
                logger.warning("US macro backfill failed for %s: %s", need_backfill, exc)

        if need_inc:
            inc_start = (
                date.fromisoformat(min(str(max_by_sym[s]) for s in need_inc)) - timedelta(days=7)
            ).isoformat()
            try:
                inc_df = self.macro.fetch_yfinance_macro(start_date=inc_start, symbols=need_inc)
                total_macro_rows += self.repo.upsert_dataframe("macro_series", inc_df, ["series_id", "trade_date"])
            except Exception as exc:
                logger.warning("US macro incremental sync failed: %s", exc)
        stats["macro_rows"] = total_macro_rows

        tw_hist = self.macro.load_taiwan_macro_history(max_date=date.today().isoformat())
        if not tw_hist.empty:
            self.repo.upsert_dataframe("macro_series", tw_hist, ["series_id", "trade_date"])

        tw_macro = self.macro.fetch_taiwan_macro_snapshot()
        if not tw_macro.empty:
            self.repo.upsert_dataframe("macro_series", tw_macro, ["series_id", "trade_date"])

        # 3. Historical daily OHLCV backfill via yfinance (fast batch)
        latest_price_dt = self.repo.get_latest_date("daily_prices")
        yf_start = start_hist if (full_refresh or not latest_price_dt) else (
            date.fromisoformat(latest_price_dt) - timedelta(days=10)
        ).isoformat()
        # Check if we actually have multi-year history yet
        if not full_refresh:
            existing_prices = self.repo.load_prices(tickers=core_tickers[:5])
            if existing_prices.empty or existing_prices["trade_date"].nunique() < 60:
                yf_start = start_hist

        try:
            hist_prices = self.macro.fetch_tw_stock_history_yf(core_pairs, start_date=yf_start)
            if not hist_prices.empty:
                # Preserve exact TWSE PE/PB/DY where already present by avoiding overwriting non-nulls
                self._merge_upsert_prices(hist_prices)
            stats["hist_price_rows"] = len(hist_prices)
        except Exception as exc:
            logger.warning("yfinance Taiwan price backfill failed: %s", exc)
            stats["hist_price_rows"] = 0

        # 4. Market-wide latest monthly revenue (TWSE + TPEx OpenAPI)
        try:
            rev_df = self.twse.fetch_monthly_revenue_all()
            if not rev_df.empty:
                rev_core = rev_df[rev_df["ticker"].isin(set(core_tickers))]
                stats["latest_rev_rows"] = self.repo.upsert_dataframe(
                    "monthly_revenues", rev_core, ["ticker", "rev_month"]
                )
        except Exception as exc:
            logger.warning("Monthly revenue OpenAPI failed: %s", exc)

        # 5. Latest TWSE daily chips (institutional + margin + day trade)
        latest_dt = mkt_df["trade_date"].max() if not mkt_df.empty else TwseTpexClient.latest_tw_weekday()
        stats["twse_chips_rows"] = self._sync_twse_chips_day(latest_dt, set(core_tickers))

        # 6. FinMind historical backfill for chips, revenues, and quarterly financials
        if backfill_finmind:
            stats["finmind_tickers_synced"] = self._sync_finmind_core(
                core_tickers,
                start_date=start_hist,
                max_tickers=max_finmind_tickers,
                force_refresh=full_refresh,
            )

        return stats

    def _build_universe(self, mkt_df: pd.DataFrame) -> None:
        ticker_sector = self.cfg.ticker_to_sector()
        watchlist = set(self.cfg.universe.watchlist)
        mapped_tickers = set(ticker_sector.keys())

        # Stage-1 screen: liquid & normal price, plus always keep mapped sector leaders & watchlist
        eligible = mkt_df[
            (
                (mkt_df["turnover_twd"] >= self.cfg.universe.min_avg_turnover_twd)
                & (mkt_df["close"] >= self.cfg.universe.min_price_twd)
            )
            | mkt_df["ticker"].isin(watchlist | mapped_tickers)
        ].copy()

        eligible = eligible.sort_values("turnover_twd", ascending=False)
        priority = eligible[eligible["ticker"].isin(watchlist | mapped_tickers)]
        others = eligible[~eligible["ticker"].isin(watchlist | mapped_tickers)]
        remaining_slots = max(0, self.cfg.universe.max_core_pool - len(priority))
        selected = pd.concat([priority, others.head(remaining_slots)], ignore_index=True).drop_duplicates("ticker")

        now_str = datetime.now().isoformat(timespec="seconds")
        univ_df = pd.DataFrame(
            {
                "ticker": selected["ticker"],
                "name": selected["name"],
                "market": selected["market"],
                "sector_key": selected["ticker"].map(lambda t: ticker_sector.get(t, "other")),
                "is_core_pool": 1,
                "is_watchlist": selected["ticker"].map(lambda t: 1 if t in watchlist else 0),
                "is_attention": 0,
                "updated_at": now_str,
            }
        )
        # Reset stale core_pool flags so dropped tickers don't inflate the pool past max_core_pool
        with self.repo.connect() as conn:
            conn.execute("UPDATE universe_stocks SET is_core_pool = 0")
        self.repo.upsert_dataframe("universe_stocks", univ_df, ["ticker"])

    def _seed_universe_from_config(self) -> None:
        ticker_sector = self.cfg.ticker_to_sector()
        watchlist = set(self.cfg.universe.watchlist)
        all_t = sorted(set(ticker_sector.keys()) | watchlist)
        now_str = datetime.now().isoformat(timespec="seconds")
        univ_df = pd.DataFrame(
            {
                "ticker": all_t,
                "name": all_t,
                "market": "TWSE",
                "sector_key": [ticker_sector.get(t, "other") for t in all_t],
                "is_core_pool": 1,
                "is_watchlist": [1 if t in watchlist else 0 for t in all_t],
                "is_attention": 0,
                "updated_at": now_str,
            }
        )
        self.repo.upsert_dataframe("universe_stocks", univ_df, ["ticker"])

    def _merge_upsert_prices(self, new_df: pd.DataFrame) -> None:
        existing = self.repo.load_prices(
            tickers=new_df["ticker"].unique().tolist(),
            start_date=new_df["trade_date"].min(),
        )
        if not existing.empty:
            val_cols = existing[["ticker", "trade_date", "pe_ratio", "pb_ratio", "dividend_yield"]].dropna(
                how="all", subset=["pe_ratio", "pb_ratio", "dividend_yield"]
            )
            if not val_cols.empty:
                merged = new_df.drop(columns=["pe_ratio", "pb_ratio", "dividend_yield"]).merge(
                    val_cols, on=["ticker", "trade_date"], how="left"
                )
                new_df = merged
        self.repo.upsert_dataframe("daily_prices", new_df, ["ticker", "trade_date"])

    def _sync_twse_chips_day(self, trade_date: str, core_set: set[str]) -> int:
        try:
            inst = self.twse.fetch_twse_institutional_date(trade_date)
        except Exception as exc:
            logger.warning("TWSE T86 fetch failed: %s", exc)
            inst = pd.DataFrame()

        try:
            margin = self.twse.fetch_twse_margin_date(trade_date)
        except Exception as exc:
            logger.warning("TWSE MI_MARGN fetch failed: %s", exc)
            margin = pd.DataFrame()

        try:
            dt = self.twse.fetch_twse_day_trade_date(trade_date)
        except Exception as exc:
            logger.warning("TWSE TWTB4U fetch failed: %s", exc)
            dt = pd.DataFrame()

        if inst.empty and margin.empty:
            return 0

        base = inst if not inst.empty else margin[["ticker", "trade_date"]].copy()
        if not margin.empty and not inst.empty:
            base = base.merge(margin, on=["ticker", "trade_date"], how="outer")
        elif not margin.empty:
            base = margin

        for col in ["foreign_net", "trust_net", "dealer_net", "margin_change"]:
            if col not in base.columns:
                base[col] = 0.0
        for col in ["margin_balance", "short_balance"]:
            if col not in base.columns:
                base[col] = None

        if not dt.empty:
            prices = self.repo.load_prices(start_date=trade_date, end_date=trade_date)
            if not prices.empty:
                dt = dt.merge(prices[["ticker", "volume"]], on="ticker", how="left")
                dt["day_trade_ratio"] = (dt["day_trade_vol"] / dt["volume"].replace(0, pd.NA)) * 100.0
                base = base.merge(dt[["ticker", "trade_date", "day_trade_ratio"]], on=["ticker", "trade_date"], how="left")
        if "day_trade_ratio" not in base.columns:
            base["day_trade_ratio"] = None
        base["gov_bank_est_net"] = 0.0

        base = base[base["ticker"].isin(core_set)]
        cols = [
            "ticker", "trade_date", "foreign_net", "trust_net", "dealer_net",
            "margin_balance", "margin_change", "short_balance", "day_trade_ratio", "gov_bank_est_net",
        ]
        return self.repo.upsert_chips_preserve_existing(base[cols])

    def _sync_finmind_core(
        self,
        tickers: list[str],
        start_date: str,
        max_tickers: int,
        force_refresh: bool = False,
    ) -> int:
        # Prioritize watchlist and mapped sector tickers first
        watchlist = set(self.cfg.universe.watchlist)
        mapped = set(self.cfg.ticker_to_sector().keys())
        ordered = [t for t in tickers if t in watchlist] + [
            t for t in tickers if t in mapped and t not in watchlist
        ] + [t for t in tickers if t not in mapped and t not in watchlist]

        # Incrementally prioritize tickers with missing or stale quarterly financials
        existing_fin = self.repo.load_financials()
        today = date.today()
        # Most recent statutory filing quarter expected by today
        if (today.month, today.day) >= (11, 15):
            expected_q = f"{today.year}Q3"
        elif (today.month, today.day) >= (8, 15):
            expected_q = f"{today.year}Q2"
        elif (today.month, today.day) >= (5, 16):
            expected_q = f"{today.year}Q1"
        elif (today.month, today.day) >= (4, 1):
            expected_q = f"{today.year - 1}Q4"
        else:
            expected_q = f"{today.year - 1}Q3"

        if not force_refresh and not existing_fin.empty:
            max_q_by_ticker = existing_fin.groupby("ticker")["fiscal_quarter"].max().to_dict()
            up_to_date = {t for t, q in max_q_by_ticker.items() if str(q) >= expected_q}
        else:
            up_to_date = set()

        targets = [t for t in ordered if t not in up_to_date][:max_tickers]
        if not targets:
            targets = ordered[: min(15, max_tickers)]

        count = 0
        for t in targets:
            try:
                fin_df = self.finmind.fetch_quarterly_financials(t, start_date)
                if not fin_df.empty:
                    self.repo.upsert_dataframe("quarterly_financials", fin_df, ["ticker", "fiscal_quarter"])

                rev_df = self.finmind.fetch_month_revenue(t, start_date)
                if not rev_df.empty:
                    self.repo.upsert_dataframe("monthly_revenues", rev_df, ["ticker", "rev_month"])

                inst_df = self.finmind.fetch_institutional(t, start_date)
                margin_df = self.finmind.fetch_margin(t, start_date)
                if not inst_df.empty:
                    merged = inst_df.merge(
                        margin_df if not margin_df.empty else pd.DataFrame(columns=["ticker", "trade_date", "margin_balance", "margin_change", "short_balance"]),
                        on=["ticker", "trade_date"],
                        how="left",
                    )
                    merged["day_trade_ratio"] = None
                    merged["gov_bank_est_net"] = 0.0
                    self.repo.upsert_chips_preserve_existing(merged)
                count += 1
            except FinMindRateLimitError as exc:
                logger.warning("Stopping FinMind backfill early due to rate limit: %s", exc)
                break
            except Exception as exc:
                logger.warning("FinMind sync failed for %s: %s", t, exc)
        return count
