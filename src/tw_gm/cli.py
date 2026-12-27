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
from tw_gm.validation.coverage import (
    collect_coverage,
    summarize_coverage,
    write_coverage_csv,
)
from tw_gm.validation.ledger import (
    DEFAULT_MODEL_VERSION,
    TAIPEI,
    evaluate_forward_outcomes,
    evaluate_pending_predictions,
    record_forward_prediction,
    record_live_prediction,
    record_missed_forward_run,
    verify_forward_ledger_chain,
)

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
    parser.add_argument(
        "--no-universe-refresh",
        action="store_true",
        help="Keep universe_stocks unchanged (skip core-pool rebuild / config seeding) while still syncing prices.",
    )
    args = parser.parse_args()

    cfg = load_config()
    repo = MarketRepository(cfg.database.resolve_path())
    pipeline = DataPipeline(cfg, repo)
    stats = pipeline.sync_all(
        backfill_finmind=not args.no_finmind,
        max_finmind_tickers=args.max_finmind,
        full_refresh=args.full_refresh,
        refresh_universe=not args.no_universe_refresh,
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
    univ, prices, chips, revs, fins, macro = repo.load_modeling_frames(as_of_date=args.as_of)
    if prices.empty:
        print("No price data found in SQLite. Please run `twgm-sync` first.")
        return

    as_of = args.as_of or str(prices["trade_date"].max())
    if args.as_of is None:
        revs = repo.load_revenues(as_of_date=as_of)
        fins = repo.load_financials(as_of_date=as_of)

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
    univ, prices, chips, revs, fins, macro = repo.load_modeling_frames()
    if prices.empty:
        print("No price data found in SQLite. Please run `twgm-sync` first.")
        return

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


def cmd_ledger() -> None:
    """Premarket append-only forward prediction ledger CLI (P1)."""
    from datetime import datetime

    parser = argparse.ArgumentParser(description="Append-only premarket forward prediction ledger (v2-baseline).")
    parser.add_argument("--decision-date", type=str, default=None, help="Trading day T (YYYY-MM-DD, default: today TPE).")
    parser.add_argument("--model-version", type=str, default=DEFAULT_MODEL_VERSION, help="Model version label.")
    parser.add_argument("--verify", action="store_true", help="Verify SQLite and JSONL hash chains.")
    parser.add_argument("--missed", type=str, default=None, help="Record a missed trading day with reason.")
    parser.add_argument("--allow-late", action="store_true", help="Bypass 09:00 Asia/Taipei premarket check (for dry/test runs).")
    parser.add_argument("--top-n", type=int, default=None, help="Log only top-N stocks (default: full core pool).")
    args = parser.parse_args()

    cfg = load_config()
    repo = MarketRepository(cfg.database.resolve_path())

    if args.verify:
        res = verify_forward_ledger_chain(repo)
        print("=== Forward Ledger Integrity Check ===")
        for k, v in res.items():
            print(f"  {k}: {v}")
        return

    today_tpe = datetime.now(TAIPEI).date().isoformat()
    decision_date = args.decision_date or today_tpe

    if args.missed is not None:
        run_id, head = record_missed_forward_run(
            repo=repo,
            decision_date=decision_date,
            reason=args.missed,
            model_version=args.model_version,
        )
        print(f"Recorded MISSED run: {run_id} | head={head[:16]}...")
        return

    univ, prices, chips, revs, fins, macro = repo.load_modeling_frames()
    if prices.empty:
        print("No price data found in SQLite. Please run `twgm-sync` first.")
        return

    # Premarket rule: TW data <= T-1 (strictly < decision_date), US data < T (includes morning close!)
    prior_tw_dates = sorted(d for d in prices["trade_date"].unique() if d < decision_date)
    if not prior_tw_dates:
        print(f"No Taiwan trading day strictly before {decision_date}.")
        return
    tw_as_of = prior_tw_dates[-1]
    revs = repo.load_revenues(as_of_date=tw_as_of)
    fins = repo.load_financials(as_of_date=tw_as_of)

    engine = GravityMomentumEngine(cfg)
    out = engine.run_snapshot(
        univ, prices, chips, revs, fins, macro,
        as_of_date=tw_as_of,
        us_as_of_date=decision_date,
    )

    run_id, inserted, head = record_forward_prediction(
        repo=repo,
        output=out,
        decision_date=decision_date,
        model_version=args.model_version,
        top_n_to_log=args.top_n,
        enforce_premarket=not args.allow_late,
    )
    eval_cnt = evaluate_forward_outcomes(repo)
    print(f"=== Forward Ledger Recorded ({args.model_version}) ===")
    print(f"  decision_date (T):  {decision_date}")
    print(f"  tw_data_cutoff:     {out.tw_data_cutoff}")
    print(f"  us_data_cutoff:     {out.us_data_cutoff}")
    print(f"  macro_data_cutoff:  {out.macro_data_cutoff}")
    print(f"  missing_flags:      {out.missing_flags}")
    print(f"  run_id:             {run_id}")
    print(f"  rows_inserted:      {inserted}")
    print(f"  outcomes_appended:  {eval_cnt}")
    print(f"  head_sha256:        {head}")


def cmd_ui() -> None:
    app_path = Path(__file__).resolve().parent / "app" / "dashboard.py"
    subprocess.run([sys.executable, "-m", "streamlit", "run", str(app_path)], check=False)


DEFAULT_COVERAGE_OUT = "reports/coverage.csv"


def run_coverage(argv: list[str] | None = None) -> int:
    """Offline coverage inventory of a local SQLite DB -> CSV (fixed columns).

    Only reads the given local DB file (SQLite read-only URI); no network access,
    no config/.env loading, no DB writes.
    """
    parser = argparse.ArgumentParser(
        prog="twgm-coverage",
        description="Generate a per-table/per-field coverage inventory CSV from a local SQLite database (offline, read-only).",
    )
    parser.add_argument("--db", required=True, help="Path to the local SQLite database file (opened read-only).")
    parser.add_argument(
        "--out",
        default=DEFAULT_COVERAGE_OUT,
        help=f"Output CSV path (default: {DEFAULT_COVERAGE_OUT}; reports/ is not tracked by git).",
    )
    args = parser.parse_args(argv)

    db_path = Path(args.db).expanduser()
    if not db_path.is_file():
        print(f"Database not found: {db_path}", file=sys.stderr)
        return 2
    rows = collect_coverage(db_path)
    out_path = write_coverage_csv(rows, Path(args.out).expanduser())

    print("=== Coverage Report ===")
    print(f"  db:  {db_path}")
    print(f"  out: {out_path} ({len(rows)} rows)")
    for table, counts in summarize_coverage(rows).items():
        parts = ", ".join(f"{k}={v}" for k, v in counts.items() if v)
        print(f"  {table}: {parts or 'no rows'}")
    return 0


def cmd_coverage() -> None:
    """Entrypoint for the ``twgm-coverage`` console script."""
    sys.exit(run_coverage())
