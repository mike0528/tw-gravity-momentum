"""Point-in-Time Walk-Forward Historical Backtest Engine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from tw_gm.config import AppConfig
from tw_gm.model.engine import GravityMomentumEngine, ScenarioOverrides


@dataclass
class BacktestResult:
    equity_curve: pd.DataFrame
    period_records: pd.DataFrame
    summary: Dict[str, float]
    regime_breakdown: pd.DataFrame


def run_walk_forward_backtest(
    cfg: AppConfig,
    universe_df: pd.DataFrame,
    prices_df: pd.DataFrame,
    chips_df: pd.DataFrame,
    revenues_df: pd.DataFrame,
    financials_df: pd.DataFrame,
    macro_df: pd.DataFrame,
    start_date: str | None = None,
    end_date: str | None = None,
    rebalance_days: int = 10,
    min_warmup_days: int = 65,
    scenario: ScenarioOverrides | None = None,
) -> BacktestResult:
    """Execute strict point-in-time rolling backtest with Taiwan fees and tax."""
    if prices_df.empty:
        return BacktestResult(pd.DataFrame(), pd.DataFrame(), {}, pd.DataFrame())

    p_pivot = prices_df.pivot_table(index="trade_date", columns="ticker", values="close").sort_index()
    all_dates = list(p_pivot.index)
    if len(all_dates) <= min_warmup_days + rebalance_days:
        return BacktestResult(pd.DataFrame(), pd.DataFrame(), {}, pd.DataFrame())

    # Benchmark series (^TWII or 0050.TW or equal-weight fallback)
    bench_s = _get_benchmark_series(macro_df, p_pivot)

    eval_dates = [
        d for i, d in enumerate(all_dates)
        if i >= min_warmup_days
        and (start_date is None or d >= start_date)
        and (end_date is None or d <= end_date)
    ]
    rebal_dates = eval_dates[::rebalance_days]
    if len(rebal_dates) < 2:
        return BacktestResult(pd.DataFrame(), pd.DataFrame(), {}, pd.DataFrame())

    engine = GravityMomentumEngine(cfg)
    prev_weights: Dict[str, float] = {}
    nav = 1.0
    bench_nav = 1.0
    period_rows: List[dict] = []

    for idx in range(len(rebal_dates) - 1):
        t0 = rebal_dates[idx]
        t1 = rebal_dates[idx + 1]

        # Strict PIT slice: only data observable on or before t0
        p_slice = prices_df[prices_df["trade_date"] <= t0]
        c_slice = chips_df[chips_df["trade_date"] <= t0] if not chips_df.empty else chips_df
        r_slice = revenues_df[revenues_df["publish_date"] <= t0] if not revenues_df.empty else revenues_df
        f_slice = financials_df[financials_df["publish_date"] <= t0] if not financials_df.empty else financials_df
        m_slice = macro_df[macro_df["trade_date"] <= t0] if not macro_df.empty else macro_df

        out = engine.run_snapshot(
            universe_df=universe_df,
            prices_df=p_slice,
            chips_df=c_slice,
            revenues_df=r_slice,
            financials_df=f_slice,
            macro_df=m_slice,
            as_of_date=t0,
            scenario=scenario,
        )
        if out.rankings.empty:
            continue

        new_weights = {
            str(r.ticker): float(r.recommended_weight)
            for r in out.rankings.itertuples(index=False)
            if float(r.recommended_weight) > 0
        }

        # Transaction cost on turnover (buy fee vs sell fee + 0.3% securities tax)
        all_t = set(prev_weights) | set(new_weights)
        buy_turnover = sum(max(0.0, new_weights.get(t, 0.0) - prev_weights.get(t, 0.0)) for t in all_t)
        sell_turnover = sum(max(0.0, prev_weights.get(t, 0.0) - new_weights.get(t, 0.0)) for t in all_t)
        tx_cost = buy_turnover * cfg.costs.buy_cost + sell_turnover * cfg.costs.sell_cost

        # Forward returns from t0 to t1
        p0 = p_pivot.loc[t0]
        p1 = p_pivot.loc[t1]
        fwd_rets = (p1 / p0 - 1.0).replace([np.inf, -np.inf], np.nan)

        port_gross_ret = sum(w * float(fwd_rets.get(t, 0.0) if pd.notna(fwd_rets.get(t, np.nan)) else 0.0) for t, w in new_weights.items())
        port_net_ret = port_gross_ret - tx_cost

        b_ret = float(bench_s.loc[t1] / bench_s.loc[t0] - 1.0) if (t0 in bench_s.index and t1 in bench_s.index and bench_s.loc[t0] > 0) else float(fwd_rets.mean() or 0.0)

        # Rank IC across all scored stocks
        ic_df = out.rankings[["ticker", "composite_score"]].copy()
        ic_df["fwd_ret"] = ic_df["ticker"].map(fwd_rets.to_dict())
        ic_df = ic_df.dropna()
        rank_ic = 0.0
        if len(ic_df) >= 5 and ic_df["composite_score"].std() > 0 and ic_df["fwd_ret"].std() > 0:
            corr, _ = spearmanr(ic_df["composite_score"], ic_df["fwd_ret"])
            rank_ic = 0.0 if np.isnan(corr) else float(corr)

        nav *= (1.0 + port_net_ret)
        bench_nav *= (1.0 + b_ret)
        prev_weights = new_weights

        period_rows.append(
            {
                "rebal_date": t0,
                "next_date": t1,
                "regime": out.regime.dominant_regime,
                "regime_label": out.regime.dominant_label,
                "cash_pct": out.regime.recommended_cash_pct,
                "port_gross_ret": port_gross_ret,
                "tx_cost": tx_cost,
                "port_net_ret": port_net_ret,
                "bench_ret": b_ret,
                "excess_ret": port_net_ret - b_ret,
                "rank_ic": rank_ic,
                "turnover": 0.5 * (buy_turnover + sell_turnover),
                "nav": nav,
                "bench_nav": bench_nav,
            }
        )

    rec_df = pd.DataFrame(period_rows)
    if rec_df.empty:
        return BacktestResult(pd.DataFrame(), pd.DataFrame(), {}, pd.DataFrame())

    equity_df = rec_df[["next_date", "nav", "bench_nav", "regime_label"]].rename(columns={"next_date": "trade_date"})
    summary = _summarize_performance(rec_df, rebalance_days=rebalance_days)
    regime_brk = rec_df.groupby("regime_label", as_index=False).agg(
        periods=("port_net_ret", "count"),
        avg_net_ret_pct=("port_net_ret", lambda s: float(s.mean() * 100.0)),
        avg_excess_pct=("excess_ret", lambda s: float(s.mean() * 100.0)),
        mean_rank_ic=("rank_ic", "mean"),
        win_rate_pct=("excess_ret", lambda s: float((s > 0).mean() * 100.0)),
    )
    return BacktestResult(equity_df, rec_df, summary, regime_brk)


def _get_benchmark_series(macro_df: pd.DataFrame, p_pivot: pd.DataFrame) -> pd.Series:
    if not macro_df.empty:
        for sym in ["^TWII", "0050.TW"]:
            sub = macro_df[macro_df["series_id"] == sym].sort_values("trade_date")
            if len(sub) > 30:
                s = sub.set_index("trade_date")["value"].reindex(p_pivot.index).ffill()
                if s.dropna().shape[0] > 30:
                    return s
    # Fallback: equal-weighted index of core pool
    eq_ret = p_pivot.pct_change(fill_method=None).mean(axis=1).fillna(0.0)
    return (1.0 + eq_ret).cumprod()


def _summarize_performance(rec_df: pd.DataFrame, rebalance_days: int) -> Dict[str, float]:
    n = len(rec_df)
    periods_per_year = 252.0 / max(rebalance_days, 1)
    total_ret = float(rec_df["nav"].iloc[-1] - 1.0)
    bench_total = float(rec_df["bench_nav"].iloc[-1] - 1.0)
    ann_ret = float((rec_df["nav"].iloc[-1]) ** (periods_per_year / max(n, 1)) - 1.0)

    r = rec_df["port_net_ret"]
    std = float(r.std(ddof=0))
    sharpe = float((r.mean() / std) * np.sqrt(periods_per_year)) if std > 1e-9 else 0.0

    nav_s = rec_df["nav"]
    mdd = float(((nav_s / nav_s.cummax()) - 1.0).min())

    ic_mean = float(rec_df["rank_ic"].mean())
    ic_std = float(rec_df["rank_ic"].std(ddof=0))
    icir = float(ic_mean / ic_std) if ic_std > 1e-9 else 0.0

    return {
        "periods": float(n),
        "total_return_pct": total_ret * 100.0,
        "benchmark_return_pct": bench_total * 100.0,
        "excess_return_pct": (total_ret - bench_total) * 100.0,
        "annualized_return_pct": ann_ret * 100.0,
        "sharpe_ratio": sharpe,
        "max_drawdown_pct": mdd * 100.0,
        "mean_rank_ic": ic_mean,
        "icir": icir,
        "excess_win_rate_pct": float((rec_df["excess_ret"] > 0).mean() * 100.0),
        "avg_turnover_pct": float(rec_df["turnover"].mean() * 100.0),
    }
