"""Layer 3: Four-Regime Market State Detector & Dynamic Coupling Weights.

Classifies Taiwan's shallow-dish market into soft probabilities over 4 regimes:
1. hot_money: Foreign inflow, TWD strong, SOX/AI rally, expansionary liquidity.
2. sector_rotation: Range-bound / high-level consolidation, institutional divergence & capital shifting.
3. panic_guard: Sharp drawdown, VIX spike, margin-call stress, State Fund / 8-Gov-Bank support.
4. macro_tighten: Contracting NDC cycle, negative/low ERP, elevated US10Y / tight M1B-M2.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

import numpy as np
import pandas as pd

from tw_gm.config import AppConfig
from tw_gm.model.fundamental import MacroBaseline
from tw_gm.model.momentum_field import align_macro_for_taiwan_close

REGIME_LABELS = {
    "hot_money": "熱錢外溢多頭",
    "sector_rotation": "高檔震盪挪移",
    "panic_guard": "恐慌殺盤護盤",
    "macro_tighten": "景氣下行緊縮",
}


@dataclass
class RegimeState:
    as_of_date: str
    dominant_regime: str
    dominant_label: str
    probabilities: Dict[str, float]
    blended_weights: Dict[str, float]
    recommended_cash_pct: float
    diagnostics: Dict[str, float]


def detect_market_regime(
    macro_df: pd.DataFrame,
    macro_base: MacroBaseline,
    market_guard_intensity: float,
    as_of_date: str,
    cfg: AppConfig,
    force_guard_flag: bool = False,
    us_as_of_date: str | None = None,
) -> RegimeState:
    """Compute soft regime probabilities and blended model weights as of `as_of_date`."""
    # Respect separate TW (<= as_of_date) and US (< us_as_of_date) cutoffs
    m_sub = align_macro_for_taiwan_close(macro_df, as_of_date, us_as_of_date=us_as_of_date)
    m_piv = (
        m_sub.pivot_table(index="trade_date", columns="series_id", values="value").sort_index()
        if not m_sub.empty
        else pd.DataFrame()
    )

    def ret(col: str, n: int) -> float:
        if m_piv.empty or col not in m_piv.columns:
            return 0.0
        s = m_piv[col].dropna()
        if len(s) <= n:
            return 0.0
        return float(s.iloc[-1] / s.iloc[-1 - n] - 1.0)

    def latest(col: str, default: float) -> float:
        if m_piv.empty or col not in m_piv.columns:
            return default
        s = m_piv[col].dropna()
        return float(s.iloc[-1]) if not s.empty else default

    sox_20d = ret("^SOX", 20)
    twii_20d = ret("^TWII", 20)
    fx_20d = ret("TWD=X", 20)  # <0 means TWD appreciating
    vix = latest("^VIX", 18.0)

    # Unnormalized log-odds / affinity scores for each regime
    s_hot = (
        1.5 * np.tanh(sox_20d / 0.06)
        + 1.2 * np.tanh(-fx_20d / 0.015)
        + 0.8 * np.tanh(macro_base.m1b_m2_spread / 2.0)
        + 0.5 * np.tanh((macro_base.ndc_score - 26.0) / 8.0)
        - 1.0 * max(0.0, (vix - 22.0) / 10.0)
    )

    s_rotate = (
        1.0
        - 0.8 * abs(np.tanh(twii_20d / 0.06))
        + 0.6 * np.tanh((macro_base.ndc_score - 23.0) / 10.0)
    )

    guard_eff = 1.0 if force_guard_flag else market_guard_intensity
    s_panic = (
        2.2 * max(0.0, -twii_20d / 0.07)
        + 1.3 * max(0.0, (vix - 22.0) / 10.0)
        + 1.8 * guard_eff
        - 0.6
    )

    s_tighten = (
        1.4 * max(0.0, (23.0 - macro_base.ndc_score) / 8.0)
        + 1.0 * max(0.0, -macro_base.m1b_m2_spread / 2.5)
        + 0.9 * max(0.0, (macro_base.us10y - 0.043) / 0.01)
        + 0.6 * max(0.0, fx_20d / 0.02)
        - 0.4
    )

    logits = np.array([s_hot, s_rotate, s_panic, s_tighten], dtype=float)
    logits = logits - np.max(logits)
    exp_l = np.exp(logits * 1.4)
    probs_arr = exp_l / np.sum(exp_l)
    keys = ["hot_money", "sector_rotation", "panic_guard", "macro_tighten"]
    probs = {k: float(v) for k, v in zip(keys, probs_arr)}

    dom_key = keys[int(np.argmax(probs_arr))]

    # Blend layer weights smoothly using regime probabilities
    w_fund = 0.0
    w_mom = 0.0
    w_guard = 0.0
    cash_pct = 0.0
    for k in keys:
        rw = cfg.model.regime_weights[k]
        p = probs[k]
        w_fund += p * rw.fundamental
        w_mom += p * rw.momentum
        w_guard += p * rw.policy_guard
        cash_pct += p * rw.recommended_cash_pct

    total_w = w_fund + w_mom + w_guard
    if total_w > 0:
        w_fund /= total_w
        w_mom /= total_w
        w_guard /= total_w

    return RegimeState(
        as_of_date=as_of_date,
        dominant_regime=dom_key,
        dominant_label=REGIME_LABELS[dom_key],
        probabilities=probs,
        blended_weights={
            "fundamental": float(w_fund),
            "momentum": float(w_mom),
            "policy_guard": float(w_guard),
        },
        recommended_cash_pct=float(np.clip(cash_pct, 0.05, 0.60)),
        diagnostics={
            "sox_20d_pct": sox_20d * 100.0,
            "twii_20d_pct": twii_20d * 100.0,
            "usdtwd_20d_pct": fx_20d * 100.0,
            "vix": vix,
            "us10y_pct": macro_base.us10y * 100.0,
            "ndc_score": macro_base.ndc_score,
            "m1b_m2_spread": macro_base.m1b_m2_spread,
            "guard_intensity": guard_eff,
        },
    )
