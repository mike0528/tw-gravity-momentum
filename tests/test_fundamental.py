"""Tests for Layer 1 Fundamental Gravity & RIM Fair Value."""

from __future__ import annotations

import pandas as pd

from tw_gm.model.fundamental import compute_fundamental_gravity


def test_fundamental_gravity_rim_and_bounds(app_cfg, synthetic_market_data):
    d = synthetic_market_data["dates"][-1]
    out = compute_fundamental_gravity(
        universe_df=synthetic_market_data["universe"],
        prices_df=synthetic_market_data["prices"],
        revenues_df=synthetic_market_data["revenues"],
        financials_df=synthetic_market_data["financials"],
        macro_df=synthetic_market_data["macro"],
        as_of_date=d,
        cfg=app_cfg,
    )
    assert len(out) == len(synthetic_market_data["universe"])
    assert (out["fair_value_low"] < out["fair_value_mid"]).all()
    assert (out["fair_value_mid"] < out["fair_value_high"]).all()
    assert (out["fundamental_score"].between(-3.0, 3.0)).all()
    assert (out["valuation_method"] == "RIM+DuPont").all()


def test_fundamental_handles_missing_financials_fallback(app_cfg, synthetic_market_data):
    d = synthetic_market_data["dates"][-1]
    out = compute_fundamental_gravity(
        universe_df=synthetic_market_data["universe"],
        prices_df=synthetic_market_data["prices"],
        revenues_df=synthetic_market_data["revenues"],
        financials_df=pd.DataFrame(columns=synthetic_market_data["financials"].columns),
        macro_df=synthetic_market_data["macro"],
        as_of_date=d,
        cfg=app_cfg,
    )
    assert not out.empty
    assert (out["valuation_method"] == "MarketMultipleFallback").all()
    assert out["fair_value_mid"].notna().all()
