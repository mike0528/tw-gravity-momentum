"""CLI entrypoints for tw-gravity-momentum."""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
from pathlib import Path

from tw_gm.backtest.walk_forward import run_walk_forward_backtest
from tw_gm.config import load_config
from tw_gm.data.pipeline import DataPipeline
from tw_gm.db.repository import MarketRepository
from tw_gm.model.engine import GravityMomentumEngine
from tw_gm.validation.attribution import analyze_live_attribution
from tw_gm.validation.ledger import evaluate_pending_predictions, record_live_prediction

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def cmd_sync() -> None:
    parser = argparse.ArgumentParser(description="Sync Taiwan & US/Macro market data to SQLite.")
    parser.add_argument("--no-finmind", action="store_true", help="Skip FinMind historical backfill.")
    parser.add_argument("--max-finmind", type=int, default=60, help="Max tickers per FinMind backfill run.")
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help="Force full 4-year auto-adjusted price backfill and re-sync FinMind financials/FCF.",
    )
    args = parser.parse_args()

    cfg = load_config()
    repo = MarketRepository(cfg.database.resolve_path())
    pipeline = DataPipeline(cfg, repo)
    stats = pipeline.sync_all(
        backfill_finmind=not args.no_finmind,
        max_finmind_tickers=args.max_finmind,
        full_refresh=args.full_refresh,
    )
    eval_cnt = evaluate_pending_predictions(repo)
    print("=== Data Sync Completed ===")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    print(f"  ledger_outcomes_evaluated: {eval_cnt}")


def cmd_run() -> None:
    parser = argparse.ArgumentParser(description="Run latest snapshot prediction and record to live ledger.")
    parser.add_argument("--as-of", type=str, default=None, help="Override as_of_date (YYYY-MM-DD).")
    parser.add_argument("--no-log", action="store_true", help="Do not record snapshot to prediction_ledger.")
    args = parser.parse_args()

    cfg = load_config()
    repo = MarketRepository(cfg.database.resolve_path())
    univ = repo.load_universe(core_only=True)
    prices = repo.load_prices()
    if prices.empty:
        print("No price data found in SQLite. Please run `twgm-sync` first.")
        return

    as_of = args.as_of or str(prices["trade_date"].max())
    chips = repo.load_chips()
    revs = repo.load_revenues(as_of_date=as_of)
    fins = repo.load_financials(as_of_date=as_of)
    macro = repo.load_macro()

    engine = GravityMomentumEngine(cfg)
    out = engine.run_snapshot(univ, prices, chips, revs, fins, macro, as_of_date=as_of)

    print(f"\n=== 台股引力與動能移轉預判 ({out.as_of_date}) ===")
    print(f"主導市場體制: {out.regime.dominant_label} ({out.regime.dominant_regime})")
    print("體制機率分佈:", {k: f"{v:.1%}" for k, v in out.regime.probabilities.items()})
    print(f"建議現金比例: {out.regime.recommended_cash_pct:.1%}")
    print(f"台股隱含 ERP: {out.macro.tw_erp:.2%} | M1B-M2 剪刀差: {out.macro.m1b_m2_spread:+.2f}%")

    if not out.rankings.empty:
        cols = [
            "ticker", "name", "sector_key", "close", "fair_value_mid",
            "valuation_gap_pct", "fundamental_score", "momentum_score",
            "composite_score", "recommended_weight", "action_signal",
        ]
        avail = [c for c in cols if c in out.rankings.columns]
        print("\n--- Top 15 選股建議 ---")
        print(out.rankings[avail].head(15).to_string(index=False))

    if not args.no_log:
        run_id, logged = record_live_prediction(repo, out)
        eval_cnt = evaluate_pending_predictions(repo)
        print(f"\n已寫入即時推演印證帳本 run_id={run_id} (筆數={logged}, 本次新結算={eval_cnt})")


def cmd_backtest() -> None:
    parser = argparse.ArgumentParser(description="Run Point-in-Time Walk-Forward backtest.")
    parser.add_argument("--start", type=str, default=None, help="Backtest start date (YYYY-MM-DD).")
    parser.add_argument("--end", type=str, default=None, help="Backtest end date (YYYY-MM-DD).")
    parser.add_argument("--rebalance", type=int, default=10, help="Rebalance interval in trading days.")
    args = parser.parse_args()

    cfg = load_config()
    repo = MarketRepository(cfg.database.resolve_path())
    univ = repo.load_universe(core_only=True)
    prices = repo.load_prices()
    if prices.empty:
        print("No price data found in SQLite. Please run `twgm-sync` first.")
        return
    chips = repo.load_chips()
    revs = repo.load_revenues()
    fins = repo.load_financials()
    macro = repo.load_macro()

    res = run_walk_forward_backtest(
        cfg=cfg,
        universe_df=univ,
        prices_df=prices,
        chips_df=chips,
        revenues_df=revs,
        financials_df=fins,
        macro_df=macro,
        start_date=args.start,
        end_date=args.end,
        rebalance_days=args.rebalance,
    )
    if not res.summary:
        print("Insufficient historical data for walk-forward backtest.")
        return

    print("\n=== Walk-Forward 無前視偏誤歷史回測結果 ===")
    for k, v in res.summary.items():
        print(f"  {k}: {v:.2f}")
    if not res.regime_breakdown.empty:
        print("\n--- 各市場體制分層績效 ---")
        print(res.regime_breakdown.to_string(index=False))

    attr = analyze_live_attribution(repo)
    print("\n--- 即時推演帳本現況 ---")
    for line in attr.insights:
        print(f"  * {line}")


def cmd_ui() -> None:
    app_path = Path(__file__).resolve().parent / "app" / "dashboard.py"
    subprocess.run([sys.executable, "-m", "streamlit", "run", str(app_path)], check=False)
