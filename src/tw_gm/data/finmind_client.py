"""FinMind REST API client for historical Taiwan chips, revenues, and quarterly financials."""

from __future__ import annotations

import logging
from typing import Any

import pandas as pd

from tw_gm.backtest.pit_aligner import (
    date_to_fiscal_quarter,
    infer_financial_publish_date,
    infer_revenue_publish_date,
)
from tw_gm.data.base import build_session, polite_sleep

logger = logging.getLogger(__name__)

FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"


class FinMindRateLimitError(RuntimeError):
    """Raised when FinMind free hourly quota is reached."""


class FinMindClient:
    """Lightweight REST client for FinMind v4 datasets (works with or without token)."""

    def __init__(
        self,
        token: str = "",
        timeout_sec: int = 15,
        sleep_sec: float = 0.35,
    ) -> None:
        self.token = token.strip()
        self.session = build_session(timeout_sec=timeout_sec)
        self.timeout_sec = timeout_sec
        self.sleep_sec = sleep_sec

    def _query(
        self,
        dataset: str,
        data_id: str,
        start_date: str,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        polite_sleep(self.sleep_sec)
        params: dict[str, Any] = {
            "dataset": dataset,
            "data_id": data_id,
            "start_date": start_date,
        }
        if end_date:
            params["end_date"] = end_date
        if self.token:
            params["token"] = self.token

        resp = self.session.get(FINMIND_URL, params=params, timeout=self.timeout_sec)
        if resp.status_code == 402 or resp.status_code == 429:
            raise FinMindRateLimitError(f"FinMind rate limit ({resp.status_code}) on {dataset}/{data_id}")
        resp.raise_for_status()
        payload = resp.json()
        msg = str(payload.get("msg", ""))
        if payload.get("status") != 200:
            if "limit" in msg.lower() or "token" in msg.lower() or "upper" in msg.lower():
                raise FinMindRateLimitError(msg)
            logger.debug("FinMind non-200 for %s/%s: %s", dataset, data_id, msg)
            return pd.DataFrame()
        data = payload.get("data", [])
        return pd.DataFrame(data) if data else pd.DataFrame()

    def fetch_institutional(self, ticker: str, start_date: str) -> pd.DataFrame:
        df = self._query("TaiwanStockInstitutionalInvestorsBuySell", ticker, start_date)
        if df.empty:
            return pd.DataFrame()
        df["net"] = pd.to_numeric(df["buy"], errors="coerce").fillna(0) - pd.to_numeric(
            df["sell"], errors="coerce"
        ).fillna(0)
        piv = df.pivot_table(index="date", columns="name", values="net", aggfunc="sum").fillna(0.0)
        out = pd.DataFrame(index=piv.index)
        out["foreign_net"] = piv.get("Foreign_Investor", 0.0) + piv.get("Foreign_Dealer_Self", 0.0)
        out["trust_net"] = piv.get("Investment_Trust", 0.0)
        out["dealer_net"] = piv.get("Dealer_self", 0.0) + piv.get("Dealer_Hedging", 0.0)
        out = out.reset_index().rename(columns={"date": "trade_date"})
        out["ticker"] = ticker
        return out[["ticker", "trade_date", "foreign_net", "trust_net", "dealer_net"]]

    def fetch_margin(self, ticker: str, start_date: str) -> pd.DataFrame:
        df = self._query("TaiwanStockMarginPurchaseShortSale", ticker, start_date)
        if df.empty:
            return pd.DataFrame()
        df = df.sort_values("date")
        margin_bal = pd.to_numeric(df["MarginPurchaseTodayBalance"], errors="coerce").fillna(0.0)
        short_bal = pd.to_numeric(df["ShortSaleTodayBalance"], errors="coerce").fillna(0.0)
        out = pd.DataFrame(
            {
                "ticker": ticker,
                "trade_date": df["date"].astype(str),
                "margin_balance": margin_bal,
                "margin_change": margin_bal.diff().fillna(0.0),
                "short_balance": short_bal,
            }
        )
        return out

    def fetch_month_revenue(self, ticker: str, start_date: str) -> pd.DataFrame:
        df = self._query("TaiwanStockMonthRevenue", ticker, start_date)
        if df.empty:
            return pd.DataFrame()
        records = []
        df = df.sort_values(["revenue_year", "revenue_month"])
        prev_rev: float | None = None
        rev_map: dict[str, float] = {}
        for r in df.itertuples(index=False):
            ym = f"{int(r.revenue_year):04d}-{int(r.revenue_month):02d}"
            rev_val = float(r.revenue)
            rev_map[ym] = rev_val

        for r in df.itertuples(index=False):
            y, m = int(r.revenue_year), int(r.revenue_month)
            ym = f"{y:04d}-{m:02d}"
            prev_ym = f"{y - 1:04d}-{m:02d}"
            rev_val = float(r.revenue)
            yoy = ((rev_val / rev_map[prev_ym]) - 1.0) * 100.0 if prev_ym in rev_map and rev_map[prev_ym] > 0 else None
            mom = ((rev_val / prev_rev) - 1.0) * 100.0 if prev_rev and prev_rev > 0 else None
            prev_rev = rev_val
            records.append(
                {
                    "ticker": ticker,
                    "rev_month": ym,
                    "publish_date": infer_revenue_publish_date(ym),
                    "revenue": rev_val,
                    "yoy_pct": yoy,
                    "mom_pct": mom,
                }
            )
        return pd.DataFrame(records)

    def fetch_quarterly_financials(self, ticker: str, start_date: str) -> pd.DataFrame:
        """Merge Income Statement, Balance Sheet, and Cash Flow into DuPont + RIM metrics."""
        inc = self._query("TaiwanStockFinancialStatements", ticker, start_date)
        bs = self._query("TaiwanStockBalanceSheet", ticker, start_date)
        cf = self._query("TaiwanStockCashFlowsStatement", ticker, start_date)

        if inc.empty or bs.empty:
            return pd.DataFrame()

        def pivot_stmt(df: pd.DataFrame) -> pd.DataFrame:
            if df.empty:
                return pd.DataFrame()
            p = df.pivot_table(index="date", columns="type", values="value", aggfunc="last")
            return p

        inc_p = pivot_stmt(inc)
        bs_p = pivot_stmt(bs)
        cf_p = pivot_stmt(cf)

        all_dates = sorted(set(inc_p.index).intersection(set(bs_p.index)))
        records: list[dict[str, Any]] = []
        for dt in all_dates:
            ir = inc_p.loc[dt]
            br = bs_p.loc[dt]
            cr = cf_p.loc[dt] if not cf_p.empty and dt in cf_p.index else pd.Series(dtype=float)

            rev = _first_valid(ir, ["Revenue", "TotalConsolidatedOperatingRevenue"])
            gp = _first_valid(ir, ["GrossProfit"])
            op_inc = _first_valid(ir, ["OperatingIncome", "OperatingIncomeLoss"])
            ni = _first_valid(ir, ["IncomeAfterTaxes", "ProfitLoss", "EquityAttributableToOwnersOfParent"])
            eps = _first_valid(ir, ["EPS"])

            assets = _first_valid(br, ["TotalAssets"])
            equity = _first_valid(br, ["EquityAttributableToOwnersOfParent", "Equity"])
            liab = _first_valid(br, ["TotalLiabilities", "Liabilities"])
            capital = _first_valid(br, ["OrdinaryShare", "CapitalStock"])

            ocf = _first_valid(cr, ["CashFlowsFromOperatingActivities"])
            capex = _first_valid(cr, ["PropertyAndPlantAndEquipment", "AcquisitionOfPropertyPlantAndEquipment"])

            # Estimate shares from OrdinaryShare (par value 10 TWD in Taiwan)
            shares = (capital / 10.0) if (capital and capital > 0) else None
            if not shares and ni and eps and abs(eps) > 1e-4:
                shares = abs(ni / eps)

            bvps = (equity / shares) if (equity and shares and shares > 0) else None
            gross_margin = (gp / rev) if (gp is not None and rev and rev > 0) else None
            op_margin = (op_inc / rev) if (op_inc is not None and rev and rev > 0) else None
            net_margin = (ni / rev) if (ni is not None and rev and rev > 0) else None
            # Annualize single-quarter ROE proxy safely (or use TTM later in model)
            roe_q = (ni / equity) if (ni is not None and equity and equity > 0) else None
            asset_turnover = (rev / assets) if (rev and assets and assets > 0) else None
            eq_mult = (assets / equity) if (assets and equity and equity > 0) else None
            debt_ratio = (liab / assets) if (liab is not None and assets and assets > 0) else None
            fcf = (ocf - abs(capex or 0.0)) if ocf is not None else None
            fcf_ps = (fcf / shares) if (fcf is not None and shares and shares > 0) else None

            fq = date_to_fiscal_quarter(str(dt))
            records.append(
                {
                    "ticker": ticker,
                    "fiscal_quarter": fq,
                    "publish_date": infer_financial_publish_date(fq),
                    "eps": eps,
                    "bvps": bvps,
                    "gross_margin": gross_margin,
                    "op_margin": op_margin,
                    "net_margin": net_margin,
                    "roe": roe_q,
                    "asset_turnover": asset_turnover,
                    "equity_multiplier": eq_mult,
                    "fcf_per_share": fcf_ps,
                    "debt_ratio": debt_ratio,
                }
            )
        return pd.DataFrame(records)


def _first_valid(series: pd.Series, keys: list[str]) -> float | None:
    for k in keys:
        if k in series.index and pd.notna(series[k]):
            return float(series[k])
    return None
