"""TWSE and TPEx OpenAPI + web JSON clients for market-wide Taiwan stock snapshots."""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

import pandas as pd

from tw_gm.backtest.pit_aligner import infer_revenue_publish_date
from tw_gm.data.base import build_session, parse_tw_number, polite_sleep, roc_to_iso_date

logger = logging.getLogger(__name__)

TWSE_OPENAPI_BASE = "https://openapi.twse.com.tw/v1"
TPEX_OPENAPI_BASE = "https://www.tpex.org.tw/openapi/v1"
TWSE_WEB_BASE = "https://www.twse.com.tw/rwd/zh"


def _is_common_stock_code(code: str) -> bool:
    """Only accept 4-digit Taiwan common stocks (exclude 00xx ETFs and 91xx TDRs)."""
    return len(code) == 4 and code.isdigit() and not code.startswith(("00", "91"))


class TwseTpexClient:
    """Fetches market-wide TWSE & TPEx daily prices, valuations, chips, and monthly revenues."""

    def __init__(self, timeout_sec: int = 15, sleep_sec: float = 0.25) -> None:
        self.session = build_session(timeout_sec=timeout_sec)
        self.timeout_sec = timeout_sec
        self.sleep_sec = sleep_sec

    def _get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        polite_sleep(self.sleep_sec)
        resp = self.session.get(url, params=params, timeout=self.timeout_sec)
        resp.raise_for_status()
        text = resp.text.strip()
        if not text:
            return {}
        try:
            return resp.json()
        except ValueError:
            logger.debug("Non-JSON response from %s (status=%s, len=%d)", url, resp.status_code, len(text))
            return {}

    def fetch_twse_daily_all(self, trade_date: str | None = None) -> pd.DataFrame:
        """Fetch latest TWSE daily quotes (STOCK_DAY_ALL) + valuation (BWIBBU_ALL)."""
        today_str = trade_date or date.today().isoformat()
        rows_price = self._get_json(f"{TWSE_OPENAPI_BASE}/exchangeReport/STOCK_DAY_ALL")
        rows_val = self._get_json(f"{TWSE_OPENAPI_BASE}/exchangeReport/BWIBBU_ALL")

        val_map: dict[str, dict[str, float | None]] = {}
        if isinstance(rows_val, list):
            for r in rows_val:
                code = str(r.get("Code", "")).strip()
                if not code:
                    continue
                val_map[code] = {
                    "pe_ratio": parse_tw_number(r.get("PEratio")),
                    "pb_ratio": parse_tw_number(r.get("PBratio")),
                    "dividend_yield": parse_tw_number(r.get("DividendYield")),
                }

        records: list[dict[str, Any]] = []
        if isinstance(rows_price, list):
            for r in rows_price:
                code = str(r.get("Code", "")).strip()
                if not _is_common_stock_code(code):
                    continue
                close = parse_tw_number(r.get("ClosingPrice"))
                if close is None or close <= 0:
                    continue
                d_str = r.get("Date")
                iso_date = roc_to_iso_date(d_str) if d_str else today_str
                if len(iso_date) != 10:
                    iso_date = today_str
                val = val_map.get(code, {})
                records.append(
                    {
                        "ticker": code,
                        "name": str(r.get("Name", "")).strip(),
                        "market": "TWSE",
                        "trade_date": iso_date,
                        "open": parse_tw_number(r.get("OpeningPrice")) or close,
                        "high": parse_tw_number(r.get("HighestPrice")) or close,
                        "low": parse_tw_number(r.get("LowestPrice")) or close,
                        "close": close,
                        "volume": parse_tw_number(r.get("TradeVolume")) or 0.0,
                        "turnover_twd": parse_tw_number(r.get("TradeValue")) or 0.0,
                        "pe_ratio": val.get("pe_ratio"),
                        "pb_ratio": val.get("pb_ratio"),
                        "dividend_yield": val.get("dividend_yield"),
                    }
                )
        return pd.DataFrame(records)

    def fetch_tpex_daily_all(self, trade_date: str | None = None) -> pd.DataFrame:
        """Fetch latest TPEx OTC daily quotes and PE/PB/DividendYield."""
        today_str = trade_date or date.today().isoformat()
        rows_price = self._get_json(f"{TPEX_OPENAPI_BASE}/tpex_mainboard_daily_close_quotes")
        rows_val = self._get_json(f"{TPEX_OPENAPI_BASE}/tpex_mainboard_peratio_analysis")

        val_map: dict[str, dict[str, float | None]] = {}
        if isinstance(rows_val, list):
            for r in rows_val:
                code = str(r.get("SecuritiesCompanyCode", "")).strip()
                if not code:
                    continue
                val_map[code] = {
                    "pe_ratio": parse_tw_number(r.get("PriceEarningRatio")),
                    "pb_ratio": parse_tw_number(r.get("PriceBookRatio")),
                    "dividend_yield": parse_tw_number(r.get("YieldRatio")),
                }

        records: list[dict[str, Any]] = []
        if isinstance(rows_price, list):
            for r in rows_price:
                code = str(r.get("SecuritiesCompanyCode", "")).strip()
                if not _is_common_stock_code(code):
                    continue
                close = parse_tw_number(r.get("Close"))
                if close is None or close <= 0:
                    continue
                d_str = r.get("Date")
                iso_date = roc_to_iso_date(d_str) if d_str else today_str
                if len(iso_date) != 10:
                    iso_date = today_str
                val = val_map.get(code, {})
                shares = parse_tw_number(r.get("TradingShares")) or 0.0
                amt = parse_tw_number(r.get("TransactionAmount")) or (shares * close)
                records.append(
                    {
                        "ticker": code,
                        "name": str(r.get("CompanyName", "")).strip(),
                        "market": "TPEx",
                        "trade_date": iso_date,
                        "open": parse_tw_number(r.get("Open")) or close,
                        "high": parse_tw_number(r.get("High")) or close,
                        "low": parse_tw_number(r.get("Low")) or close,
                        "close": close,
                        "volume": shares,
                        "turnover_twd": amt,
                        "pe_ratio": val.get("pe_ratio"),
                        "pb_ratio": val.get("pb_ratio"),
                        "dividend_yield": val.get("dividend_yield"),
                    }
                )
        return pd.DataFrame(records)

    def fetch_twse_institutional_date(self, trade_date: str) -> pd.DataFrame:
        """Fetch TWSE T86 three-institutional net buy/sell for YYYY-MM-DD."""
        ymd = trade_date.replace("-", "")
        data = self._get_json(
            f"{TWSE_WEB_BASE}/fund/T86",
            params={"response": "json", "date": ymd, "selectType": "ALLBUT0999"},
        )
        if not isinstance(data, dict) or data.get("stat") != "OK":
            return pd.DataFrame()
        rows = data.get("data", [])
        fields = data.get("fields", [])
        if not rows or not fields:
            return pd.DataFrame()

        # Identify columns robustly by Chinese header (exact match first, then substring)
        def find_col(exact_names: tuple[str, ...], substr: str, default_idx: int) -> int:
            for idx, name in enumerate(fields):
                if str(name).strip() in exact_names:
                    return idx
            for idx, name in enumerate(fields):
                if substr in str(name):
                    return idx
            return default_idx

        idx_code = 0
        idx_foreign = find_col(("外陸資買賣超股數(不含外資自營商)",), "外陸資買賣超股數(不含外資自營商)", 4)
        idx_trust = find_col(("投信買賣超股數",), "投信買賣超股數", 10)
        idx_dealer = find_col(("自營商買賣超股數",), "自營商買賣超股數", 11)

        records = []
        for r in rows:
            code = str(r[idx_code]).strip()
            if not _is_common_stock_code(code):
                continue
            records.append(
                {
                    "ticker": code,
                    "trade_date": trade_date,
                    "foreign_net": parse_tw_number(r[idx_foreign]) or 0.0,
                    "trust_net": parse_tw_number(r[idx_trust]) or 0.0,
                    "dealer_net": parse_tw_number(r[idx_dealer]) or 0.0,
                }
            )
        return pd.DataFrame(records)

    def fetch_twse_margin_date(self, trade_date: str) -> pd.DataFrame:
        """Fetch TWSE MI_MARGN margin & short balances for YYYY-MM-DD."""
        ymd = trade_date.replace("-", "")
        data = self._get_json(
            f"{TWSE_WEB_BASE}/marginTrading/MI_MARGN",
            params={"response": "json", "date": ymd, "selectType": "ALL"},
        )
        if not isinstance(data, dict) or data.get("stat") != "OK":
            return pd.DataFrame()

        tables = data.get("tables", [])
        stock_table = None
        for t in tables:
            if "融資融券彙總" in str(t.get("title", "")) or len(t.get("data", [])) > 50:
                stock_table = t
                break
        if not stock_table:
            return pd.DataFrame()

        records = []
        for r in stock_table.get("data", []):
            if len(r) < 13:
                continue
            code = str(r[0]).strip()
            if not _is_common_stock_code(code):
                continue
            prev_margin = parse_tw_number(r[5]) or 0.0
            curr_margin = parse_tw_number(r[6]) or 0.0
            curr_short = parse_tw_number(r[12]) or 0.0
            records.append(
                {
                    "ticker": code,
                    "trade_date": trade_date,
                    "margin_balance": curr_margin,
                    "margin_change": curr_margin - prev_margin,
                    "short_balance": curr_short,
                }
            )
        return pd.DataFrame(records)

    def fetch_twse_day_trade_date(self, trade_date: str) -> pd.DataFrame:
        """Fetch TWSE TWTB4U day-trading statistics for YYYY-MM-DD."""
        ymd = trade_date.replace("-", "")
        data = self._get_json(
            f"{TWSE_WEB_BASE}/afterTrading/TWTB4U",
            params={"response": "json", "date": ymd},
        )
        if not isinstance(data, dict) or data.get("stat") != "OK":
            return pd.DataFrame()
        tables = data.get("tables", [])
        target = None
        for t in tables:
            title = str(t.get("title", ""))
            fields = [str(f) for f in t.get("fields", [])]
            if ("當日沖銷" in title or any("當日沖銷交易成交股數" in f for f in fields)) and t.get("data"):
                target = t
                break
        if target is None:
            target = tables[1] if len(tables) > 1 else (tables[0] if tables else None)
        if not target:
            return pd.DataFrame()
        t_fields = [str(f) for f in target.get("fields", [])]
        dt_vol_idx = 3
        for idx, name in enumerate(t_fields):
            if "當日沖銷交易成交股數" in name:
                dt_vol_idx = idx
                break
        records = []
        for r in target.get("data", []):
            if len(r) <= dt_vol_idx:
                continue
            code = str(r[0]).strip()
            if not _is_common_stock_code(code):
                continue
            dt_vol = parse_tw_number(r[dt_vol_idx]) or 0.0
            records.append(
                {
                    "ticker": code,
                    "trade_date": trade_date,
                    "day_trade_vol": dt_vol,
                }
            )
        return pd.DataFrame(records)

    def fetch_monthly_revenue_all(self) -> pd.DataFrame:
        """Fetch latest market-wide TWSE + TPEx monthly revenue from OpenAPI."""
        records: list[dict[str, Any]] = []
        endpoints = [
            f"{TWSE_OPENAPI_BASE}/opendata/t187ap05_L",
            f"{TPEX_OPENAPI_BASE}/mopsfin_t187ap05_O",
        ]
        for url in endpoints:
            try:
                rows = self._get_json(url)
            except Exception as exc:
                logger.warning("Failed fetching monthly revenue from %s: %s", url, exc)
                continue
            if not isinstance(rows, list):
                continue
            for r in rows:
                code = str(r.get("公司代號", "")).strip()
                if not _is_common_stock_code(code):
                    continue
                ym = str(r.get("資料年月", "")).strip()
                # Format is ROC YYYMM e.g. '11510' or '11305'
                if len(ym) == 5 and ym.isdigit():
                    year = int(ym[:3]) + 1911
                    month = int(ym[3:5])
                elif len(ym) == 6 and ym.isdigit():
                    year = int(ym[:4])
                    month = int(ym[4:6])
                else:
                    continue
                rev_month = f"{year:04d}-{month:02d}"
                rev_thousand = parse_tw_number(r.get("營業收入-當月營收"))
                if rev_thousand is None:
                    continue
                records.append(
                    {
                        "ticker": code,
                        "rev_month": rev_month,
                        "publish_date": infer_revenue_publish_date(rev_month),
                        "revenue": rev_thousand * 1000.0,  # 千元 -> 元，與 FinMind 單位統一
                        "yoy_pct": parse_tw_number(r.get("營業收入-去年同月增減(%)")),
                        "mom_pct": parse_tw_number(r.get("營業收入-上月比較增減(%)")),
                    }
                )
        return pd.DataFrame(records)

    @staticmethod
    def latest_tw_weekday(ref: date | None = None) -> str:
        d = ref or datetime.now().date()
        while d.weekday() >= 5:
            d = date.fromordinal(d.toordinal() - 1)
        return d.isoformat()
