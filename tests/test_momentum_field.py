"""Tests for Layer 2 Shallow-Dish Momentum-Transfer Field."""

from __future__ import annotations

from tw_gm.model.fundamental import compute_fundamental_gravity
from tw_gm.model.momentum_field import compute_momentum_transfer_field


def test_momentum_field_and_sector_flux(app_cfg, synthetic_market_data):
    d = synthetic_market_data["dates"][-1]
    fund = compute_fundamental_gravity(
        universe_df=synthetic_market_data["universe"],
        prices_df=synthetic_market_data["prices"],
        revenues_df=synthetic_market_data["revenues"],
        financials_df=synthetic_market_data["financials"],
        macro_df=synthetic_market_data["macro"],
        as_of_date=d,
        cfg=app_cfg,
    )
    mom, snap = compute_momentum_transfer_field(
        universe_df=synthetic_market_data["universe"],
        prices_df=synthetic_market_data["prices"],
        chips_df=synthetic_market_data["chips"],
        macro_df=synthetic_market_data["macro"],
        fundamental_df=fund,
        as_of_date=d,
        cfg=app_cfg,
    )
    assert len(mom) == len(synthetic_market_data["universe"])
    assert (mom["momentum_score"].between(-3.0, 3.0)).all()
    # Day trading overheat stock (2603 set to 48% > 45%) should receive retail penalty < 0
    row_2603 = mom[mom["ticker"] == "2603"].iloc[0]
    assert row_2603["retail_penalty"] <= 0.0

    # Transfer matrix should be non-negative and square across sectors
    assert not snap.sector_summary.empty
    assert (snap.transfer_matrix.to_numpy() >= 0.0).all()
    assert snap.transfer_matrix.shape[0] == snap.transfer_matrix.shape[1]
