"""Layer 2: Taiwan Shallow-Dish Momentum-Transfer Field.

Models Taiwan's unique market physics:
1. US Tech & FX Hot-Money Impulse (SOX, NVDA, TSM ADR premium, USD/TWD).
2. Institutional (Foreign/Trust/Dealer) vs. Retail Leverage/Day-Trading vs. State-Fund Guard.
3. Cross-Sector Momentum-Transfer Flux Matrix (capital flowing from overheated to accumulating sectors).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

import numpy as np
import pandas as pd

from tw_gm.config import AppConfig
from tw_gm.model.utils import cross_sectional_zscore, rolling_ols_beta

# US/Global series whose session D closes AFTER Taiwan's session D (13:30 TST)
US_SYMBOLS = frozenset({"^SOX", "^IXIC", "^GSPC", "^VIX", "^TNX", "NVDA", "TSM", "MU", "XLF", "CL=F"})


def align_macro_for_taiwan_close(
    macro_df: pd.DataFrame,
    as_of_date: str,
    us_as_of_date: str | None = None,
) -> pd.DataFrame:
    """Filter macro data with separate Taiwan and US observability cutoffs.

    - Taiwan/FX/domestic series: trade_date <= as_of_date (TW cutoff, e.g. T-1 in premarket mode)
    - US market series (closing after TW 13:30 TST): trade_date < us_cutoff
      where us_cutoff = us_as_of_date if given (e.g. T in premarket mode before 09:00 TST,
      so the US session that just closed early morning on T IS included),
      otherwise as_of_date (for same-day EOD backtest mode).
    """
    if macro_df is None or macro_df.empty:
        return pd.DataFrame(columns=["series_id", "trade_date", "value"])
    us_cutoff = us_as_of_date or as_of_date
    is_us = macro_df["series_id"].isin(US_SYMBOLS)
    us_part = macro_df[is_us & (macro_df["trade_date"] < us_cutoff)]
    tw_part = macro_df[(~is_us) & (macro_df["trade_date"] <= as_of_date)]
    return pd.concat([us_part, tw_part], ignore_index=True)


def shift_us_returns_to_tw_calendar(
    tw_dates: pd.Index,
    m_pivot: pd.DataFrame,
) -> pd.DataFrame:
    """Map each TW date T to the latest US close strictly BEFORE T."""
    if m_pivot.empty:
        return pd.DataFrame(index=tw_dates)
    out = pd.DataFrame(index=tw_dates)
    tw_ts = pd.to_datetime(tw_dates)
    for col in m_pivot.columns:
        s = m_pivot[col].dropna()
        if s.empty:
            continue
        s_idx = pd.to_datetime(s.index)
        if col in US_SYMBOLS:
            shifted_idx = pd.DatetimeIndex(s_idx) + pd.DateOffset(days=1)
            shifted_s = pd.Series(s.to_numpy(), index=shifted_idx).sort_index()
            mapped = shifted_s.reindex(tw_ts, method="ffill")
        else:
            mapped = pd.Series(s.to_numpy(), index=s_idx).sort_index().reindex(tw_ts, method="ffill")
        out[col] = mapped.to_numpy()
    return out


@dataclass
class SectorFieldSnapshot:
    sector_summary: pd.DataFrame
    transfer_matrix: pd.DataFrame
    market_guard_intensity: float
    tsm_adr_premium_pct: float


def compute_momentum_transfer_field(
    universe_df: pd.DataFrame,
    prices_df: pd.DataFrame,
    chips_df: pd.DataFrame,
    macro_df: pd.DataFrame,
    fundamental_df: pd.DataFrame,
    as_of_date: str,
    cfg: AppConfig,
    us_as_of_date: str | None = None,
) -> Tuple[pd.DataFrame, SectorFieldSnapshot]:
    """Compute stock-level and sector-level momentum transfer scores as of `as_of_date`."""
    ticker_sector = cfg.ticker_to_sector()

    # Slice prices up to as_of_date
    p_sub = prices_df[prices_df["trade_date"] <= as_of_date].copy()
    if p_sub.empty:
        return pd.DataFrame(), SectorFieldSnapshot(pd.DataFrame(), pd.DataFrame(), 0.0, 0.0)

    p_pivot = p_sub.pivot_table(index="trade_date", columns="ticker", values="close").sort_index()
    v_pivot = p_sub.pivot_table(index="trade_date", columns="ticker", values="turnover_twd").sort_index()
    ret_pivot = p_pivot.pct_change(fill_method=None)

    # Macro series with separate TW (<= as_of_date) and US (< us_as_of_date) cutoffs
    m_sub = align_macro_for_taiwan_close(macro_df, as_of_date, us_as_of_date=us_as_of_date)
    m_pivot = (
        m_sub.pivot_table(index="trade_date", columns="series_id", values="value").sort_index()
        if not m_sub.empty
        else pd.DataFrame()
    )
    m_aligned = shift_us_returns_to_tw_calendar(p_pivot.index, m_pivot) if not m_pivot.empty else pd.DataFrame()
    m_ret = m_aligned.pct_change(fill_method=None) if not m_aligned.empty else pd.DataFrame()

    # 1. Market-wide external state (SOX, NVDA, FX, TSM ADR premium, TAIEX drawdown)
    sox_5d = _trailing_return(m_pivot, "^SOX", 5)
    nvda_5d = _trailing_return(m_pivot, "NVDA", 5)
    ixic_5d = _trailing_return(m_pivot, "^IXIC", 5)
    gspc_5d = _trailing_return(m_pivot, "^GSPC", 5)
    tnx_5d = _trailing_diff(m_pivot, "^TNX", 5)
    fx_5d = _trailing_return(m_pivot, "TWD=X", 5)  # >0 means USD up / TWD weaker (outflow)
    twii_20d = _trailing_return(m_pivot, "^TWII", 20)

    tsm_adr_prem = _compute_tsm_adr_premium(p_pivot, m_pivot)

    # Chips up to as_of_date
    c_sub = chips_df[chips_df["trade_date"] <= as_of_date].copy() if not chips_df.empty else pd.DataFrame()

    # Estimate market-wide State Guard Intensity (八大官股 / 國安基金護盤訊號)
    market_guard_intensity = _estimate_state_guard_intensity(
        c_sub=c_sub,
        twii_20d=twii_20d,
        trigger_dd=cfg.model.guard_drawdown_trigger,
    )

    # Latest 20D/5D stock metrics & US/FX rolling betas
    beta_win = cfg.model.beta_window_days
    recent_ret = ret_pivot.tail(beta_win)
    recent_m_ret = m_ret.tail(beta_win) if not m_ret.empty else pd.DataFrame()

    fund_map = fundamental_df.set_index("ticker").to_dict("index") if not fundamental_df.empty else {}

    # Pre-aggregate chip metrics per ticker
    chip_stats = _aggregate_chip_features(c_sub, p_sub, as_of_date)

    stock_rows = []
    for ticker in p_pivot.columns:
        s_ret = recent_ret[ticker].dropna()
        if len(s_ret) < 10:
            continue
        close_now = float(p_pivot[ticker].dropna().iloc[-1])
        ret_5d = float(p_pivot[ticker].dropna().pct_change(5).iloc[-1]) if len(p_pivot[ticker].dropna()) > 5 else 0.0
        ret_20d = float(p_pivot[ticker].dropna().pct_change(20).iloc[-1]) if len(p_pivot[ticker].dropna()) > 20 else 0.0
        vol_20d = float(s_ret.tail(20).std() * np.sqrt(252)) if len(s_ret) >= 5 else 0.25
        vol_20d = max(vol_20d, 0.08)

        sector = ticker_sector.get(ticker, "other")
        sec_spec = cfg.sectors.get(sector)

        # US & FX conditional betas
        b_sox = rolling_ols_beta(s_ret, recent_m_ret["^SOX"]) if "^SOX" in recent_m_ret else 0.0
        b_nvda = rolling_ols_beta(s_ret, recent_m_ret["NVDA"]) if "NVDA" in recent_m_ret else 0.0
        b_mu = rolling_ols_beta(s_ret, recent_m_ret["MU"]) if "MU" in recent_m_ret else 0.0
        b_ixic = rolling_ols_beta(s_ret, recent_m_ret["^IXIC"]) if "^IXIC" in recent_m_ret else 0.0
        b_fx = rolling_ols_beta(s_ret, recent_m_ret["TWD=X"]) if "TWD=X" in recent_m_ret else 0.0

        # External US + FX impulse projected onto stock i (respect sector memory anchor MU if declared)
        mu_5d = _trailing_return(m_pivot, "MU", 5)
        if sec_spec and "MU" in sec_spec.us_anchors and "MU" in recent_m_ret:
            us_pulse = 0.40 * b_sox * sox_5d + 0.40 * b_mu * mu_5d + 0.20 * b_nvda * nvda_5d
        else:
            us_pulse = 0.45 * b_sox * sox_5d + 0.30 * b_nvda * nvda_5d + 0.25 * b_ixic * ixic_5d
        # TWD appreciation (fx_5d < 0) boosts foreign-sensitive stocks
        fx_spec_sens = sec_spec.fx_sensitivity if sec_spec else 0.1
        fx_pulse = -fx_spec_sens * fx_5d + 0.15 * b_fx * fx_5d
        adr_pulse = 0.002 * tsm_adr_prem if sector == "semiconductor" else 0.0
        # Financials benefit mildly from higher US10Y
        rate_pulse = 0.5 * tnx_5d if sector == "financials" else -0.3 * tnx_5d
        ext_impulse_raw = float(us_pulse + fx_pulse + adr_pulse + rate_pulse)

        # Chip dynamics
        cs = chip_stats.get(ticker, {})
        foreign_flow = cs.get("foreign_flow_5d", 0.0)
        trust_flow = cs.get("trust_flow_5d", 0.0)
        dealer_flow = cs.get("dealer_flow_5d", 0.0)
        inst_accel = cs.get("inst_accel", 0.0)
        margin_crowding = cs.get("margin_crowding", 0.0)
        day_trade_pct = cs.get("day_trade_ratio", 0.0)

        # Institutional divergence bonus: Trust accumulating while Foreign trims (土洋對作換手)
        local_absorption = 0.0
        if trust_flow > 0 and foreign_flow < 0 and fund_map.get(ticker, {}).get("fundamental_score", 0.0) > 0:
            local_absorption = min(trust_flow, abs(foreign_flow)) * 0.5

        # Retail overheat penalty (high margin growth outpacing price OR extreme day-trading)
        overheat_raw = max(0.0, margin_crowding) + max(0.0, (day_trade_pct - cfg.model.retail_overheat_daytrade_pct) / 20.0)

        # Limit-up lock friction check (avoid chasing locked limit-up); don't blindly add knife-catching bonus on limit-down
        last_1d = float(s_ret.iloc[-1]) if not s_ret.empty else 0.0
        limit_friction = -0.30 if last_1d >= 0.093 else 0.0

        # State-fund guard affinity score
        guard_affinity = sec_spec.state_guard_affinity if sec_spec else 0.3
        # Higher dividend yield + deep pullback attract state stabilization funds
        f_info = fund_map.get(ticker, {})
        val_gap = float(f_info.get("gravity_gap_raw", 0.0))
        guard_support_raw = market_guard_intensity * guard_affinity * (1.0 + max(0.0, val_gap) - min(0.0, ret_20d))

        # Volume share acceleration
        vol_share_chg = _volume_share_change(v_pivot, ticker)

        stock_rows.append(
            {
                "ticker": ticker,
                "sector_key": sector,
                "close": close_now,
                "ret_5d": ret_5d,
                "ret_20d": ret_20d,
                "vol_20d": vol_20d,
                "beta_sox": b_sox,
                "beta_nvda": b_nvda,
                "beta_fx": b_fx,
                "ext_impulse_raw": ext_impulse_raw,
                "foreign_flow_5d": foreign_flow,
                "trust_flow_5d": trust_flow,
                "dealer_flow_5d": dealer_flow,
                "inst_accel": inst_accel,
                "local_absorption": local_absorption,
                "margin_crowding": margin_crowding,
                "day_trade_ratio": day_trade_pct,
                "retail_overheat_raw": overheat_raw,
                "limit_friction": limit_friction,
                "guard_support_raw": guard_support_raw,
                "vol_share_chg": vol_share_chg,
                "policy_sensitivity": sec_spec.policy_sensitivity if sec_spec else 0.3,
                "gravity_gap_raw": val_gap,
            }
        )

    df = pd.DataFrame(stock_rows)
    if df.empty:
        return df, SectorFieldSnapshot(pd.DataFrame(), pd.DataFrame(), market_guard_intensity, tsm_adr_prem)

    # 2. Cross-Sector Momentum-Transfer Field (產業動能移轉場)
    sector_df, transfer_mat = _compute_sector_momentum_transfer(
        stock_df=df,
        ret_pivot=ret_pivot,
        window=cfg.model.sector_flux_window_days,
        cfg=cfg,
    )
    sec_flux_map = sector_df.set_index("sector_key")["net_transfer_flux"].to_dict() if not sector_df.empty else {}
    df["sector_transfer_flux"] = df["sector_key"].map(lambda s: sec_flux_map.get(s, 0.0))

    # Cross-sectional Z-scores for Layer 2 components
    z_ext = cross_sectional_zscore(df["ext_impulse_raw"])
    z_inst = cross_sectional_zscore(df["foreign_flow_5d"] * 0.45 + df["trust_flow_5d"] * 0.45 + df["inst_accel"] * 0.35 + df["local_absorption"] * 0.25)
    z_flux = cross_sectional_zscore(df["sector_transfer_flux"])
    z_trend = cross_sectional_zscore(df["ret_20d"] * 0.6 + df["ret_5d"] * 0.4)
    z_guard = cross_sectional_zscore(df["guard_support_raw"])

    # Absolute threshold-based retail overheat penalty (never amplify tiny noise via blind Z-score)
    margin_pen = np.maximum(0.0, df["margin_crowding"] - cfg.model.retail_overheat_margin_z) * 0.25
    dt_val = df["day_trade_ratio"].fillna(0.0)
    dt_pen = np.maximum(0.0, (dt_val - cfg.model.retail_overheat_daytrade_pct) / 20.0) * 0.35

    df["us_fx_score"] = z_ext
    df["chip_flow_score"] = z_inst
    df["sector_flux_score"] = z_flux
    df["trend_score"] = z_trend
    df["retail_penalty"] = (-(margin_pen + dt_pen)).clip(lower=-1.2) + df["limit_friction"]
    df["policy_guard_score"] = z_guard

    df["momentum_score"] = (
        0.30 * z_ext
        + 0.30 * z_inst
        + 0.25 * z_flux
        + 0.15 * z_trend
        + df["retail_penalty"]
    ).clip(-3.0, 3.0)

    snapshot = SectorFieldSnapshot(
        sector_summary=sector_df,
        transfer_matrix=transfer_mat,
        market_guard_intensity=market_guard_intensity,
        tsm_adr_premium_pct=tsm_adr_prem,
    )
    return df, snapshot


def _trailing_return(m_pivot: pd.DataFrame, col: str, days: int) -> float:
    if m_pivot.empty or col not in m_pivot.columns:
        return 0.0
    s = m_pivot[col].dropna()
    if len(s) <= days:
        return 0.0
    return float(s.iloc[-1] / s.iloc[-1 - days] - 1.0)


def _trailing_diff(m_pivot: pd.DataFrame, col: str, days: int) -> float:
    if m_pivot.empty or col not in m_pivot.columns:
        return 0.0
    s = m_pivot[col].dropna()
    if len(s) <= days:
        return 0.0
    return float(s.iloc[-1] - s.iloc[-1 - days])


def _compute_tsm_adr_premium(p_pivot: pd.DataFrame, m_pivot: pd.DataFrame) -> float:
    """TSMC ADR represents 5 underlying TW2330 shares."""
    if "2330" not in p_pivot.columns or "TSM" not in m_pivot.columns or "TWD=X" not in m_pivot.columns:
        return 0.0
    p_2330 = p_pivot["2330"].dropna()
    p_adr = m_pivot["TSM"].dropna()
    p_fx = m_pivot["TWD=X"].dropna()
    if p_2330.empty or p_adr.empty or p_fx.empty:
        return 0.0
    tw_equiv = float(p_adr.iloc[-1]) * float(p_fx.iloc[-1]) / 5.0
    tw_spot = float(p_2330.iloc[-1])
    if tw_spot <= 0:
        return 0.0
    return float((tw_equiv / tw_spot - 1.0) * 100.0)


def _estimate_state_guard_intensity(
    c_sub: pd.DataFrame,
    twii_20d: float,
    trigger_dd: float,
) -> float:
    """Estimate State Stabilization Fund / 8 Gov Banks intensity in [0, 1]."""
    dd_signal = 0.0
    if twii_20d < trigger_dd:
        dd_signal = min(1.0, abs(twii_20d - trigger_dd) / 0.08)

    # Counter-cyclical institutional pattern: Foreign strongly selling while market falls
    counter_signal = 0.0
    if not c_sub.empty:
        latest_dates = sorted(c_sub["trade_date"].unique())[-5:]
        recent = c_sub[c_sub["trade_date"].isin(latest_dates)]
        foreign_sum = float(recent["foreign_net"].sum())
        gov_sum = float(recent["gov_bank_est_net"].sum()) if "gov_bank_est_net" in recent else 0.0
        if gov_sum > 0:
            counter_signal = min(1.0, gov_sum / 5_000_000.0)
        elif foreign_sum < 0 and twii_20d < -0.03:
            counter_signal = 0.35

    return float(np.clip(0.6 * dd_signal + 0.4 * counter_signal, 0.0, 1.0))


def _aggregate_chip_features(
    c_sub: pd.DataFrame,
    p_sub: pd.DataFrame,
    as_of_date: str,
) -> Dict[str, Dict[str, float]]:
    if c_sub.empty:
        return {}
    dates = sorted(c_sub["trade_date"].unique())
    d5 = set(dates[-5:])
    d20 = set(dates[-20:])

    # Merge volume for normalization
    vol_map = (
        p_sub[p_sub["trade_date"].isin(d20)]
        .groupby("ticker")["volume"]
        .mean()
        .replace(0, np.nan)
        .to_dict()
    )

    out: Dict[str, Dict[str, float]] = {}
    for ticker, g in c_sub[c_sub["trade_date"].isin(d20)].groupby("ticker"):
        avg_vol = float(vol_map.get(ticker, np.nan))
        if np.isnan(avg_vol) or avg_vol <= 0:
            avg_vol = 1_000_000.0

        g5 = g[g["trade_date"].isin(d5)]
        f5 = float(g5["foreign_net"].sum()) / (avg_vol * max(len(g5), 1))
        t5 = float(g5["trust_net"].sum()) / (avg_vol * max(len(g5), 1))
        dl5 = float(g5["dealer_net"].sum()) / (avg_vol * max(len(g5), 1))

        inst5 = f5 + t5
        inst20 = float(g["foreign_net"].sum() + g["trust_net"].sum()) / (avg_vol * max(len(g), 1))
        inst_accel = inst5 - inst20

        # Margin crowding: MI_MARGN & FinMind margin_change are in LOTS (張 = 1,000 shares) -> convert to shares
        margin_chg_shares = float(g5["margin_change"].fillna(0.0).sum()) * 1000.0
        m_chg_5 = margin_chg_shares / (avg_vol * max(len(g5), 1))
        dt_series = g5["day_trade_ratio"].dropna()
        dt_ratio = float(dt_series.mean()) if not dt_series.empty else 0.0

        out[str(ticker)] = {
            "foreign_flow_5d": float(np.clip(f5 * 10.0, -3.0, 3.0)),
            "trust_flow_5d": float(np.clip(t5 * 10.0, -3.0, 3.0)),
            "dealer_flow_5d": float(np.clip(dl5 * 10.0, -3.0, 3.0)),
            "inst_accel": float(np.clip(inst_accel * 10.0, -3.0, 3.0)),
            "margin_crowding": float(np.clip(m_chg_5 * 25.0, -2.0, 3.0)),
            "day_trade_ratio": dt_ratio,
        }
    return out


def _volume_share_change(v_pivot: pd.DataFrame, ticker: str) -> float:
    if v_pivot.empty or ticker not in v_pivot.columns or len(v_pivot) < 20:
        return 0.0
    tot = v_pivot.sum(axis=1).replace(0, np.nan)
    share = (v_pivot[ticker] / tot).dropna()
    if len(share) < 15:
        return 0.0
    s5 = float(share.tail(5).mean())
    s20 = float(share.tail(20).mean())
    return float((s5 / max(s20, 1e-8)) - 1.0)


def _compute_sector_momentum_transfer(
    stock_df: pd.DataFrame,
    ret_pivot: pd.DataFrame,
    window: int,
    cfg: AppConfig,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Build Sector Capital Potential & Cross-Sector Momentum-Transfer Flux Matrix."""
    sec_keys = sorted(stock_df["sector_key"].unique())
    if len(sec_keys) < 2:
        summary = pd.DataFrame(
            {
                "sector_key": sec_keys,
                "label": [cfg.sectors[s].label if s in cfg.sectors else "其他" for s in sec_keys],
                "capital_potential": 0.0,
                "valuation_stretch": 0.0,
                "net_transfer_flux": 0.0,
                "stock_count": [len(stock_df[stock_df["sector_key"] == s]) for s in sec_keys],
            }
        )
        return summary, pd.DataFrame(0.0, index=sec_keys, columns=sec_keys)

    # Sector average returns series for lead-lag rotation matrix W_{s' -> s}
    sec_ret_cols = {}
    for s in sec_keys:
        t_list = [t for t in stock_df[stock_df["sector_key"] == s]["ticker"].tolist() if t in ret_pivot.columns]
        if t_list:
            sec_ret_cols[s] = ret_pivot[t_list].tail(window).mean(axis=1)
    sec_ret_df = pd.DataFrame(sec_ret_cols).dropna(how="all")

    # Lead-lag transfer affinity W[src, dst]: positive when src outperformance/reversal feeds dst
    w_mat = pd.DataFrame(0.0, index=sec_keys, columns=sec_keys)
    for src in sec_keys:
        for dst in sec_keys:
            if src == dst or src not in sec_ret_df or dst not in sec_ret_df:
                continue
            pair = pd.concat([sec_ret_df[src].shift(1), sec_ret_df[dst]], axis=1).dropna()
            if len(pair) >= 15:
                corr = float(pair.iloc[:, 0].corr(pair.iloc[:, 1]))
                corr = 0.0 if np.isnan(corr) else corr
                # Rotation tendency: negative lag-corr or strong structural co-movement
                w_mat.loc[src, dst] = float(np.clip(abs(corr), 0.05, 0.8))
            else:
                w_mat.loc[src, dst] = 0.15
    # Row-normalize outgoing transfer weights
    row_sums = w_mat.sum(axis=1).replace(0, 1.0)
    w_mat = w_mat.div(row_sums, axis=0)

    # Compute each sector's Capital Potential & Overheat/Stretch
    grp = stock_df.groupby("sector_key").agg(
        inst_accel_mean=("inst_accel", "mean"),
        vol_share_mean=("vol_share_chg", "mean"),
        ret_20d_mean=("ret_20d", "mean"),
        gravity_gap_mean=("gravity_gap_raw", "mean"),
        foreign_mean=("foreign_flow_5d", "mean"),
        trust_mean=("trust_flow_5d", "mean"),
        stock_count=("ticker", "count"),
    )

    cap_potential = (
        cross_sectional_zscore(grp["inst_accel_mean"]) * 0.45
        + cross_sectional_zscore(grp["vol_share_mean"]) * 0.35
        + cross_sectional_zscore(grp["foreign_mean"] + grp["trust_mean"]) * 0.20
    )
    # Overheated stretch = high 20D rally + negative fundamental gravity gap (overvalued)
    val_stretch = (
        cross_sectional_zscore(grp["ret_20d_mean"]) * 0.60
        - cross_sectional_zscore(grp["gravity_gap_mean"]) * 0.40
    )

    # Outflow pressure from overheated/decelerating sectors transfers into accumulating/undervalued sectors
    outflow_source = np.maximum(0.0, val_stretch - cap_potential)
    attract_target = np.clip(cap_potential - 0.4 * val_stretch, -2.0, 2.0)

    # Flux matrix J_{src -> dst}
    flux_mat = pd.DataFrame(0.0, index=sec_keys, columns=sec_keys)
    for src in sec_keys:
        for dst in sec_keys:
            if src == dst:
                continue
            attract = max(0.0, float(attract_target.get(dst, 0.0)))
            flux_mat.loc[src, dst] = float(outflow_source.get(src, 0.0)) * float(w_mat.loc[src, dst]) * (0.5 + attract)

    inflow = flux_mat.sum(axis=0)
    outflow = flux_mat.sum(axis=1)
    net_flux = (inflow - outflow) + 0.5 * cap_potential

    summary = pd.DataFrame(
        {
            "sector_key": grp.index,
            "label": [cfg.sectors[s].label if s in cfg.sectors else "其他/未分類" for s in grp.index],
            "capital_potential": cap_potential.values,
            "valuation_stretch": val_stretch.values,
            "inflow_flux": inflow.reindex(grp.index).values,
            "outflow_flux": outflow.reindex(grp.index).values,
            "net_transfer_flux": net_flux.reindex(grp.index).values,
            "ret_20d_avg_pct": (grp["ret_20d_mean"] * 100.0).values,
            "stock_count": grp["stock_count"].values,
        }
    ).sort_values("net_transfer_flux", ascending=False)

    return summary, flux_mat
