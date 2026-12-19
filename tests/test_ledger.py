"""Tests for Live Prediction Ledger recording, outcome reconciliation, and attribution."""

from __future__ import annotations

from tw_gm.db.repository import MarketRepository
from tw_gm.model.engine import GravityMomentumEngine
from tw_gm.validation.attribution import analyze_live_attribution
from tw_gm.validation.ledger import evaluate_pending_predictions, record_live_prediction


def test_live_ledger_lifecycle(tmp_path, app_cfg, synthetic_market_data):
    db_file = tmp_path / "test_ledger.sqlite"
    repo = MarketRepository(db_file)

    repo.upsert_dataframe("universe_stocks", synthetic_market_data["universe"], ["ticker"])
    repo.upsert_dataframe("daily_prices", synthetic_market_data["prices"], ["ticker", "trade_date"])
    repo.upsert_dataframe("macro_series", synthetic_market_data["macro"], ["series_id", "trade_date"])

    dates = synthetic_market_data["dates"]
    snapshot_date = dates[70]  # Leave >20 trading days ahead so 5D and 20D can resolve

    engine = GravityMomentumEngine(app_cfg)
    out = engine.run_snapshot(
        universe_df=synthetic_market_data["universe"],
        prices_df=synthetic_market_data["prices"],
        chips_df=synthetic_market_data["chips"],
        revenues_df=synthetic_market_data["revenues"],
        financials_df=synthetic_market_data["financials"],
        macro_df=synthetic_market_data["macro"],
        as_of_date=snapshot_date,
    )

    run_id, logged = record_live_prediction(repo, out, top_n_to_log=9)
    assert run_id.startswith(snapshot_date)
    assert logged == 9

    # Evaluate 5D and 20D horizons (60D won't have enough future bars yet)
    evaluated = evaluate_pending_predictions(repo, horizons=(5, 20, 60))
    assert evaluated == 18  # 9 stocks * 2 resolved horizons

    # Idempotency check: re-evaluating writes 0 duplicates
    assert evaluate_pending_predictions(repo, horizons=(5, 20, 60)) == 0

    report = analyze_live_attribution(repo)
    assert set(report.horizon_summary["horizon_days"]) == {5, 20}
    assert not report.factor_ic.empty
    assert len(report.insights) >= 2
