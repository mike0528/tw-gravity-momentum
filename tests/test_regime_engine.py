"""Tests for Layer 3 Regime Engine, Scenario Sliders, and Walk-Forward Backtest."""

from __future__ import annotations

import numpy as np

from tw_gm.backtest.walk_forward import run_walk_forward_backtest
from tw_gm.model.engine import GravityMomentumEngine, ScenarioOverrides


def test_engine_regime_weights_and_portfolio_caps(app_cfg, synthetic_market_data):
    d = synthetic_market_data["dates"][-1]
    engine = GravityMomentumEngine(app_cfg)
    out = engine.run_snapshot(
        universe_df=synthetic_market_data["universe"],
        prices_df=synthetic_market_data["prices"],
        chips_df=synthetic_market_data["chips"],
        revenues_df=synthetic_market_data["revenues"],
        financials_df=synthetic_market_data["financials"],
        macro_df=synthetic_market_data["macro"],
        as_of_date=d,
    )
    # Soft probabilities sum to 1
    assert np.isclose(sum(out.regime.probabilities.values()), 1.0, atol=1e-6)
    assert np.isclose(sum(out.regime.blended_weights.values()), 1.0, atol=1e-6)

    rk = out.rankings
    assert not rk.empty
    # Single-stock weight cap respected (core leaders use max_single_weight_leader in core_satellite mode)
    core_set = set(app_cfg.portfolio.core_tickers)
    for r in rk.itertuples(index=False):
        cap = (
            app_cfg.portfolio.max_single_weight_leader
            if (app_cfg.portfolio.mode == "core_satellite" and r.ticker in core_set)
            else app_cfg.portfolio.max_single_weight
        )
        assert r.recommended_weight <= cap + 1e-4
    # Total invested weight <= 1 - cash_pct
    assert rk["recommended_weight"].sum() <= (1.0 - out.regime.recommended_cash_pct) + 1e-3

    # Scenario override: forcing state guard shifts regime probabilities toward panic_guard
    out_guard = engine.run_snapshot(
        universe_df=synthetic_market_data["universe"],
        prices_df=synthetic_market_data["prices"],
        chips_df=synthetic_market_data["chips"],
        revenues_df=synthetic_market_data["revenues"],
        financials_df=synthetic_market_data["financials"],
        macro_df=synthetic_market_data["macro"],
        as_of_date=d,
        scenario=ScenarioOverrides(force_state_guard=True),
    )
    assert out_guard.regime.probabilities["panic_guard"] > out.regime.probabilities["panic_guard"]


def test_walk_forward_backtest_runs(app_cfg, synthetic_market_data):
    res = run_walk_forward_backtest(
        cfg=app_cfg,
        universe_df=synthetic_market_data["universe"],
        prices_df=synthetic_market_data["prices"],
        chips_df=synthetic_market_data["chips"],
        revenues_df=synthetic_market_data["revenues"],
        financials_df=synthetic_market_data["financials"],
        macro_df=synthetic_market_data["macro"],
        rebalance_days=5,
        min_warmup_days=65,
    )
    assert res.summary["periods"] >= 3
    assert not res.equity_curve.empty
    assert not res.regime_breakdown.empty
