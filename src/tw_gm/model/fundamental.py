"""Layer 1: Economic & Corporate Fundamental Gravity Baseline.

Combines macro discount rates (Fed Model ERP + Taiwan M1B-M2 liquidity),
DuPont ROE quality decomposition, three-margin operational slopes,
monthly revenue acceleration, and Residual Income Model (RIM) fair value bands.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

import numpy as np
import pandas as pd

from tw_gm.backtest.pit_aligner import filter_pit_latest, subtract_days
from tw_gm.config import AppConfig
from tw_gm.model.utils import cross_sectional_zscore, safe_slope


def _group_zscore(df: pd.DataFrame, col: str, group_col: str) -> pd.Series:
    """Standardize within each group (fallback to global if group size < 5)."""
    global_z = cross_sectional_zscore(df[col])
    out = global_z.copy()
    for _, idx in df.groupby(group_col).groups.items():
        if len(idx) >= 5:
            out.loc[idx] = cross_sectional_zscore(df.loc[idx, col])
    return out


@dataclass
class MacroBaseline:
    as_of_date: str
    us10y: float
    tw_policy_rate: float
    tw_erp: float
    m1b_m2_spread: float
    ndc_score: float
    macro_discount_adj: float


def compute_macro_baseline(
    prices_asof: pd.DataFrame,
    macro_df: pd.DataFrame,
    as_of_date: str,
    cfg: AppConfig,
) -> MacroBaseline:
    """Compute Taiwan macro discount rate, ERP, and liquidity scissor spread as of date."""
    def latest_macro(series_id: str, default: float) -> float:
        if macro_df is None or macro_df.empty:
            return default
        sub = macro_df[(macro_df["series_id"] == series_id) & (macro_df["trade_date"] <= as_of_date)]
        if sub.empty:
            return default
        return float(sub.sort_values("trade_date").iloc[-1]["value"])

    us10y = latest_macro("^TNX", 0.042)
    tw_rate = latest_macro("TW_POLICY_RATE", cfg.macro_fallback.tw_policy_rate) / 100.0
    m1b = latest_macro("TW_M1B_YOY", cfg.macro_fallback.tw_m1b_yoy)
    m2 = latest_macro("TW_M2_YOY", cfg.macro_fallback.tw_m2_yoy)
    ndc = latest_macro("TW_NDC_SCORE", cfg.macro_fallback.tw_ndc_score)

    # Market earnings yield from median valid PE of core pool
    valid_pe = prices_asof["pe_ratio"].dropna()
    valid_pe = valid_pe[(valid_pe > 2.0) & (valid_pe < 120.0)]
    mkt_ey = float((1.0 / valid_pe).median()) if not valid_pe.empty else 0.055

    # Blend US10Y (global tech cost of capital) & TW policy rate (domestic cost)
    blended_rf = 0.65 * us10y + 0.35 * tw_rate
    raw_erp = mkt_ey - blended_rf
    tw_erp = max(raw_erp, cfg.model.erp_min)

    m1b_m2_spread = m1b - m2
    # Positive M1B-M2 & expanding NDC lower effective valuation discount friction
    macro_discount_adj = float(np.clip(-0.0025 * m1b_m2_spread - 0.0008 * (ndc - 26.0), -0.02, 0.02))

    return MacroBaseline(
        as_of_date=as_of_date,
        us10y=us10y,
        tw_policy_rate=tw_rate,
        tw_erp=tw_erp,
        m1b_m2_spread=m1b_m2_spread,
        ndc_score=ndc,
        macro_discount_adj=macro_discount_adj,
    )


def compute_fundamental_gravity(
    universe_df: pd.DataFrame,
    prices_df: pd.DataFrame,
    revenues_df: pd.DataFrame,
    financials_df: pd.DataFrame,
    macro_df: pd.DataFrame,
    as_of_date: str,
    cfg: AppConfig,
    betas: Dict[str, float] | None = None,
) -> pd.DataFrame:
    """Compute intrinsic fair value range, quality, revenue momentum, and Gravity Score."""
    # Latest active price snapshot within 10 calendar days of as_of_date (exclude stale/delisted)
    min_active_date = subtract_days(as_of_date, 10)
    p_elig = prices_df[
        (prices_df["trade_date"] <= as_of_date) & (prices_df["trade_date"] >= min_active_date)
    ].sort_values(["ticker", "trade_date"])
    p_latest = p_elig.groupby("ticker", as_index=False).tail(1).reset_index(drop=True)
    if p_latest.empty:
        return pd.DataFrame()

    macro = compute_macro_baseline(p_latest, macro_df, as_of_date, cfg)
    ticker_sector = cfg.ticker_to_sector()

    # Point-in-time financials & revenues
    fin_elig = financials_df[financials_df["publish_date"] <= as_of_date].copy() if not financials_df.empty else pd.DataFrame()
    rev_elig = revenues_df[revenues_df["publish_date"] <= as_of_date].copy() if not revenues_df.empty else pd.DataFrame()

    fin_latest = filter_pit_latest(fin_elig, as_of_date, order_col="fiscal_quarter") if not fin_elig.empty else pd.DataFrame()
    fin_map = fin_latest.set_index("ticker").to_dict("index") if not fin_latest.empty else {}

    # Pre-group historical financials and revenues for slope/TTM calculations
    fin_groups = {k: g.sort_values("fiscal_quarter") for k, g in fin_elig.groupby("ticker")} if not fin_elig.empty else {}
    rev_groups = {k: g.sort_values("rev_month") for k, g in rev_elig.groupby("ticker")} if not rev_elig.empty else {}

    rows = []
    for r in p_latest.itertuples(index=False):
        t = str(r.ticker)
        price = float(r.close)
        if price <= 0:
            continue
        sector = ticker_sector.get(t, "other")
        beta_i = float((betas or {}).get(t, 1.0))
        beta_i = float(np.clip(beta_i, 0.5, 1.8))

        # Cost of equity r_e
        r_e = float(np.clip(
            0.65 * macro.us10y + 0.35 * macro.tw_policy_rate + beta_i * macro.tw_erp + macro.macro_discount_adj,
            0.055,
            0.16,
        ))

        # Revenue acceleration (latest 3M YoY avg minus prior 3M YoY avg, plus latest YoY)
        rev_yoy_latest = 0.0
        rev_accel = 0.0
        if t in rev_groups and not rev_groups[t].empty:
            rg = rev_groups[t].tail(12)
            yoy_s = pd.to_numeric(rg["yoy_pct"], errors="coerce").dropna()
            # Guard against extreme negative/evaluation-driven YoY spikes (especially financials)
            yoy_s = yoy_s.clip(-60.0, 80.0) if sector == "financials" else yoy_s.clip(-80.0, 200.0)
            if not yoy_s.empty:
                rev_yoy_latest = float(yoy_s.iloc[-1])
                if len(yoy_s) >= 6:
                    rev_accel = float(yoy_s.iloc[-3:].mean() - yoy_s.iloc[-6:-3].mean())
                elif len(yoy_s) >= 2:
                    rev_accel = float(yoy_s.iloc[-1] - yoy_s.iloc[0])

        # Corporate operational quality & RIM fair value
        fg = fin_groups.get(t)
        f_row = fin_map.get(t)
        fair_val = price
        dupont_quality = 0.0
        margin_slope = 0.0
        ttm_roe = 0.08
        bvps = None
        val_method = "MarketMultipleFallback"
        sec_spec = cfg.sectors.get(sector)
        is_cyclical = bool(sec_spec.is_cyclical) if sec_spec else False
        roe_mode = "Normal"

        if f_row is not None and fg is not None and not fg.empty:
            fg_tail = fg.tail(4)
            # Annualize TTM ROE from last 4 quarters if single-quarter ROE stored
            roe_vals = pd.to_numeric(fg_tail["roe"], errors="coerce").dropna()
            if not roe_vals.empty:
                # Annualize single-quarter ROE smoothly without the 15% cliff discontinuity
                ttm_roe = float(roe_vals.sum()) if len(roe_vals) == 4 else float(roe_vals.mean() * 4.0)
                ttm_roe = float(np.clip(ttm_roe, -0.30, 0.55))

            # Through-the-Cycle (TTC) ROE normalization for cyclical sectors (shipping, memory, raw materials)
            rim_roe = ttm_roe
            eff_fade = cfg.model.rim_fade_rate
            if is_cyclical:
                roe_mode = "Cyclical-TTC"
                fg_cyc = fg.tail(16).copy()
                fg_cyc["roe_num"] = pd.to_numeric(fg_cyc["roe"], errors="coerce")
                fg_cyc["q_ord"] = fg_cyc["fiscal_quarter"].astype(str).map(_quarter_ordinal)
                fg_cyc = fg_cyc.dropna(subset=["roe_num", "q_ord"]).sort_values("q_ord")
                ann_hist_vals: list[float] = []
                if len(fg_cyc) >= 4:
                    q_ords = fg_cyc["q_ord"].to_numpy(dtype=int)
                    roe_arr = fg_cyc["roe_num"].to_numpy(dtype=float)
                    for i in range(3, len(fg_cyc)):
                        # Only sum 4 strictly consecutive quarters (no gap distortion)
                        if q_ords[i] - q_ords[i - 3] == 3:
                            ann_hist_vals.append(float(roe_arr[i - 3 : i + 1].sum()))
                if len(ann_hist_vals) >= 4:
                    median_cyc_roe = float(np.clip(np.median(ann_hist_vals), -0.10, cfg.model.cyclical_roe_cap))
                else:
                    median_cyc_roe = min(ttm_roe, r_e + 0.02)
                shrunk_ttm = ttm_roe + cfg.model.cyclical_roe_shrink_to_re * (r_e - ttm_roe)
                rim_roe = float(np.clip(0.60 * median_cyc_roe + 0.40 * shrunk_ttm, -0.10, cfg.model.cyclical_roe_cap))
                eff_fade = cfg.model.cyclical_fade_rate

            gm_slope = safe_slope(pd.to_numeric(fg_tail["gross_margin"], errors="coerce").to_numpy())
            om_slope = safe_slope(pd.to_numeric(fg_tail["op_margin"], errors="coerce").to_numpy())
            nm_slope = safe_slope(pd.to_numeric(fg_tail["net_margin"], errors="coerce").to_numpy())
            margin_slope = float(0.4 * gm_slope + 0.4 * om_slope + 0.2 * nm_slope)

            # DuPont Quality: reward operational margin + turnover, penalize excess non-financial leverage
            net_m = float(f_row.get("net_margin") or 0.0)
            turn = float(f_row.get("asset_turnover") or 0.0)
            eq_mult = float(f_row.get("equity_multiplier") or 2.0)
            fcf_ps_raw = f_row.get("fcf_per_share")
            fcf_ps = float(fcf_ps_raw) if (fcf_ps_raw is not None and pd.notna(fcf_ps_raw)) else None
            leverage_penalty = 0.0 if sector == "financials" else max(0.0, eq_mult - 3.5) * 0.05
            # Financials carry deposit/insurance cash-flow distortion -> do not penalize negative FCF
            fcf_bonus = 0.0 if (sector == "financials" or fcf_ps is None) else (0.03 if fcf_ps > 0 else -0.02)
            dupont_quality = float(net_m * 1.5 + turn * 0.25 + margin_slope * 3.0 + fcf_bonus - leverage_penalty)

            # TTM EPS for franchise earnings anchor
            eps_vals = pd.to_numeric(fg_tail["eps"], errors="coerce").dropna()
            ttm_eps = float(eps_vals.sum()) if len(eps_vals) == 4 else (float(eps_vals.mean()) * 4.0 if not eps_vals.empty else 0.0)

            bvps_raw = f_row.get("bvps")
            if bvps_raw is not None and pd.notna(bvps_raw) and float(bvps_raw) > 0:
                bvps = float(bvps_raw)
                rim_val = _residual_income_value(
                    bvps=bvps,
                    roe=rim_roe,
                    rev_yoy_pct=rev_yoy_latest if not is_cyclical else float(np.clip(rev_yoy_latest, -25.0, 25.0)),
                    r_e=r_e,
                    horizon=cfg.model.rim_horizon_years,
                    fade_rate=eff_fade,
                )
                # Blend RIM with Franchise Earnings Value (cyclical stocks rely more on book/RIM)
                if ttm_eps > 0:
                    if is_cyclical:
                        cyc_eps = min(ttm_eps, bvps * cfg.model.cyclical_roe_cap)
                        justified_pe = float(np.clip(1.0 / max(r_e - 0.01, 0.06), 7.0, 14.0))
                        earnings_val = cyc_eps * justified_pe
                        fair_val = 0.70 * rim_val + 0.30 * earnings_val
                    else:
                        growth_g = float(np.clip(rev_yoy_latest / 100.0 * 0.25, 0.01, r_e - 0.025))
                        justified_pe = float(np.clip(1.0 / max(r_e - growth_g, 0.035), 8.0, 26.0))
                        earnings_val = ttm_eps * justified_pe
                        fair_val = 0.55 * rim_val + 0.45 * earnings_val
                else:
                    fair_val = rim_val
                val_method = "RIM+DuPont"

        if val_method == "MarketMultipleFallback":
            # Fallback using TWSE/TPEx PE/PB/DY + revenue acceleration
            pb = float(r.pb_ratio) if pd.notna(r.pb_ratio) and float(r.pb_ratio) > 0 else None
            pe = float(r.pe_ratio) if pd.notna(r.pe_ratio) and float(r.pe_ratio) > 0 else None
            dy = float(r.dividend_yield) if pd.notna(r.dividend_yield) else 0.0
            if pb and pe and pe < 100:
                implied_roe = float(np.clip(pb / pe, -0.20, 0.45))
                if is_cyclical:
                    roe_mode = "Cyclical-TTC"
                    implied_roe = float(np.clip(
                        implied_roe + cfg.model.cyclical_roe_shrink_to_re * (r_e - implied_roe),
                        -0.10,
                        cfg.model.cyclical_roe_cap,
                    ))
                implied_bvps = price / pb
                fair_val = _residual_income_value(
                    bvps=implied_bvps,
                    roe=implied_roe,
                    rev_yoy_pct=rev_yoy_latest if not is_cyclical else float(np.clip(rev_yoy_latest, -25.0, 25.0)),
                    r_e=r_e,
                    horizon=cfg.model.rim_horizon_years,
                    fade_rate=cfg.model.cyclical_fade_rate if is_cyclical else cfg.model.rim_fade_rate,
                )
                ttm_roe = implied_roe
                dupont_quality = float(implied_roe * 0.5 + (dy / 100.0) * 0.8)
            else:
                # Pure revenue & yield proxy when financials & multiples are missing
                fair_val = price * float(np.clip(1.0 + 0.003 * rev_yoy_latest + 0.01 * (dy - 3.0), 0.70, 1.35))

        # Log valuation gap: >0 means undervalued (upward gravity pull)
        fair_val = max(fair_val, price * 0.25)
        fair_val = min(fair_val, price * 3.0)
        gravity_gap = float(np.log(fair_val / price))
        band = cfg.model.fair_value_band_pct

        rows.append(
            {
                "ticker": t,
                "sector_key": sector,
                "close": price,
                "r_e": r_e,
                "ttm_roe": ttm_roe,
                "rev_yoy_pct": rev_yoy_latest,
                "rev_accel": rev_accel,
                "dupont_quality": dupont_quality,
                "margin_slope": margin_slope,
                "fair_value_mid": fair_val,
                "fair_value_low": fair_val * (1.0 - band),
                "fair_value_high": fair_val * (1.0 + band),
                "valuation_gap_pct": (fair_val / price - 1.0) * 100.0,
                "gravity_gap_raw": gravity_gap,
                "valuation_method": val_method,
                "roe_mode": roe_mode,
                "tw_erp": macro.tw_erp,
                "m1b_m2_spread": macro.m1b_m2_spread,
                "ndc_score": macro.ndc_score,
            }
        )

    out = pd.DataFrame(rows)
    if out.empty:
        return out

    # Normalize separately by valuation_method so missing-financial stocks aren't systematically penalized
    z_gap = _group_zscore(out, "gravity_gap_raw", "valuation_method")
    z_qual = _group_zscore(out, "dupont_quality", "valuation_method")
    # Sector-neutralize quality within RIM+DuPont stocks (prevents financials low asset_turnover penalty)
    rim_mask = out["valuation_method"] == "RIM+DuPont"
    if rim_mask.sum() >= 10:
        z_qual.loc[rim_mask] = _group_zscore(out.loc[rim_mask], "dupont_quality", "sector_key")
    z_rev = cross_sectional_zscore(out["rev_yoy_pct"] * 0.5 + out["rev_accel"] * 0.5)
    out["fundamental_score"] = (0.50 * z_gap + 0.30 * z_qual + 0.20 * z_rev).clip(-3.0, 3.0)
    return out


def _residual_income_value(
    bvps: float,
    roe: float,
    rev_yoy_pct: float,
    r_e: float,
    horizon: int = 5,
    fade_rate: float = 0.18,
) -> float:
    """Compute per-share intrinsic value using Residual Income Model with ROE fade."""
    # Revenue growth nudges near-term ROE expectation up/down slightly
    rev_adj = float(np.clip(rev_yoy_pct / 100.0 * 0.12, -0.05, 0.06))
    curr_roe = float(np.clip(roe + rev_adj, -0.25, 0.50))

    bv = bvps
    pv_ri = 0.0
    # Conservative retention ratio proxy
    payout = 0.55 if curr_roe > 0.08 else 0.30
    for k in range(1, horizon + 1):
        ri = (curr_roe - r_e) * bv
        pv_ri += ri / ((1.0 + r_e) ** k)
        bv = max(bv * (1.0 + max(curr_roe, 0.0) * (1.0 - payout)), bv * 0.95)
        # Mean-revert ROE smoothly toward cost of equity + modest franchise spread
        target_roe = r_e + 0.02 if curr_roe > r_e else r_e
        curr_roe = curr_roe + fade_rate * (target_roe - curr_roe)

    # Terminal value of residual income decaying in perpetuity (omega = 0.7)
    omega = 0.70
    terminal_ri = (curr_roe - r_e) * bv
    pv_tv = (terminal_ri / max(1.0 + r_e - omega, 0.15)) / ((1.0 + r_e) ** horizon)
    return max(bvps + pv_ri + pv_tv, bvps * 0.4)


def _quarter_ordinal(fq: str) -> int | None:
    """Convert 'YYYYQn' into a monotonic integer ordinal for continuity checks."""
    s = str(fq).strip().upper()
    if len(s) == 6 and s[4] == "Q" and s[:4].isdigit() and s[5] in "1234":
        return int(s[:4]) * 4 + (int(s[5]) - 1)
    return None
