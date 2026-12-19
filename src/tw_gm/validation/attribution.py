"""Live Factor Attribution & Calibration Insights for Prediction Ledger."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Dict, List

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from tw_gm.db.repository import MarketRepository

FACTOR_LABELS = {
    "fundamental_score": "經濟與基本面引力",
    "us_fx_score": "美股與匯率傳導",
    "chip_flow_score": "三大法人籌碼動能",
    "sector_flux_score": "產業動能移轉通量",
    "retail_penalty": "散戶過熱阻尼",
    "policy_guard_score": "國家隊護盤位能",
}


@dataclass
class AttributionReport:
    joined_df: pd.DataFrame
    horizon_summary: pd.DataFrame
    factor_ic: pd.DataFrame
    insights: List[str]


def analyze_live_attribution(repo: MarketRepository) -> AttributionReport:
    """Join prediction_ledger with prediction_outcomes and compute factor-level IC & insights."""
    ledger = repo.load_ledger()
    outcomes = repo.load_outcomes()
    if ledger.empty or outcomes.empty:
        return AttributionReport(pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), ["尚無已結算的即時推演紀錄，請先執行推演並待 5/20/60 個交易日後自動印證。"])

    joined = outcomes.merge(
        ledger,
        on=["run_id", "ticker"],
        how="inner",
        suffixes=("_out", ""),
    )
    if joined.empty:
        return AttributionReport(pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), ["尚無可配對的印證資料。"])

    # Unpack JSON factor breakdowns
    parsed = joined["factor_breakdown_json"].apply(lambda s: json.loads(s) if isinstance(s, str) and s else {})
    for fk in FACTOR_LABELS:
        joined[fk] = parsed.apply(lambda d: float(d.get(fk, 0.0)))

    horizon_summary = joined.groupby("horizon_days", as_index=False).agg(
        count=("ticker", "count"),
        hit_rate_pct=("direction_hit", lambda s: float(s.mean() * 100.0)),
        avg_actual_ret_pct=("actual_return", lambda s: float(s.mean() * 100.0)),
        avg_excess_ret_pct=("excess_return", lambda s: float(s.mean() * 100.0)),
    )

    factor_rows: List[Dict[str, object]] = []
    # Compute cross-sectional mean Rank IC per (horizon_days, run_id) — never pool across horizons
    for h, h_df in joined.groupby("horizon_days"):
        for fk, label in FACTOR_LABELS.items():
            run_ics: List[float] = []
            for _, r_df in h_df.groupby("run_id"):
                valid = r_df[[fk, "excess_return"]].dropna()
                if len(valid) >= 5 and valid[fk].std() > 1e-6 and valid["excess_return"].std() > 1e-6:
                    ic, _ = spearmanr(valid[fk], valid["excess_return"])
                    if not np.isnan(ic):
                        run_ics.append(float(ic))
            ic_val = float(np.mean(run_ics)) if run_ics else 0.0
            factor_rows.append(
                {
                    "horizon_days": int(h),
                    "factor": fk,
                    "label": label,
                    "live_rank_ic": ic_val,
                    "ic_runs": len(run_ics),
                    "samples": int(len(h_df)),
                }
            )

    factor_ic = pd.DataFrame(factor_rows).sort_values(["horizon_days", "live_rank_ic"], ascending=[True, False])
    insights = _build_insights(horizon_summary, factor_ic)
    return AttributionReport(joined, horizon_summary, factor_ic, insights)


def _build_insights(horizon_summary: pd.DataFrame, factor_ic: pd.DataFrame) -> List[str]:
    notes: List[str] = []
    if not horizon_summary.empty:
        for r in horizon_summary.itertuples(index=False):
            notes.append(
                f"{int(r.horizon_days)} 日實盤印證（樣本數 {int(r.count)}）：方向勝率 {r.hit_rate_pct:.1f}%，平均超額報酬 {r.avg_excess_ret_pct:+.2f}%。"
            )
    if not factor_ic.empty:
        best = factor_ic.iloc[0]
        worst = factor_ic.iloc[-1]
        notes.append(f"目前實盤解釋力最強因子為「{best['label']}」（Rank IC = {best['live_rank_ic']:+.3f}）。")
        if worst["live_rank_ic"] < -0.05:
            notes.append(
                f"「{worst['label']}」近期實盤呈現負相關（IC = {worst['live_rank_ic']:+.3f}），建議於儀表板微調權重或檢視體制切換是否滯後。"
            )
    return notes
