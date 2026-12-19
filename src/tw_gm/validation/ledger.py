"""Live Prediction Ledger: records current snapshots and evaluates 5D/20D/60D outcomes."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Iterable, Tuple

import pandas as pd

from tw_gm.backtest.pit_aligner import trading_offset_date
from tw_gm.db.repository import MarketRepository
from tw_gm.model.engine import EngineOutput


def record_live_prediction(
    repo: MarketRepository,
    output: EngineOutput,
    top_n_to_log: int = 30,
) -> Tuple[str, int]:
    """Persist current model snapshot (Top-N + watchlist + bottom tail) to prediction_ledger."""
    if output.rankings.empty:
        return "", 0

    df = output.rankings
    top_part = df.head(top_n_to_log)
    watch_part = df[df["is_watchlist"] == 1]
    tail_part = df.tail(5)
    subset = pd.concat([top_part, watch_part, tail_part], ignore_index=True).drop_duplicates("ticker")

    run_id = f"{output.as_of_date}_{uuid.uuid4().hex[:8]}"
    now_str = datetime.now().isoformat(timespec="seconds")
    probs_json = json.dumps(output.regime.probabilities, ensure_ascii=False)
    scen_json = json.dumps(asdict(output.scenario), ensure_ascii=False)

    rows = []
    for r in subset.itertuples(index=False):
        breakdown = {
            "fundamental_score": round(float(r.fundamental_score), 4),
            "momentum_score": round(float(r.momentum_score), 4),
            "us_fx_score": round(float(r.us_fx_score), 4),
            "chip_flow_score": round(float(r.chip_flow_score), 4),
            "sector_flux_score": round(float(r.sector_flux_score), 4),
            "retail_penalty": round(float(r.retail_penalty), 4),
            "policy_guard_score": round(float(r.policy_guard_score), 4),
            "scenario_adj": round(float(r.scenario_adj), 4),
            "valuation_gap_pct": round(float(r.valuation_gap_pct), 2),
        }
        rows.append(
            {
                "run_id": run_id,
                "as_of_date": output.as_of_date,
                "created_at": now_str,
                "ticker": str(r.ticker),
                "sector_key": str(r.sector_key),
                "regime_label": output.regime.dominant_label,
                "regime_probs_json": probs_json,
                "scenario_json": scen_json,
                "entry_price": float(r.close),
                "fair_value_mid": float(r.fair_value_mid),
                "fundamental_score": float(r.fundamental_score),
                "momentum_score": float(r.momentum_score),
                "policy_guard_score": float(r.policy_guard_score),
                "composite_score": float(r.composite_score),
                "recommended_weight": float(r.recommended_weight),
                "expected_direction": int(r.expected_direction),
                "factor_breakdown_json": json.dumps(breakdown, ensure_ascii=False),
            }
        )

    inserted = repo.upsert_dataframe("prediction_ledger", pd.DataFrame(rows), ["run_id", "ticker"])
    return run_id, inserted


def evaluate_pending_predictions(
    repo: MarketRepository,
    horizons: Iterable[int] = (5, 20, 60),
) -> int:
    """Reconcile open predictions against realized prices and TAIEX benchmark."""
    ledger = repo.load_ledger()
    if ledger.empty:
        return 0

    existing_outcomes = repo.load_outcomes()
    done_keys = set()
    if not existing_outcomes.empty:
        done_keys = set(
            zip(
                existing_outcomes["run_id"],
                existing_outcomes["ticker"],
                existing_outcomes["horizon_days"],
            )
        )

    prices = repo.load_prices(start_date=ledger["as_of_date"].min())
    if prices.empty:
        return 0
    p_pivot = prices.pivot_table(index="trade_date", columns="ticker", values="close").sort_index()
    calendar = list(p_pivot.index)

    macro = repo.load_macro(series_ids=["^TWII", "0050.TW"], start_date=ledger["as_of_date"].min())
    bench_map: dict[str, float] = {}
    if not macro.empty:
        for sym in ["^TWII", "0050.TW"]:
            sub = macro[macro["series_id"] == sym].sort_values("trade_date")
            if not sub.empty:
                bench_map = sub.set_index("trade_date")["value"].reindex(calendar).ffill().dropna().to_dict()
                if bench_map:
                    break

    now_str = datetime.now().isoformat(timespec="seconds")
    new_outcomes = []

    for r in ledger.itertuples(index=False):
        t = str(r.ticker)
        d0 = str(r.as_of_date)
        entry_p = float(r.entry_price)
        if entry_p <= 0 or t not in p_pivot.columns:
            continue

        for h in horizons:
            key = (str(r.run_id), t, int(h))
            if key in done_keys:
                continue
            eval_dt = trading_offset_date(calendar, d0, int(h))
            if not eval_dt:
                continue
            actual_p = p_pivot.loc[eval_dt, t] if eval_dt in p_pivot.index else None
            if actual_p is None or pd.isna(actual_p) or float(actual_p) <= 0:
                continue

            act_ret = float(actual_p) / entry_p - 1.0
            if d0 in bench_map and eval_dt in bench_map and bench_map[d0] > 0:
                bench_ret = bench_map[eval_dt] / bench_map[d0] - 1.0
            else:
                # Skip rather than silently distorting excess_return with benchmark=0.0
                continue
            excess = act_ret - bench_ret

            exp_dir = int(r.expected_direction)
            if exp_dir > 0:
                hit = 1 if excess > 0 else 0
            elif exp_dir < 0:
                hit = 1 if excess < 0 else 0
            else:
                hit = 1 if abs(excess) < 0.03 else 0

            new_outcomes.append(
                {
                    "run_id": str(r.run_id),
                    "ticker": t,
                    "horizon_days": int(h),
                    "eval_date": eval_dt,
                    "actual_price": float(actual_p),
                    "actual_return": act_ret,
                    "benchmark_return": bench_ret,
                    "excess_return": excess,
                    "direction_hit": hit,
                    "evaluated_at": now_str,
                }
            )

    if not new_outcomes:
        return 0
    return repo.upsert_dataframe(
        "prediction_outcomes",
        pd.DataFrame(new_outcomes),
        ["run_id", "ticker", "horizon_days"],
    )
