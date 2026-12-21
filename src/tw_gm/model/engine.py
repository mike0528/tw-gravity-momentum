"""Unified Dual-Layer Coupling Engine with Interactive Scenario Sliders & Risk-Parity Allocation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict

import numpy as np
import pandas as pd

from tw_gm.backtest.pit_aligner import subtract_days
from tw_gm.config import AppConfig
from tw_gm.model.fundamental import MacroBaseline, compute_fundamental_gravity, compute_macro_baseline
from tw_gm.model.momentum_field import SectorFieldSnapshot, compute_momentum_transfer_field
from tw_gm.model.regime import RegimeState, detect_market_regime
from tw_gm.model.utils import rolling_ols_beta


@dataclass
class ScenarioOverrides:
    """User-adjustable external policy, geopolitical, and shock sliders."""
    us_tech_shock: float = 0.0          # [-1.0, +1.0] e.g. -0.5 simulates SOX selloff
    geopolitical_tariff_risk: float = 0.0  # [0.0, 1.0] penalizes high policy-sensitivity exporters
    electricity_policy_boost: float = 0.0  # [-1.0, +1.0] boosts heavy_electric_green / penalizes power-heavy
    force_state_guard: bool = False        # Manual override for National Stabilization Fund activation
    fundamental_tilt: float = 0.0          # [-0.25, +0.25] shift weight toward fundamental vs momentum


@dataclass
class EngineOutput:
    as_of_date: str
    regime: RegimeState
    macro: MacroBaseline
    sector_snapshot: SectorFieldSnapshot
    rankings: pd.DataFrame
    scenario: ScenarioOverrides = field(default_factory=ScenarioOverrides)
    us_as_of_date: str | None = None
    tw_data_cutoff: str | None = None
    us_data_cutoff: str | None = None
    macro_data_cutoff: str | None = None
    missing_flags: list[str] = field(default_factory=list)


class GravityMomentumEngine:
    """Couples Layer 1 (Economic Gravity), Layer 2 (Momentum Transfer), and Layer 3 (Regime)."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg

    def run_snapshot(
        self,
        universe_df: pd.DataFrame,
        prices_df: pd.DataFrame,
        chips_df: pd.DataFrame,
        revenues_df: pd.DataFrame,
        financials_df: pd.DataFrame,
        macro_df: pd.DataFrame,
        as_of_date: str,
        scenario: ScenarioOverrides | None = None,
        us_as_of_date: str | None = None,
    ) -> EngineOutput:
        scen = scenario or ScenarioOverrides()
        eff_us_cutoff = us_as_of_date or as_of_date

        # Estimate market betas vs ^TWII for cost-of-equity r_e
        betas = self._compute_twii_betas(prices_df, macro_df, as_of_date)

        # Layer 1: Fundamental Gravity Baseline
        fund_df = compute_fundamental_gravity(
            universe_df=universe_df,
            prices_df=prices_df,
            revenues_df=revenues_df,
            financials_df=financials_df,
            macro_df=macro_df,
            as_of_date=as_of_date,
            cfg=self.cfg,
            betas=betas,
        )

        # Macro baseline summary (exclude stale/delisted quotes older than 10 days)
        min_active_date = subtract_days(as_of_date, 10)
        p_elig = prices_df[
            (prices_df["trade_date"] <= as_of_date) & (prices_df["trade_date"] >= min_active_date)
        ].sort_values(["ticker", "trade_date"])
        p_latest = p_elig.groupby("ticker", as_index=False).tail(1)
        macro_base = compute_macro_baseline(p_latest, macro_df, as_of_date, self.cfg)

        # Layer 2: Shallow-Dish Momentum-Transfer Field
        mom_df, sec_snap = compute_momentum_transfer_field(
            universe_df=universe_df,
            prices_df=prices_df,
            chips_df=chips_df,
            macro_df=macro_df,
            fundamental_df=fund_df,
            as_of_date=as_of_date,
            cfg=self.cfg,
            us_as_of_date=eff_us_cutoff,
        )

        # Layer 3: Regime Detection & Dynamic Coupling
        regime = detect_market_regime(
            macro_df=macro_df,
            macro_base=macro_base,
            market_guard_intensity=sec_snap.market_guard_intensity,
            as_of_date=as_of_date,
            cfg=self.cfg,
            force_guard_flag=scen.force_state_guard,
            us_as_of_date=eff_us_cutoff,
        )

        # Compute exact data cutoffs & missing-data flags for auditability
        from tw_gm.model.momentum_field import US_SYMBOLS, align_macro_for_taiwan_close

        tw_cutoff = str(p_latest["trade_date"].max()) if not p_latest.empty else None
        m_aligned_obs = align_macro_for_taiwan_close(macro_df, as_of_date, us_as_of_date=eff_us_cutoff)
        us_obs = m_aligned_obs[m_aligned_obs["series_id"].isin(US_SYMBOLS)] if not m_aligned_obs.empty else pd.DataFrame()
        us_cutoff_actual = str(us_obs["trade_date"].max()) if not us_obs.empty else None
        tw_macro_ids = {"TW_NDC_SCORE", "TW_M1B_YOY", "TW_M2_YOY", "TW_POLICY_RATE"}
        tw_m_obs = m_aligned_obs[m_aligned_obs["series_id"].isin(tw_macro_ids)] if not m_aligned_obs.empty else pd.DataFrame()
        macro_cutoff_actual = str(tw_m_obs["trade_date"].max()) if not tw_m_obs.empty else None

        missing_flags: list[str] = []
        if chips_df.empty or chips_df[chips_df["trade_date"] <= as_of_date]["day_trade_ratio"].notna().sum() == 0:
            missing_flags.append("day_trade_ratio_missing")
        if chips_df.empty or (chips_df[chips_df["trade_date"] <= as_of_date]["gov_bank_est_net"].fillna(0.0) != 0).sum() == 0:
            missing_flags.append("gov_bank_net_missing")
        if tw_m_obs.empty:
            missing_flags.append("tw_macro_fallback_used")
        if not us_obs.empty:
            mu_cnt = int((us_obs["series_id"] == "MU").sum())
            if mu_cnt < 60:
                missing_flags.append("mu_history_short")
        else:
            missing_flags.append("us_macro_missing")

        if fund_df.empty or mom_df.empty:
            return EngineOutput(
                as_of_date=as_of_date,
                regime=regime,
                macro=macro_base,
                sector_snapshot=sec_snap,
                rankings=pd.DataFrame(),
                scenario=scen,
                us_as_of_date=eff_us_cutoff,
                tw_data_cutoff=tw_cutoff,
                us_data_cutoff=us_cutoff_actual,
                macro_data_cutoff=macro_cutoff_actual,
                missing_flags=missing_flags,
            )

        # Merge Layer 1 & Layer 2
        merged = fund_df.merge(
            mom_df.drop(columns=["sector_key", "close", "gravity_gap_raw"]),
            on="ticker",
            how="inner",
        )
        if not universe_df.empty:
            u_cols = universe_df[["ticker", "name", "market", "is_watchlist", "is_attention"]].drop_duplicates("ticker")
            merged = merged.merge(u_cols, on="ticker", how="left")
            merged["name"] = merged["name"].fillna("").astype(str).str.strip()
            merged["name"] = np.where(merged["name"] == "", merged["ticker"], merged["name"])
            merged["market"] = merged["market"].fillna("TWSE")
            merged["is_watchlist"] = merged["is_watchlist"].fillna(0).astype(int)
            merged["is_attention"] = merged["is_attention"].fillna(0).astype(int)
        else:
            merged["name"] = merged["ticker"]
            merged["market"] = "TWSE"
            merged["is_watchlist"] = 0
            merged["is_attention"] = 0

        # Apply scenario/policy sliders transparently
        scenario_adj = self._compute_scenario_adjustment(merged, scen)
        merged["scenario_adj"] = scenario_adj

        w_f = float(np.clip(regime.blended_weights["fundamental"] + scen.fundamental_tilt, 0.10, 0.85))
        w_m = float(np.clip(regime.blended_weights["momentum"] - scen.fundamental_tilt, 0.10, 0.85))
        w_g = float(regime.blended_weights["policy_guard"])
        w_sum = w_f + w_m + w_g
        w_f, w_m, w_g = w_f / w_sum, w_m / w_sum, w_g / w_sum

        # Store effective normalized weights and exact factor contributions for waterfall parity
        merged["eff_w_fundamental"] = w_f
        merged["eff_w_momentum"] = w_m
        merged["eff_w_guard"] = w_g

        merged["contrib_fundamental"] = w_f * merged["fundamental_score"]
        merged["contrib_us_fx"] = w_m * 0.30 * merged["us_fx_score"]
        merged["contrib_chip"] = w_m * 0.30 * merged["chip_flow_score"]
        merged["contrib_flux"] = w_m * 0.25 * merged["sector_flux_score"]
        merged["contrib_trend"] = w_m * 0.15 * merged["trend_score"]
        merged["contrib_retail"] = w_m * merged["retail_penalty"]
        merged["contrib_guard"] = w_g * merged["policy_guard_score"]

        # Note: force_state_guard already shifts regime weights toward panic_guard in Layer 3;
        # do NOT triple-count guard_boost and scenario_adj.
        raw_mom_sum = (
            0.30 * merged["us_fx_score"]
            + 0.30 * merged["chip_flow_score"]
            + 0.25 * merged["sector_flux_score"]
            + 0.15 * merged["trend_score"]
            + merged["retail_penalty"]
        )
        merged["contrib_mom_clip"] = w_m * (merged["momentum_score"] - raw_mom_sum)
        merged["composite_score"] = (
            w_f * merged["fundamental_score"]
            + w_m * merged["momentum_score"]
            + w_g * merged["policy_guard_score"]
            + scenario_adj
        )

        # Sort and assign Dual-Horizon Labels + Volatility-Adjusted Weights
        merged = merged.sort_values("composite_score", ascending=False).reset_index(drop=True)
        merged["action_signal"] = merged.apply(_classify_signal, axis=1)
        merged["recommended_weight"] = self._allocate_weights(
            merged,
            regime.recommended_cash_pct,
            dominant_regime=regime.dominant_regime,
            portfolio_mode=self.cfg.portfolio.mode,
        )
        merged["expected_direction"] = np.where(merged["composite_score"] >= 0.2, 1, np.where(merged["composite_score"] <= -0.2, -1, 0))

        return EngineOutput(
            as_of_date=as_of_date,
            regime=regime,
            macro=macro_base,
            sector_snapshot=sec_snap,
            rankings=merged,
            scenario=scen,
            us_as_of_date=eff_us_cutoff,
            tw_data_cutoff=tw_cutoff,
            us_data_cutoff=us_cutoff_actual,
            macro_data_cutoff=macro_cutoff_actual,
            missing_flags=missing_flags,
        )

    def _compute_twii_betas(self, prices_df: pd.DataFrame, macro_df: pd.DataFrame, as_of_date: str) -> Dict[str, float]:
        if prices_df.empty or macro_df.empty:
            return {}
        twii = macro_df[(macro_df["series_id"] == "^TWII") & (macro_df["trade_date"] <= as_of_date)].sort_values("trade_date")
        if len(twii) < 25:
            return {}
        tw_ret = twii.set_index("trade_date")["value"].pct_change().tail(120)
        p_sub = prices_df[prices_df["trade_date"] <= as_of_date].pivot_table(
            index="trade_date", columns="ticker", values="close"
        ).sort_index()
        s_rets = p_sub.pct_change(fill_method=None).tail(120)
        return {str(t): rolling_ols_beta(s_rets[t], tw_ret, min_obs=20) for t in s_rets.columns}

    @staticmethod
    def _compute_scenario_adjustment(df: pd.DataFrame, scen: ScenarioOverrides) -> pd.Series:
        adj = np.zeros(len(df), dtype=float)
        if abs(scen.us_tech_shock) > 1e-6:
            # Preserve beta sign so negatively correlated hedges aren't penalized in a tech selloff
            tech_sens = df["beta_sox"].clip(lower=-1.0, upper=2.5) * 0.6 + df["beta_nvda"].clip(lower=-1.0, upper=2.5) * 0.4
            adj += scen.us_tech_shock * tech_sens.to_numpy() * 0.6
        if scen.geopolitical_tariff_risk > 1e-6:
            adj -= scen.geopolitical_tariff_risk * df["policy_sensitivity"].to_numpy() * 0.7
        if abs(scen.electricity_policy_boost) > 1e-6:
            is_grid = (df["sector_key"] == "heavy_electric_green").astype(float).to_numpy()
            adj += scen.electricity_policy_boost * (is_grid * 0.8 - (1.0 - is_grid) * 0.1)
        return pd.Series(adj, index=df.index)

    def _allocate_weights(
        self,
        ranked_df: pd.DataFrame,
        cash_pct: float,
        dominant_regime: str = "sector_rotation",
        portfolio_mode: str = "core_satellite",
    ) -> pd.Series:
        """Inverse-volatility risk-parity weighting with optional Core-Satellite benchmark anchor."""
        weights = pd.Series(0.0, index=ranked_df.index)
        equity_budget = max(0.0, 1.0 - cash_pct)
        if ranked_df.empty or equity_budget <= 0:
            return weights

        core_set = set(self.cfg.portfolio.core_tickers)
        max_single = self.cfg.portfolio.max_single_weight
        max_leader = self.cfg.portfolio.max_single_weight_leader
        max_sector = self.cfg.portfolio.max_sector_weight

        core_budget = 0.0
        if portfolio_mode == "core_satellite" and core_set:
            core_share = (
                self.cfg.portfolio.core_weight_hot_money
                if dominant_regime == "hot_money"
                else self.cfg.portfolio.core_weight_default
            )
            # Exclude tickers with strong sell/hedge signal ("過熱減碼/避險", composite_score <= -0.45)
            core_rows = ranked_df[
                ranked_df["ticker"].isin(core_set)
                & (ranked_df["is_attention"] == 0)
                & (ranked_df["composite_score"] > -0.45)
            ]
            if not core_rows.empty:
                target_core_budget = equity_budget * float(np.clip(core_share, 0.0, 0.75))
                # Tilt core weights modestly toward composite score while keeping leader anchor
                core_raw = (1.0 + 0.35 * core_rows["composite_score"].clip(-1.0, 2.0)).clip(lower=0.25)
                # Give 2330 anchor weight boost inside core if present
                is_2330 = (core_rows["ticker"] == "2330").astype(float)
                core_raw = core_raw * (1.0 + 1.2 * is_2330)
                core_prop = core_raw / core_raw.sum()
                core_sec_map = core_rows["sector_key"]

                # Apply max_single_weight_leader and max_sector_weight caps with water-filling
                cw = pd.Series(0.0, index=core_rows.index)
                c_locked = pd.Series(False, index=core_rows.index)
                c_rem = target_core_budget
                for _ in range(15):
                    c_free = cw.index[~c_locked]
                    if c_free.empty or c_rem <= 1e-6:
                        break
                    cp = core_prop.loc[c_free]
                    if cp.sum() <= 1e-12:
                        break
                    cp = cp / cp.sum()
                    c_cand = cw.copy()
                    c_cand.loc[c_free] = cw.loc[c_free] + c_rem * cp

                    c_newly_locked = False
                    over_leader = c_free[c_cand.loc[c_free] > max_leader + 1e-9]
                    if len(over_leader) > 0:
                        cw.loc[over_leader] = max_leader
                        c_locked.loc[over_leader] = True
                        c_newly_locked = True
                    else:
                        for sec, _ in core_sec_map.loc[c_free].groupby(core_sec_map.loc[c_free]).groups.items():
                            sec_all = core_rows.index[core_sec_map == sec]
                            sec_locked_sum = float(cw.loc[sec_all[c_locked.loc[sec_all]]].sum())
                            sec_cand_sum = float(c_cand.loc[sec_all].sum())
                            if sec_cand_sum > max_sector + 1e-9:
                                room = max(0.0, max_sector - sec_locked_sum)
                                sec_free = sec_all[~c_locked.loc[sec_all]]
                                sp = core_prop.loc[sec_free]
                                if sp.sum() > 0:
                                    cw.loc[sec_free] = np.minimum(max_leader, room * (sp / sp.sum()))
                                c_locked.loc[sec_free] = True
                                c_newly_locked = True

                    if not c_newly_locked:
                        cw = c_cand
                        break
                    c_rem = max(0.0, target_core_budget - float(cw.loc[c_locked].sum()))

                weights.loc[cw.index] = cw
                core_budget = float(weights.sum())

        sat_budget = max(0.0, equity_budget - core_budget)
        eligible = ranked_df[(ranked_df["composite_score"] > 0.0) & (ranked_df["is_attention"] == 0)].head(
            self.cfg.portfolio.top_n
        )
        if eligible.empty or sat_budget <= 0:
            return weights.round(4)

        raw = eligible["composite_score"].clip(lower=0.05) / eligible["vol_20d"].clip(lower=0.10)
        base_prop = raw / raw.sum()
        sec_map = eligible["sector_key"]

        # Per-ticker cap: core leaders can hold up to max_leader
        per_cap = eligible["ticker"].map(
            lambda t: max_leader if (portfolio_mode == "core_satellite" and t in core_set) else max_single
        )

        # Iterative water-filling redistribution for Satellite sleeve
        w = pd.Series(0.0, index=eligible.index)
        locked = pd.Series(False, index=eligible.index)
        remaining = sat_budget

        for _ in range(15):
            free_idx = w.index[~locked]
            if free_idx.empty or remaining <= 1e-6:
                break
            prop = base_prop.loc[free_idx]
            if prop.sum() <= 1e-12:
                break
            prop = prop / prop.sum()
            cand = w.copy()
            cand.loc[free_idx] = w.loc[free_idx] + remaining * prop

            newly_locked = False
            # Total weight cap = existing core + satellite candidate
            tot_cand = weights.loc[free_idx] + cand.loc[free_idx]
            over_single = free_idx[tot_cand > per_cap.loc[free_idx] + 1e-9]
            if len(over_single) > 0:
                allowed_sat = (per_cap.loc[over_single] - weights.loc[over_single]).clip(lower=0.0)
                w.loc[over_single] = allowed_sat
                locked.loc[over_single] = True
                newly_locked = True
            else:
                # Total sector cap includes Core weights across ALL ranked_df tickers in that sector
                for sec, _ in sec_map.loc[free_idx].groupby(sec_map.loc[free_idx]).groups.items():
                    all_sec_idx = ranked_df.index[ranked_df["sector_key"] == sec]
                    core_sec_sum = float(weights.loc[all_sec_idx].sum())
                    sec_all = eligible.index[sec_map == sec]
                    sec_locked_sat = float(w.loc[sec_all[locked.loc[sec_all]]].sum())
                    sec_cand_total = core_sec_sum + float(cand.loc[sec_all].sum())
                    if sec_cand_total > max_sector + 1e-9:
                        room = max(0.0, max_sector - core_sec_sum - sec_locked_sat)
                        sec_free = sec_all[~locked.loc[sec_all]]
                        sp = base_prop.loc[sec_free]
                        if sp.sum() > 0:
                            cap_sat = (per_cap.loc[sec_free] - weights.loc[sec_free]).clip(lower=0.0)
                            w.loc[sec_free] = np.minimum(cap_sat, room * (sp / sp.sum()))
                        locked.loc[sec_free] = True
                        newly_locked = True

            if not newly_locked:
                w = cand
                break
            remaining = max(0.0, sat_budget - float(w.loc[locked].sum()))

        weights.loc[w.index] = weights.loc[w.index] + w
        return weights.round(4)


def _classify_signal(row: pd.Series) -> str:
    comp = float(row["composite_score"])
    f = float(row["fundamental_score"])
    m = float(row["momentum_score"])
    if comp >= 0.75 and f > 0.0 and m > 0.0:
        return "雙層共振買進"
    if comp >= 0.35 and f > 0.4 and m <= 0.0:
        return "價值低估潛伏"
    if comp >= 0.35 and m > 0.4 and f <= 0.0:
        return "動能移轉順勢"
    if comp <= -0.45:
        return "過熱減碼/避險"
    return "中性觀察輪動"
