"""Streamlit Interactive Dashboard for TW-Gravity-Momentum."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from tw_gm.backtest.walk_forward import run_walk_forward_backtest
from tw_gm.config import load_config
from tw_gm.data.pipeline import DataPipeline
from tw_gm.db.repository import MarketRepository
from tw_gm.model.engine import GravityMomentumEngine, ScenarioOverrides
from tw_gm.model.regime import REGIME_LABELS
from tw_gm.validation.attribution import analyze_live_attribution
from tw_gm.validation.ledger import evaluate_pending_predictions, record_live_prediction

st.set_page_config(
    page_title="台股引力與動能移轉預判系統",
    page_icon="📈",
    layout="wide",
)


@st.cache_resource
def get_cfg_and_repo():
    cfg = load_config()
    repo = MarketRepository(cfg.database.resolve_path())
    return cfg, repo


@st.cache_data(ttl=300)
def load_market_frames(_repo: MarketRepository):
    univ = _repo.load_universe(core_only=True)
    prices = _repo.load_prices()
    chips = _repo.load_chips()
    revs = _repo.load_revenues()
    fins = _repo.load_financials()
    macro = _repo.load_macro()
    return univ, prices, chips, revs, fins, macro


def main() -> None:
    cfg, repo = get_cfg_and_repo()

    st.title("📈 台股趨勢預判與選股建議系統 (Gravity + Momentum Transfer)")
    st.caption("雙層白箱耦合架構：經濟與公司經營引力基準 × 台灣淺碟動能移轉場 × 四象限體制動態調權")

    # Sidebar: Sync, Scenario Sliders, Ledger Actions
    with st.sidebar:
        st.header("⚙️ 控制中心與情境模擬")
        if st.button("🔄 同步最新台股與美股總經資料", width="stretch"):
            with st.spinner("正在同步 TWSE/TPEx、美股指標與 FinMind..."):
                pipe = DataPipeline(cfg, repo)
                stats = pipe.sync_all(backfill_finmind=True, max_finmind_tickers=40)
                eval_cnt = evaluate_pending_predictions(repo)
                st.cache_data.clear()
            st.success(f"同步完成！核心池 {stats.get('core_pool_size', 0)} 檔，結算帳本 {eval_cnt} 筆。")

        st.subheader("🌐 外部因素 / 法規事件情境模擬")
        us_shock = st.slider("美股科技股衝擊 (SOX/NVDA)", -1.0, 1.0, 0.0, 0.1)
        tariff_risk = st.slider("地緣政治 / 關稅法規風險", 0.0, 1.0, 0.0, 0.1)
        elec_boost = st.slider("電價 / 綠能電網政策偏向", -1.0, 1.0, 0.0, 0.1)
        force_guard = st.checkbox("🛡️ 模擬啟動國安基金 / 官股強力護盤", value=False)
        fund_tilt = st.slider("基本面 vs 動能移轉權重微調", -0.25, 0.25, 0.0, 0.05)

        scenario = ScenarioOverrides(
            us_tech_shock=us_shock,
            geopolitical_tariff_risk=tariff_risk,
            electricity_policy_boost=elec_boost,
            force_state_guard=force_guard,
            fundamental_tilt=fund_tilt,
        )

    univ, prices, chips, revs, fins, macro = load_market_frames(repo)

    if prices.empty:
        st.warning("目前資料庫尚無行情資料，請點擊左側「🔄 同步最新台股與美股總經資料」或於終端機執行 `uv run twgm-sync`。")
        return

    all_dates = sorted(prices["trade_date"].unique())
    default_date = all_dates[-1]
    with st.sidebar:
        as_of_date = st.selectbox("推演基準日 (Point-in-Time)", options=list(reversed(all_dates[-60:])), index=0)

    engine = GravityMomentumEngine(cfg)
    out = engine.run_snapshot(
        universe_df=univ,
        prices_df=prices,
        chips_df=chips,
        revenues_df=revs,
        financials_df=fins,
        macro_df=macro,
        as_of_date=as_of_date,
        scenario=scenario,
    )

    with st.sidebar:
        st.divider()
        if st.button("📝 將本次推演寫入即時印證帳本", width="stretch"):
            run_id, logged = record_live_prediction(repo, out)
            eval_cnt = evaluate_pending_predictions(repo)
            st.success(f"已記錄 {logged} 檔至帳本 ({run_id})，並新結算 {eval_cnt} 筆到期預測。")

    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        [
            "🧭 市場體制與總經脈動",
            "🌊 產業動能移轉場",
            "🏆 雙層選股與建議配置",
            "🔬 個股深度透視 (X-Ray)",
            "📊 歷史推估與即時印證中心",
        ]
    )

    # ---------------- Tab 1: Market Regime & Macro ----------------
    with tab1:
        diag = out.regime.diagnostics
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("主導市場體制", out.regime.dominant_label)
        c2.metric("建議現金防禦水位", f"{out.regime.recommended_cash_pct:.0%}")
        c3.metric("台股隱含風險溢酬 (ERP)", f"{out.macro.tw_erp:.2%}")
        c4.metric("台積電 ADR 溢價率", f"{out.sector_snapshot.tsm_adr_premium_pct:+.2f}%")
        c5.metric("國家隊護盤強度", f"{diag['guard_intensity']:.0%}")

        col_l, col_r = st.columns([1, 1])
        with col_l:
            prob_df = pd.DataFrame(
                [
                    {"體制": REGIME_LABELS[k], "機率 (%)": v * 100.0}
                    for k, v in out.regime.probabilities.items()
                ]
            )
            fig_prob = px.bar(
                prob_df,
                x="體制",
                y="機率 (%)",
                color="體制",
                title="台股四象限體制軟機率分佈",
                text_auto=".1f",
            )
            fig_prob.update_layout(showlegend=False, height=340)
            st.plotly_chart(fig_prob, use_container_width=True)

        with col_r:
            w_df = pd.DataFrame(
                [
                    {"維度": "經濟與公司基本面引力", "動態權重 (%)": out.regime.blended_weights["fundamental"] * 100},
                    {"維度": "淺碟動能移轉場", "動態權重 (%)": out.regime.blended_weights["momentum"] * 100},
                    {"維度": "國家隊護盤與政策防禦", "動態權重 (%)": out.regime.blended_weights["policy_guard"] * 100},
                ]
            )
            fig_w = px.pie(w_df, names="維度", values="動態權重 (%)", title="當前體制動態耦合權重", hole=0.45)
            fig_w.update_layout(height=340)
            st.plotly_chart(fig_w, use_container_width=True)

        st.subheader("美股連動與台灣總經關鍵指標")
        m_cols = st.columns(6)
        m_cols[0].metric("費半 SOX 20D", f"{diag['sox_20d_pct']:+.2f}%")
        m_cols[1].metric("加權 ^TWII 20D", f"{diag['twii_20d_pct']:+.2f}%")
        m_cols[2].metric("USD/TWD 20D", f"{diag['usdtwd_20d_pct']:+.2f}%", help="負值代表台幣升值(熱錢流入)")
        m_cols[3].metric("US 10Y 殖利率", f"{diag['us10y_pct']:.2f}%")
        m_cols[4].metric("景氣對策信號", f"{diag['ndc_score']:.0f} 分")
        m_cols[5].metric("M1B - M2 剪刀差", f"{diag['m1b_m2_spread']:+.2f}%")

    # ---------------- Tab 2: Sector Momentum-Transfer Field ----------------
    with tab2:
        sec_df = out.sector_snapshot.sector_summary
        flux_mat = out.sector_snapshot.transfer_matrix
        if sec_df.empty:
            st.info("產業資料不足，無法計算動能移轉場。")
        else:
            col_a, col_b = st.columns([1.1, 1.0])
            with col_a:
                fig_sec = px.scatter(
                    sec_df,
                    x="valuation_stretch",
                    y="capital_potential",
                    size=sec_df["stock_count"].clip(lower=1),
                    color="net_transfer_flux",
                    color_continuous_scale="RdYlGn",
                    text="label",
                    title="產業動能移轉四象限（左上：低估吸納 / 右下：過熱撤出）",
                    labels={
                        "valuation_stretch": "估值與漲幅過熱度 (Stretch)",
                        "capital_potential": "法人與量能資金位能 (Capital Potential)",
                        "net_transfer_flux": "淨移轉通量",
                    },
                )
                fig_sec.add_hline(y=0, line_dash="dash", line_color="gray")
                fig_sec.add_vline(x=0, line_dash="dash", line_color="gray")
                fig_sec.update_traces(textposition="top center")
                fig_sec.update_layout(height=440)
                st.plotly_chart(fig_sec, use_container_width=True)

            with col_b:
                if not flux_mat.empty:
                    lbl_map = {k: (cfg.sectors[k].label if k in cfg.sectors else k) for k in flux_mat.index}
                    mat_disp = flux_mat.rename(index=lbl_map, columns=lbl_map)
                    fig_hm = px.imshow(
                        mat_disp,
                        text_auto=".2f",
                        color_continuous_scale="Blues",
                        title="跨產業資金動能移轉通量矩陣 (列：流出源 → 欄：流入接收)",
                    )
                    fig_hm.update_layout(height=440)
                    st.plotly_chart(fig_hm, use_container_width=True)

            st.dataframe(
                sec_df[["label", "stock_count", "net_transfer_flux", "capital_potential", "valuation_stretch", "ret_20d_avg_pct"]].round(3),
                width="stretch",
                hide_index=True,
            )

    # ---------------- Tab 3: Stock Screener & Portfolio ----------------
    with tab3:
        rk = out.rankings.copy()
        if rk.empty:
            st.info("無符合條件之股票評分資料。")
        else:
            f1, f2, f3 = st.columns([1, 1, 1])
            only_watch = f1.checkbox("僅顯示自選股", value=False)
            sec_opts = ["全部"] + sorted(rk["sector_key"].unique().tolist())
            sel_sec = f2.selectbox("篩選產業群組", options=sec_opts)
            sig_opts = ["全部"] + sorted(rk["action_signal"].unique().tolist())
            sel_sig = f3.selectbox("篩選操作訊號", options=sig_opts)

            view = rk.copy()
            if only_watch:
                view = view[view["is_watchlist"] == 1]
            if sel_sec != "全部":
                view = view[view["sector_key"] == sel_sec]
            if sel_sig != "全部":
                view = view[view["action_signal"] == sel_sig]

            top_alloc = rk[rk["recommended_weight"] > 0].copy()
            if not top_alloc.empty:
                fig_alloc = px.bar(
                    top_alloc,
                    x="ticker",
                    y=top_alloc["recommended_weight"] * 100.0,
                    color="action_signal",
                    hover_data=["name", "sector_key", "composite_score", "valuation_gap_pct"],
                    title=f"風險調整建議投組權重 Top-{len(top_alloc)} (現金保留 {out.regime.recommended_cash_pct:.0%})",
                    labels={"y": "建議配置權重 (%)", "ticker": "股票代號"},
                )
                fig_alloc.update_layout(height=340)
                st.plotly_chart(fig_alloc, use_container_width=True)

            disp_cols = [
                "ticker", "name", "sector_key", "action_signal", "close",
                "fair_value_low", "fair_value_mid", "fair_value_high", "valuation_gap_pct",
                "fundamental_score", "momentum_score", "policy_guard_score",
                "composite_score", "recommended_weight", "valuation_method",
            ]
            avail_cols = [c for c in disp_cols if c in view.columns]
            st.dataframe(view[avail_cols].round(3), width="stretch", hide_index=True)

    # ---------------- Tab 4: Single-Stock X-Ray ----------------
    with tab4:
        rk = out.rankings
        if rk.empty:
            st.info("無個股資料可供檢視。")
        else:
            options = [f"{r.ticker} {r.name}" for r in rk.itertuples(index=False)]
            choice = st.selectbox("選擇個股進行雙層深度診斷", options=options)
            sel_ticker = choice.split(" ")[0]
            row = rk[rk["ticker"] == sel_ticker].iloc[0]

            k1, k2, k3, k4, k5 = st.columns(5)
            k1.metric("收盤價", f"{row['close']:.2f}")
            k2.metric(f"公允價值中軸 ({row['valuation_method']})", f"{row['fair_value_mid']:.2f}", f"{row['valuation_gap_pct']:+.1f}%")
            k3.metric("TTM ROE / 營收YoY", f"{row['ttm_roe']:.1%}", f"YoY {row['rev_yoy_pct']:+.1f}%")
            k4.metric("費半 Beta / 匯率 Beta", f"{row['beta_sox']:.2f} / {row['beta_fx']:.2f}")
            k5.metric("綜合評分 / 建議權重", f"{row['composite_score']:+.2f}", f"{row['recommended_weight']:.1%}")

            c_left, c_right = st.columns(2)
            with c_left:
                # Factor Contribution Waterfall (exact parity with engine composite_score)
                comps = [
                    ("經濟與基本面引力", float(row["contrib_fundamental"])),
                    ("美股與匯率傳導", float(row["contrib_us_fx"])),
                    ("三大法人籌碼動能", float(row["contrib_chip"])),
                    ("產業動能移轉通量", float(row["contrib_flux"])),
                    ("短期價量趨勢", float(row["contrib_trend"])),
                    ("散戶過熱/漲停阻尼", float(row["contrib_retail"])),
                    ("動能邊界截斷調整", float(row["contrib_mom_clip"])),
                    ("國家隊護盤位能", float(row["contrib_guard"])),
                    ("情境/法規事件調節", float(row["scenario_adj"])),
                ]
                fig_wf = go.Figure(
                    go.Waterfall(
                        orientation="v",
                        measure=["relative"] * len(comps) + ["total"],
                        x=[c[0] for c in comps] + ["綜合總分"],
                        y=[c[1] for c in comps] + [0],
                    )
                )
                fig_wf.update_layout(title=f"{sel_ticker} 因子歸因瀑布圖", height=380)
                st.plotly_chart(fig_wf, use_container_width=True)

            with c_right:
                t_prices = prices[(prices["ticker"] == sel_ticker) & (prices["trade_date"] <= as_of_date)].tail(120)
                fig_p = go.Figure()
                fig_p.add_trace(go.Scatter(x=t_prices["trade_date"], y=t_prices["close"], name="收盤價"))
                fig_p.add_hline(y=float(row["fair_value_mid"]), line_dash="solid", line_color="green", annotation_text="公允中軸")
                fig_p.add_hline(y=float(row["fair_value_low"]), line_dash="dot", line_color="teal", annotation_text="價值下緣")
                fig_p.add_hline(y=float(row["fair_value_high"]), line_dash="dot", line_color="orange", annotation_text="價值上緣")
                fig_p.update_layout(title=f"{sel_ticker} 近 120 日走勢 vs 公允價值區間", height=380)
                st.plotly_chart(fig_p, use_container_width=True)

            # Monthly Revenue & Quarterly Margins
            t_revs = revs[(revs["ticker"] == sel_ticker) & (revs["publish_date"] <= as_of_date)].tail(12)
            if not t_revs.empty:
                fig_rev = px.bar(
                    t_revs,
                    x="rev_month",
                    y="yoy_pct",
                    title=f"{sel_ticker} 近 12 個月營收年增率 (YoY %，已對齊公告時點)",
                )
                fig_rev.update_layout(height=280)
                st.plotly_chart(fig_rev, use_container_width=True)

    # ---------------- Tab 5: Walk-Forward Backtest & Live Ledger ----------------
    with tab5:
        st.subheader("1️⃣ 歷史滾動推估 (Walk-Forward PIT Backtest)")
        bt_col1, bt_col2 = st.columns([1, 3])
        rebal_step = bt_col1.selectbox("再平衡週期 (交易日)", options=[5, 10, 20], index=1)
        apply_scen_bt = bt_col1.checkbox("套用左側情境滑桿至歷史回測", value=False)
        if bt_col1.button("▶️ 執行歷史無前視偏誤回測"):
            with st.spinner("正在執行 Walk-Forward 滾動回測（次日開盤成交，扣除滑價、手續費與 0.3% 證交稅）..."):
                bt = run_walk_forward_backtest(
                    cfg=cfg,
                    universe_df=univ,
                    prices_df=prices,
                    chips_df=chips,
                    revenues_df=revs,
                    financials_df=fins,
                    macro_df=macro,
                    rebalance_days=rebal_step,
                    scenario=scenario if apply_scen_bt else ScenarioOverrides(),
                )
                st.session_state["last_bt"] = bt

        bt = st.session_state.get("last_bt")
        if bt is not None and bt.summary:
            s = bt.summary
            k_cols = st.columns(6)
            k_cols[0].metric("累積淨報酬", f"{s['total_return_pct']:+.2f}%")
            k_cols[1].metric("大盤基準報酬", f"{s['benchmark_return_pct']:+.2f}%")
            k_cols[2].metric("超額報酬", f"{s['excess_return_pct']:+.2f}%")
            k_cols[3].metric("夏普比率", f"{s['sharpe_ratio']:.2f}")
            k_cols[4].metric("最大回撤", f"{s['max_drawdown_pct']:.2f}%")
            k_cols[5].metric("平均 Rank IC", f"{s['mean_rank_ic']:+.3f}")

            fig_eq = go.Figure()
            fig_eq.add_trace(go.Scatter(x=bt.equity_curve["trade_date"], y=bt.equity_curve["nav"], name="雙層策略淨值 (含稅費)"))
            fig_eq.add_trace(go.Scatter(x=bt.equity_curve["trade_date"], y=bt.equity_curve["bench_nav"], name="台股基準淨值"))
            fig_eq.update_layout(title="Walk-Forward 累積淨值曲線", height=340)
            st.plotly_chart(fig_eq, use_container_width=True)

            if not bt.regime_breakdown.empty:
                st.dataframe(bt.regime_breakdown.round(3), width="stretch", hide_index=True)

        st.divider()
        st.subheader("2️⃣ 現階段資料即時推演印證帳本 (Live Prediction Ledger)")
        attr = analyze_live_attribution(repo)
        for msg in attr.insights:
            st.info(msg)

        if not attr.factor_ic.empty:
            c_ic1, c_ic2 = st.columns(2)
            with c_ic1:
                st.dataframe(attr.horizon_summary.round(2), width="stretch", hide_index=True)
            with c_ic2:
                fig_fic = px.bar(
                    attr.factor_ic,
                    x="label",
                    y="live_rank_ic",
                    color="live_rank_ic",
                    color_continuous_scale="RdYlGn",
                    title="實盤因子解釋力 (Live Rank IC，依預測週期分層)",
                )
                fig_fic.update_layout(height=300)
                st.plotly_chart(fig_fic, use_container_width=True)

        ledger_df = repo.load_ledger(limit=100)
        if not ledger_df.empty:
            st.dataframe(
                ledger_df[
                    [
                        "as_of_date", "ticker", "regime_label", "entry_price",
                        "fair_value_mid", "fundamental_score", "momentum_score",
                        "composite_score", "recommended_weight", "expected_direction",
                    ]
                ].round(3),
                width="stretch",
                hide_index=True,
            )


if __name__ == "__main__":
    main()
