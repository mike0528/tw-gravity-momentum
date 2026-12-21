"""Regression tests for v2 upgrades: TTC cyclical ROE, Core-Satellite, technicals, and names."""

from __future__ import annotations

import numpy as np
import pandas as pd

from tw_gm.model.engine import GravityMomentumEngine
from tw_gm.model.fundamental import compute_fundamental_gravity
from tw_gm.model.technicals import build_decision_card, compute_technical_series


def test_cyclical_ttc_roe_caps_peak_overvaluation(app_cfg, synthetic_market_data):
    d = synthetic_market_data["dates"][-1]
    # Force shipping ticker 2603 to have extreme peak ROE (12% quarterly = 48% annual)
    fins = synthetic_market_data["financials"].copy()
    fins.loc[fins["ticker"] == "2603", "roe"] = 0.12
    fins.loc[fins["ticker"] == "2603", "eps"] = 25.0
    fins.loc[fins["ticker"] == "2603", "bvps"] = 100.0

    # Normal semiconductor leader (2330) with same peak ROE
    fins.loc[fins["ticker"] == "2330", "roe"] = 0.12
    fins.loc[fins["ticker"] == "2330", "eps"] = 25.0
    fins.loc[fins["ticker"] == "2330", "bvps"] = 100.0

    out = compute_fundamental_gravity(
        universe_df=synthetic_market_data["universe"],
        prices_df=synthetic_market_data["prices"],
        revenues_df=synthetic_market_data["revenues"],
        financials_df=fins,
        macro_df=synthetic_market_data["macro"],
        as_of_date=d,
        cfg=app_cfg,
    )
    r_cyc = out[out["ticker"] == "2603"].iloc[0]
    r_norm = out[out["ticker"] == "2330"].iloc[0]
    assert r_cyc["roe_mode"] == "Cyclical-TTC"
    assert r_norm["roe_mode"] == "Normal"
    # Cyclical stock fair value must be materially more conservative than non-cyclical peer
    assert r_cyc["fair_value_mid"] < r_norm["fair_value_mid"]


def test_core_satellite_vs_pure_alpha_and_no_none_names(app_cfg, synthetic_market_data):
    d = synthetic_market_data["dates"][-1]
    # Remove one ticker name in universe to simulate missing name fallback
    univ = synthetic_market_data["universe"].copy()
    univ.loc[univ["ticker"] == "2454", "name"] = ""

    cfg_cs = app_cfg.model_copy(deep=True)
    cfg_cs.portfolio.mode = "core_satellite"
    cfg_pa = app_cfg.model_copy(deep=True)
    cfg_pa.portfolio.mode = "pure_alpha"

    out_cs = GravityMomentumEngine(cfg_cs).run_snapshot(
        univ, synthetic_market_data["prices"], synthetic_market_data["chips"],
        synthetic_market_data["revenues"], synthetic_market_data["financials"],
        synthetic_market_data["macro"], as_of_date=d,
    )
    out_pa = GravityMomentumEngine(cfg_pa).run_snapshot(
        univ, synthetic_market_data["prices"], synthetic_market_data["chips"],
        synthetic_market_data["revenues"], synthetic_market_data["financials"],
        synthetic_market_data["macro"], as_of_date=d,
    )

    # Zero None/empty names
    assert (out_cs.rankings["name"].notna()).all()
    assert (out_cs.rankings["name"].astype(str).str.strip() != "").all()

    # Core-Satellite guarantees positive anchor weight on core ticker 2330
    w_2330_cs = float(out_cs.rankings.loc[out_cs.rankings["ticker"] == "2330", "recommended_weight"].iloc[0])
    assert w_2330_cs > 0.0
    assert out_cs.rankings["recommended_weight"].sum() <= (1.0 - out_cs.regime.recommended_cash_pct) + 1e-3
    assert out_pa.rankings["recommended_weight"].sum() <= (1.0 - out_pa.regime.recommended_cash_pct) + 1e-3


def test_technicals_and_decision_card(app_cfg, synthetic_market_data):
    d = synthetic_market_data["dates"][-1]
    t_prices = synthetic_market_data["prices"][synthetic_market_data["prices"]["ticker"] == "2330"]
    tech = compute_technical_series(t_prices)
    assert {"ma5", "ma20", "ma60", "rsi14", "macd_dif", "macd_hist", "bb_upper"}.issubset(tech.columns)
    assert tech["rsi14"].between(0.0, 100.0).all()

    out = GravityMomentumEngine(app_cfg).run_snapshot(
        synthetic_market_data["universe"], synthetic_market_data["prices"], synthetic_market_data["chips"],
        synthetic_market_data["revenues"], synthetic_market_data["financials"],
        synthetic_market_data["macro"], as_of_date=d,
    )
    row = out.rankings[out.rankings["ticker"] == "2330"].iloc[0]
    card = build_decision_card(row, tech)
    assert card.ticker == "2330"
    assert len(card.checklist) == 6
    assert card.support_60d <= card.resistance_60d
    assert np.isfinite(card.ref_stop_loss)


def test_technicals_short_history_does_not_false_pass(app_cfg, synthetic_market_data):
    d = synthetic_market_data["dates"][-1]
    t_prices = synthetic_market_data["prices"][synthetic_market_data["prices"]["ticker"] == "2330"].tail(15)
    tech = compute_technical_series(t_prices)
    out = GravityMomentumEngine(app_cfg).run_snapshot(
        synthetic_market_data["universe"], synthetic_market_data["prices"], synthetic_market_data["chips"],
        synthetic_market_data["revenues"], synthetic_market_data["financials"],
        synthetic_market_data["macro"], as_of_date=d,
    )
    row = out.rankings[out.rankings["ticker"] == "2330"].iloc[0]
    card = build_decision_card(row, tech)
    assert card.ma_alignment == "歷史資料不足"
    ma_check = [c for c in card.checklist if c[1] == "站穩月線與季線"][0]
    assert ma_check[0] is False


def test_core_satellite_enforces_combined_caps_and_excludes_sell_signal(app_cfg):
    cfg = app_cfg.model_copy(deep=True)
    cfg.portfolio.mode = "core_satellite"
    cfg.portfolio.max_single_weight = 0.12
    cfg.portfolio.max_single_weight_leader = 0.25
    cfg.portfolio.max_sector_weight = 0.35
    cfg.portfolio.core_tickers = ["2330", "2454", "2317", "2881", "2882"]

    ranked = pd.DataFrame(
        [
            {"ticker": "2330", "sector_key": "semiconductor", "composite_score": 1.2, "vol_20d": 0.25, "is_attention": 0},
            {"ticker": "2454", "sector_key": "semiconductor", "composite_score": -0.65, "vol_20d": 0.28, "is_attention": 0},
            {"ticker": "3711", "sector_key": "semiconductor", "composite_score": 0.9, "vol_20d": 0.22, "is_attention": 0},
            {"ticker": "2317", "sector_key": "ai_server_hardware", "composite_score": 0.8, "vol_20d": 0.24, "is_attention": 0},
            {"ticker": "2382", "sector_key": "ai_server_hardware", "composite_score": 0.7, "vol_20d": 0.25, "is_attention": 0},
            {"ticker": "2881", "sector_key": "financials", "composite_score": 0.6, "vol_20d": 0.18, "is_attention": 0},
            {"ticker": "2882", "sector_key": "financials", "composite_score": 0.5, "vol_20d": 0.18, "is_attention": 0},
            {"ticker": "2603", "sector_key": "shipping_cyclical", "composite_score": 0.4, "vol_20d": 0.30, "is_attention": 0},
        ]
    )
    engine = GravityMomentumEngine(cfg)
    w = engine._allocate_weights(ranked, cash_pct=0.03, dominant_regime="hot_money", portfolio_mode="core_satellite")
    ranked["w"] = w

    # 2454 has composite_score <= -0.45 -> must receive 0.0 weight even though it's in core_tickers
    assert float(ranked.loc[ranked["ticker"] == "2454", "w"].iloc[0]) == 0.0
    # Combined Core+Satellite sector weight must never exceed max_sector_weight (0.35)
    for sec, sec_sum in ranked.groupby("sector_key")["w"].sum().items():
        assert sec_sum <= cfg.portfolio.max_sector_weight + 1e-3, f"Sector {sec} exceeded cap: {sec_sum}"
    # Single-stock leader / normal caps respected
    for r in ranked.itertuples(index=False):
        cap = cfg.portfolio.max_single_weight_leader if r.ticker in cfg.portfolio.core_tickers else cfg.portfolio.max_single_weight
        assert r.w <= cap + 1e-3
