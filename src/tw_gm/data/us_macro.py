"""US market linkages, FX hot-money, TAIEX benchmark, and Taiwan macro indicators."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Iterable

import pandas as pd
import yfinance as yf

from tw_gm.config import MacroFallbackConfig
from tw_gm.data.base import build_session

logger = logging.getLogger(__name__)

US_MACRO_SYMBOLS = [
    "^SOX",    # Philadelphia Semiconductor Index
    "^IXIC",   # NASDAQ Composite
    "^GSPC",   # S&P 500
    "^VIX",    # CBOE Volatility Index
    "^TNX",    # US 10-Year Treasury Yield (x10 in Yahoo, i.e. 4.25 -> 4.25)
    "NVDA",    # AI Anchor
    "TSM",     # TSMC ADR
    "MU",      # Micron Technology (Memory Anchor)
    "XLF",     # US Financials ETF
    "CL=F",    # Crude Oil Futures
    "TWD=X",   # USD/TWD Exchange Rate
    "^TWII",   # TAIEX Index
    "0050.TW", # Yuanta Taiwan Top 50 ETF
]


class UsMacroClient:
    """Fetches US/FX/TAIEX series via yfinance and Taiwan macro indicators with fallback."""

    def __init__(self, fallback: MacroFallbackConfig, timeout_sec: int = 15) -> None:
        self.fallback = fallback
        self.session = build_session(timeout_sec=timeout_sec)

    def fetch_yfinance_macro(
        self,
        start_date: str,
        end_date: str | None = None,
        symbols: list[str] | None = None,
    ) -> pd.DataFrame:
        """Download daily close series for US indices, FX, and TAIEX/0050."""
        target_symbols = list(symbols) if symbols else list(US_MACRO_SYMBOLS)
        if not target_symbols:
            return pd.DataFrame(columns=["series_id", "trade_date", "value"])
        end_dt = end_date or (date.today() + timedelta(days=1)).isoformat()
        raw = yf.download(
            tickers=target_symbols,
            start=start_date,
            end=end_dt,
            progress=False,
            auto_adjust=True,
            threads=True,
        )
        if raw is None or raw.empty:
            return pd.DataFrame(columns=["series_id", "trade_date", "value"])

        close = raw["Close"] if "Close" in raw else raw
        if isinstance(close, pd.Series):
            sym_name = target_symbols[0] if len(target_symbols) == 1 else str(close.name or "UNKNOWN")
            close = close.to_frame(name=sym_name)

        records: list[dict[str, object]] = []
        for col in close.columns:
            s = close[col].dropna()
            for dt, val in s.items():
                dt_str = pd.Timestamp(dt).strftime("%Y-%m-%d")
                v = float(val)
                # Yahoo ^TNX is quoted in percent (e.g. 4.25 means 4.25%) -> store decimal 0.0425
                if col == "^TNX" and v > 1.0:
                    v = v / 100.0
                records.append({"series_id": str(col), "trade_date": dt_str, "value": v})
        return pd.DataFrame(records)

    def fetch_tw_stock_history_yf(
        self,
        ticker_market_pairs: Iterable[tuple[str, str]],
        start_date: str,
        end_date: str | None = None,
        batch_size: int = 40,
    ) -> pd.DataFrame:
        """Fast multi-year OHLCV backfill from yfinance using .TW / .TWO suffixes."""
        pairs = list(ticker_market_pairs)
        if not pairs:
            return pd.DataFrame()
        end_dt = end_date or (date.today() + timedelta(days=1)).isoformat()

        yf_to_code: dict[str, str] = {}
        for code, market in pairs:
            suffix = ".TWO" if market.upper() == "TPEX" else ".TW"
            yf_to_code[f"{code}{suffix}"] = code

        yf_tickers = list(yf_to_code.keys())
        all_rows: list[dict[str, object]] = []

        for i in range(0, len(yf_tickers), batch_size):
            batch = yf_tickers[i : i + batch_size]
            try:
                data = yf.download(
                    tickers=batch,
                    start=start_date,
                    end=end_dt,
                    progress=False,
                    auto_adjust=True,
                    group_by="ticker",
                    threads=True,
                )
            except Exception as exc:
                logger.warning("yfinance batch failed: %s", exc)
                continue
            if data is None or data.empty:
                continue

            if len(batch) == 1:
                sym = batch[0]
                code = yf_to_code[sym]
                all_rows.extend(_extract_ohlcv(code, data))
            else:
                for sym in batch:
                    if sym not in data.columns.get_level_values(0):
                        continue
                    sub = data[sym].dropna(subset=["Close"])
                    if sub.empty:
                        continue
                    all_rows.extend(_extract_ohlcv(yf_to_code[sym], sub))

        return pd.DataFrame(all_rows)

    def fetch_taiwan_macro_snapshot(self, as_of_date: str | None = None) -> pd.DataFrame:
        """Fetch live Taiwan NDC business indicator only when verified from official source.

        Never writes hardcoded fallback defaults (M1B/M2/policy_rate/NDC) into macro_series
        as if they were actual observations.
        """
        dt = as_of_date or date.today().isoformat()
        rows: list[dict[str, object]] = []

        # Attempt NDC OpenData CSV if reachable; skip cleanly when unavailable
        try:
            url = "https://ws.ndc.gov.tw/Download.ashx?u=LzAwMS9hZG1pbmlzdHJhdG9yLzEwL3JlbGZpbGUvNTc4MS82MzkyL2JmN2I0ZDAwLWI3YjctNGJjYi04MmE2LTBhMzU3YjNlM2Y0Zi5jc3Y=&n=5pmv5rCj5oyH5qiZ5YiG5pW4LnRtcA=="
            resp = self.session.get(url, timeout=8)
            if resp.status_code == 200 and "景氣對策信號" in resp.text:
                lines = [ln for ln in resp.text.splitlines() if ln.strip()]
                if len(lines) > 1:
                    last_parts = lines[-1].split(",")
                    val = float(last_parts[-1])
                    if 9 <= val <= 45:
                        rows.append({"series_id": "TW_NDC_SCORE", "trade_date": dt, "value": float(val)})
        except Exception as exc:
            logger.warning("NDC live macro fetch unavailable (not writing fallback defaults): %s", exc)

        if not rows:
            logger.info("No live Taiwan macro snapshot fetched; fallback values remain config-only and flagged.")
        return pd.DataFrame(rows, columns=["series_id", "trade_date", "value"])

    @staticmethod
    def load_taiwan_macro_history(csv_path: str | None = None, max_date: str | None = None) -> pd.DataFrame:
        """Load editable monthly Taiwan macro history CSV, excluding future dates (> max_date)."""
        from pathlib import Path
        from tw_gm.config import PROJECT_ROOT

        cutoff = max_date or date.today().isoformat()
        p = Path(csv_path) if csv_path else (PROJECT_ROOT / "config" / "tw_macro_history.csv")
        if not p.is_file():
            return pd.DataFrame(columns=["series_id", "trade_date", "value"])
        df = pd.read_csv(p, comment="#")
        if df.empty or "trade_date" not in df.columns:
            return pd.DataFrame(columns=["series_id", "trade_date", "value"])
        mapping = {
            "ndc_score": "TW_NDC_SCORE",
            "m1b_yoy": "TW_M1B_YOY",
            "m2_yoy": "TW_M2_YOY",
            "policy_rate": "TW_POLICY_RATE",
        }
        rows: list[dict[str, object]] = []
        for r in df.itertuples(index=False):
            dt = str(r.trade_date).strip()
            if dt > cutoff:
                continue
            for col, sid in mapping.items():
                val = getattr(r, col, None)
                if val is not None and pd.notna(val):
                    rows.append({"series_id": sid, "trade_date": dt, "value": float(val)})
        return pd.DataFrame(rows)


def _extract_ohlcv(code: str, df: pd.DataFrame) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for dt, r in df.iterrows():
        close = r.get("Close")
        if pd.isna(close) or float(close) <= 0:
            continue
        vol = float(r.get("Volume")) if pd.notna(r.get("Volume")) else 0.0
        c = float(close)
        rows.append(
            {
                "ticker": code,
                "trade_date": pd.Timestamp(dt).strftime("%Y-%m-%d"),
                "open": float(r.get("Open")) if pd.notna(r.get("Open")) else c,
                "high": float(r.get("High")) if pd.notna(r.get("High")) else c,
                "low": float(r.get("Low")) if pd.notna(r.get("Low")) else c,
                "close": c,
                "volume": vol,
                "turnover_twd": vol * c,
                "pe_ratio": None,
                "pb_ratio": None,
                "dividend_yield": None,
            }
        )
    return rows
