"""Regression tests verifying all Critical (C1-C10) & Major fixes from QA_Review_Report.md."""

from __future__ import annotations

import numpy as np
import pandas as pd

from tw_gm.backtest.walk_forward import _summarize_performance
from tw_gm.data.finmind_client import _de_cumulate_ytd, _estimate_shares
from tw_gm.data.twse_tpex import _is_common_stock_code
from tw_gm.model.engine import GravityMomentumEngine, ScenarioOverrides
from tw_gm.model.momentum_field import align_macro_for_taiwan_close, compute_momentum_transfer_field
from tw_gm.model.fundamental import compute_fundamental_gravity


def test_common_stock_code_excludes_etf_and_tdr():
    assert _is_common_stock_code("2330") is True
    assert _is_common_stock_code("6415") is True
    assert _is_common_stock_code("0050") is False
    assert _is_common_stock_code("0052") is False
    assert _is_common_stock_code("9105") is False
    assert _is_common_stock_code("23301") is False


def test_flexible_par_value_share_estimation():
    # Example: NT$2.5 par value stock (like 2327 / 6415)
    ni = 1_000_000_000.0
    eps = 2.5
    capital = 1_000_000_000.0  # 400M shares at NT$2.5 par (NOT 100M shares at NT$10 par)
    shares = _estimate_shares(ni=ni, eps=eps, capital=capital)
    assert shares is not None
    assert np.isclose(shares, 400_000_000.0, rtol=1e-6)


def test_ytd_cash_flow_decumulation():
    ytd = pd.Series(
        [10.0, 22.0, 35.0, 50.0, 12.0, 25.0],
        index=["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30"],
    )
    q = _de_cumulate_ytd(ytd)
    assert np.isclose(q.loc["2025-03-31"], 10.0)
    assert np.isclose(q.loc["2025-06-30"], 12.0)
    assert np.isclose(q.loc["2025-09-30"], 13.0)
    assert np.isclose(q.loc["2025-12-31"], 15.0)
    assert np.isclose(q.loc["2026-03-31"], 12.0)
    assert np.isclose(q.loc["2026-06-30"], 13.0)


def test_cross_timezone_no_us_lookahead(app_cfg, synthetic_market_data):
    d = synthetic_market_data["dates"][-1]
    macro = synthetic_market_data["macro"].copy()

    # Mutate US close ON `d` (which closes 15.5 hours AFTER Taiwan close on `d`)
    aligned_orig = align_macro_for_taiwan_close(macro, d)
    assert aligned_orig[aligned_orig["series_id"] == "^SOX"]["trade_date"].max() < d
    assert aligned_orig[aligned_orig["series_id"] == "TSM"]["trade_date"].max() < d

    macro_shocked = macro.copy()
    mask = (macro_shocked["series_id"].isin(["^SOX", "NVDA", "TSM"])) & (macro_shocked["trade_date"] == d)
    macro_shocked.loc[mask, "value"] *= 10.0

    engine = GravityMomentumEngine(app_cfg)
    out1 = engine.run_snapshot(
        synthetic_market_data["universe"],
        synthetic_market_data["prices"],
        synthetic_market_data["chips"],
        synthetic_market_data["revenues"],
        synthetic_market_data["financials"],
        macro,
        as_of_date=d,
    )
    out2 = engine.run_snapshot(
        synthetic_market_data["universe"],
        synthetic_market_data["prices"],
        synthetic_market_data["chips"],
        synthetic_market_data["revenues"],
        synthetic_market_data["financials"],
        macro_shocked,
        as_of_date=d,
    )
    assert np.allclose(
        out1.rankings.sort_values("ticker")["composite_score"].to_numpy(),
        out2.rankings.sort_values("ticker")["composite_score"].to_numpy(),
        atol=1e-9,
    )
    assert out1.regime.probabilities == out2.regime.probabilities


def test_waterfall_exact_parity(app_cfg, synthetic_market_data):
    d = synthetic_market_data["dates"][-1]
    engine = GravityMomentumEngine(app_cfg)
    out = engine.run_snapshot(
        synthetic_market_data["universe"],
        synthetic_market_data["prices"],
        synthetic_market_data["chips"],
        synthetic_market_data["revenues"],
        synthetic_market_data["financials"],
        synthetic_market_data["macro"],
        as_of_date=d,
        scenario=ScenarioOverrides(us_tech_shock=-0.4, fundamental_tilt=0.15),
    )
    rk = out.rankings
    wf_sum = (
        rk["contrib_fundamental"]
        + rk["contrib_us_fx"]
        + rk["contrib_chip"]
        + rk["contrib_flux"]
        + rk["contrib_trend"]
        + rk["contrib_retail"]
        + rk["contrib_mom_clip"]
        + rk["contrib_guard"]
        + rk["scenario_adj"]
    )
    assert np.allclose(wf_sum.to_numpy(), rk["composite_score"].to_numpy(), atol=1e-9)


def test_mdd_includes_period_one_loss():
    rec = pd.DataFrame(
        {
            "port_net_ret": [-0.10, 0.05, 0.02],
            "nav": [0.90, 0.945, 0.9639],
            "bench_nav": [0.95, 1.00, 1.02],
            "excess_ret": [-0.05, 0.0, 0.0],
            "rank_ic": [0.05, 0.08, 0.02],
            "turnover": [0.2, 0.2, 0.2],
        }
    )
    s = _summarize_performance(rec, rebalance_days=10)
    # Initial peak is 1.0 -> nav 0.90 is a -10% drawdown
    assert np.isclose(s["max_drawdown_pct"], -10.0, atol=1e-4)
