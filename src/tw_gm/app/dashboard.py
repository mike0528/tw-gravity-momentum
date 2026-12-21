"""Streamlit Interactive Dashboard for TW-Gravity-Momentum v2."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from tw_gm.app.stock_detail import render_stock_detail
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
    page_icon=":material/monitoring:",
    layout="wide",
)


@st.cache_resource
def get_cfg_and_repo():
    cfg = load_config()
    repo = MarketRepository(cfg.database.resolve_path())
    return cfg, repo


@st.cache_data(ttl=300)
def load_market_frames(_repo: MarketRepository):
    return _repo.load_modeling_frames()


def main() -> None:
    cfg, repo = get_cfg_and_repo()

    # Initialize session state cleanly
    if "detail_ticker" not in st.session_state:
        st.session_state["detail_ticker"] = None
    if "last_handled_row" not in st.session_state:
        st.session_state["last_handled_row"] = None

    title_col, search_col = st.columns([2.2, 1.0], vertical_alignment="bottom")
    with title_col:
        st.title("台股趨勢預判與選股建議系統 (v2)")
        st.caption("雙層白箱耦合架構：經濟與公司經營引力 (含循環股 TTC ROE) × 台灣淺碟動能移轉場 × Core-Satellite 配置")

    # Sidebar: Sync, Portfolio Mode, Scenario Sliders, Ledger Actions
    with st.sidebar:
        st.header(":material/tune: 控制中心與情境模擬")
        if st.button("同步最新台股與美股總經資料", icon=":material/sync:", width="stretch"):
            with st.spinner("正在同步 TWSE/TPEx、美股指標與 FinMind..."):
                pipe = DataPipeline(cfg, repo)
                stats = pipe.sync_all(backfill_finmind=True, max_finmind_tickers=40)
                eval_cnt = evaluate_pending_predictions(repo)
                st.cache_data.clear()
            st.success(f"同步完成！核心池 {stats.get('core_pool_size', 0)} 檔，結算帳本 {eval_cnt} 筆。")

        st.subheader("投組配置模式")
        port_mode_label = st.segmented_control(
            "配置策略",
            options=["Core-Satellite", "Pure Alpha"],
            default="Core-Satellite" if cfg.portfolio.mode == "core_satellite" else "Pure Alpha",
            key="port_mode_ctrl",
        ) or "Core-Satellite"
        active_mode = "core_satellite" if port_mode_label == "Core-Satellite" else "pure_alpha"
        cfg_active = cfg.model_copy(deep=True)
        cfg_active.portfolio.mode = active_mode

        st.subheader("外部因素 / 法規事件情境模擬")
        us_shock = st.slider("美股科技股衝擊 (SOX/NVDA)", -1.0, 1.0, 0.0, 0.1)
        tariff_risk = st.slider("地緣政治 / 關稅法規風險", 0.0, 1.0, 0.0, 0.1)
        elec_boost = st.slider("電價 / 綠能電網政策偏向", -1.0, 1.0, 0.0, 0.1)
        force_guard = st.checkbox("模擬啟動國安基金 / 官股強力護盤", value=False)
        fund_tilt = st.slider("基本面 vs 動能移轉權重微調", -0.25, 0.25, 0.0, 0.05)

        scenario = ScenarioOverrides(
            us_tech_shock=us_shock,
            geopolitical_tariff_risk=tariff_risk,
            electricity_policy_boost=elec_boost,
            force_state_guard=force_guard,
            fundamental_tilt=fund_tilt,
        )

    univ_all, prices_core, chips, revs, fins, macro = load_market_frames(repo)
    prices = prices_core

    if prices_core.empty:
        st.warning("目前資料庫尚無行情資料，請點擊左側「同步最新台股與美股總經資料」或於終端機執行 `uv run twgm-sync`。")
        return

    all_dates = sorted(prices_core["trade_date"].unique())
    with st.sidebar:
        as_of_date = st.selectbox("推演基準日 (Point-in-Time)", options=list(reversed(all_dates[-60:])), index=0)

    engine = GravityMomentumEngine(cfg_active)
    out = engine.run_snapshot(
        universe_df=univ_all,
        prices_df=prices_core,
        chips_df=chips,
        revenues_df=revs,
        financials_df=fins,
        macro_df=macro,
        as_of_date=as_of_date,
        scenario=scenario,
    )

    # OpenStock-inspired global quick search
    with search_col:
        if not out.rankings.empty:
            s_opts = ["快速搜尋個股（代號或名稱）..."] + [
                f"{r.ticker} {r.name}" for r in out.rankings.itertuples(index=False)
            ]
            s_col1, s_col2 = st.columns([3, 1], vertical_alignment="bottom")
            chosen_quick = s_col1.selectbox("快速檢視個股", options=s_opts, index=0, label_visibility="collapsed", key="quick_search_box")
            if s_col2.button("看詳情", icon=":material/open_in_new:", width="stretch", key="quick_search_btn"):
                if chosen_quick != s_opts[0]:
                    st.session_state["detail_ticker"] = chosen_quick.split(" ")[0]

    @st.dialog(
        "個股決策卡與 K 線深度分析",
        width="large",
        position="center",
        on_dismiss=lambda: st.session_state.update({"detail_ticker": None, "last_handled_row": None}),
    )
    def open_stock_dialog(sel_t: str) -> None:
        match = out.rankings[out.rankings["ticker"] == sel_t]
        if match.empty:
            st.warning(f"找不到 {sel_t} 的最新推演資料。")
            return
        render_stock_detail(
            ticker=sel_t,
            row=match.iloc[0],
            prices_df=prices,
            revs_df=revs,
            as_of_date=as_of_date,
            key_prefix="dlg",
        )

    with st.sidebar:
        st.divider()
        if st.button("將本次推演寫入即時印證帳本", icon=":material/edit_note:", width="stretch"):
            run_id, logged = record_live_prediction(repo, out)
            eval_cnt = evaluate_pending_predictions(repo)
            st.success(f"已記錄 {logged} 檔至帳本 ({run_id})，並新結算 {eval_cnt} 筆到期預測。")

    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        [
            ":material/explore: 市場體制與總經脈動",
            ":material/waves: 產業動能移轉場",
            ":material/leaderboard: 雙層選股與建議配置",
            ":material/candlestick_chart: 個股深度透視 (X-Ray)",
            ":material/fact_check: 歷史推估與即時印證中心",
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
                [{"體制": REGIME_LABELS[k], "機率 (%)": v * 100.0} for k, v in out.regime.probabilities.items()]
            )
            fig_prob = px.bar(
                prob_df, x="體制", y="機率 (%)", color="體制",
                title="台股四象限體制軟機率分佈", text_auto=".1f",
            )
            fig_prob.update_layout(showlegend=False, height=340)
            st.plotly_chart(fig_prob, width="stretch", alt="Four-regime soft probability bar chart")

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
            st.plotly_chart(fig_w, width="stretch", alt="Current regime blended weights donut chart")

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
                st.plotly_chart(fig_sec, width="stretch", alt="Sector momentum transfer quadrant scatter chart")

            with col_b:
                if not flux_mat.empty:
                    lbl_map = {k: (cfg_active.sectors[k].label if k in cfg_active.sectors else k) for k in flux_mat.index}
                    mat_disp = flux_mat.rename(index=lbl_map, columns=lbl_map)
                    fig_hm = px.imshow(
                        mat_disp,
                        text_auto=".2f",
                        color_continuous_scale="Blues",
                        title="跨產業資金動能移轉通量矩陣 (列：流出源 → 欄：流入接收)",
                    )
                    fig_hm.update_layout(height=440)
                    st.plotly_chart(fig_hm, width="stretch", alt="Cross-sector momentum transfer flux heatmap")

            st.dataframe(
                sec_df[["label", "stock_count", "net_transfer_flux", "capital_potential", "valuation_stretch", "ret_20d_avg_pct"]].round(3),
                width="stretch",
                hide_index=True,
                alt="Sector momentum transfer summary table",
            )

    # ---------------- Tab 3: Stock Screener & Portfolio ----------------
    with tab3:
        rk = out.rankings.copy()
        if rk.empty:
            st.info("無符合條件之股票評分資料。")
        else:
            f1, f2, f3, f4 = st.columns([0.9, 1.1, 1.1, 1.4], vertical_alignment="bottom")
            only_watch = f1.checkbox("僅顯示自選股", value=False)
            sec_opts = ["全部"] + sorted(rk["sector_key"].unique().tolist())
            sel_sec = f2.selectbox("篩選產業群組", options=sec_opts)
            sig_opts = ["全部"] + sorted(rk["action_signal"].unique().tolist())
            sel_sig = f3.selectbox("篩選操作訊號", options=sig_opts)
            name_kw = f4.text_input("關鍵字搜尋（代號或名稱）", placeholder="例如：2330 或 台積電")

            view = rk.copy()
            if only_watch:
                view = view[view["is_watchlist"] == 1]
            if sel_sec != "全部":
                view = view[view["sector_key"] == sel_sec]
            if sel_sig != "全部":
                view = view[view["action_signal"] == sel_sig]
            if name_kw.strip():
                kw = name_kw.strip()
                view = view[
                    view["ticker"].astype(str).str.contains(kw, case=False, na=False)
                    | view["name"].astype(str).str.contains(kw, case=False, na=False)
                ]

            top_alloc = rk[rk["recommended_weight"] > 0].copy().sort_values("recommended_weight", ascending=False)
            if not top_alloc.empty:
                top_alloc["label"] = top_alloc["ticker"].astype(str) + " " + top_alloc["name"].astype(str)
                top_alloc["weight_pct"] = top_alloc["recommended_weight"] * 100.0
                fig_alloc = px.bar(
                    top_alloc,
                    x="label",
                    y="weight_pct",
                    color="action_signal",
                    text_auto=".1f",
                    hover_data=["sector_key", "composite_score", "valuation_gap_pct", "roe_mode"],
                    title=f"風險調整建議投組權重 Top-{len(top_alloc)}（{port_mode_label}，現金保留 {out.regime.recommended_cash_pct:.0%}）",
                    labels={"weight_pct": "建議配置權重 (%)", "label": "股票"},
                )
                # Force categorical x-axis so numeric tickers aren't spaced from 2000..6000
                fig_alloc.update_xaxes(type="category", categoryorder="total descending", tickangle=-35)
                fig_alloc.update_layout(height=360, margin=dict(b=80))
                st.plotly_chart(fig_alloc, width="stretch", alt="Recommended portfolio weights bar chart")

            st.caption("提示：點擊表格左側勾選任一股票列，即可直接開啟「決策卡 + K 線 / 月季線 / 量能 / 指標」詳情視窗。")
            disp_cols = [
                "ticker", "name", "sector_key", "roe_mode", "action_signal", "close",
                "fair_value_low", "fair_value_mid", "fair_value_high", "valuation_gap_pct",
                "fundamental_score", "momentum_score", "policy_guard_score",
                "composite_score", "recommended_weight", "valuation_method",
            ]
            avail_cols = [c for c in disp_cols if c in view.columns]
            table_df = view[avail_cols].reset_index(drop=True).round(3)

            sel_event = st.dataframe(
                table_df,
                width="stretch",
                hide_index=True,
                on_select="rerun",
                selection_mode="single-row",
                key="screener_table",
                alt="Dual-layer stock screener table; select a row to open detailed chart dialog",
                column_config={
                    "ticker": st.column_config.TextColumn("代號"),
                    "name": st.column_config.TextColumn("名稱"),
                    "sector_key": st.column_config.TextColumn("產業"),
                    "roe_mode": st.column_config.TextColumn("估值模式"),
                    "action_signal": st.column_config.TextColumn("操作訊號"),
                    "close": st.column_config.NumberColumn("收盤價", format="%.2f"),
                    "fair_value_low": st.column_config.NumberColumn("公允下緣", format="%.1f"),
                    "fair_value_mid": st.column_config.NumberColumn("公允中軸", format="%.1f"),
                    "fair_value_high": st.column_config.NumberColumn("公允上緣", format="%.1f"),
                    "valuation_gap_pct": st.column_config.NumberColumn("價值偏離%", format="%+.1f%%"),
                    "recommended_weight": st.column_config.NumberColumn("建議權重", format="%.2%"),
                },
            )
            sel_rows = sel_event.selection.rows if sel_event and hasattr(sel_event, "selection") else []
            if sel_rows:
                row_idx = sel_rows[0]
                if 0 <= row_idx < len(table_df):
                    picked_ticker = str(table_df.iloc[row_idx]["ticker"])
                    sig_key = f"{as_of_date}:{picked_ticker}:{row_idx}"
                    if st.session_state["last_handled_row"] != sig_key:
                        st.session_state["last_handled_row"] = sig_key
                        st.session_state["detail_ticker"] = picked_ticker
            else:
                st.session_state["last_handled_row"] = None

    # ---------------- Tab 4: Single-Stock X-Ray ----------------
    with tab4:
        rk = out.rankings
        if rk.empty:
            st.info("無個股資料可供檢視。")
        else:
            options = [f"{r.ticker} {r.name}" for r in rk.itertuples(index=False)]
            choice = st.selectbox("選擇個股進行雙層深度診斷", options=options, key="tab4_stock_select")
            sel_ticker = choice.split(" ")[0]
            row = rk[rk["ticker"] == sel_ticker].iloc[0]
            render_stock_detail(
                ticker=sel_ticker,
                row=row,
                prices_df=prices,
                revs_df=revs,
                as_of_date=as_of_date,
                key_prefix="tab4",
            )

    # ---------------- Tab 5: Walk-Forward Backtest & Live Ledger ----------------
    with tab5:
        st.subheader("1. 歷史滾動推估 (Walk-Forward PIT Backtest)")
        bt_col1, bt_col2, bt_col3 = st.columns([1.2, 1.2, 1.6], vertical_alignment="bottom")
        rebal_step = bt_col1.selectbox("再平衡週期 (交易日)", options=[5, 10, 20], index=1)
        apply_scen_bt = bt_col2.checkbox("套用左側情境滑桿至歷史回測", value=False)
        if bt_col3.button("執行策略對比回測 (Core-Satellite vs Pure Alpha)", icon=":material/play_arrow:", width="stretch"):
            scen_bt = scenario if apply_scen_bt else ScenarioOverrides()
            with st.spinner("正在執行雙模式 Walk-Forward 滾動回測（次日開盤成交，扣除滑價、手續費與 0.3% 證交稅）..."):
                cfg_cs = cfg.model_copy(deep=True)
                cfg_cs.portfolio.mode = "core_satellite"
                cfg_pa = cfg.model_copy(deep=True)
                cfg_pa.portfolio.mode = "pure_alpha"
                bt_cs = run_walk_forward_backtest(
                    cfg=cfg_cs, universe_df=univ_all, prices_df=prices_core, chips_df=chips,
                    revenues_df=revs, financials_df=fins, macro_df=macro,
                    start_date="2024-01-01", rebalance_days=rebal_step, scenario=scen_bt,
                )
                bt_pa = run_walk_forward_backtest(
                    cfg=cfg_pa, universe_df=univ_all, prices_df=prices_core, chips_df=chips,
                    revenues_df=revs, financials_df=fins, macro_df=macro,
                    start_date="2024-01-01", rebalance_days=rebal_step, scenario=scen_bt,
                )
                st.session_state["last_bt_cs"] = bt_cs
                st.session_state["last_bt_pa"] = bt_pa

        bt_cs = st.session_state.get("last_bt_cs")
        bt_pa = st.session_state.get("last_bt_pa")
        if bt_cs is not None and bt_cs.summary:
            s = bt_cs.summary
            st.markdown("#### Core-Satellite (含核心權值錨定)")
            k_cols = st.columns(6)
            k_cols[0].metric("累積淨報酬", f"{s['total_return_pct']:+.2f}%")
            k_cols[1].metric("大盤基準報酬", f"{s['benchmark_return_pct']:+.2f}%")
            k_cols[2].metric("超額報酬", f"{s['excess_return_pct']:+.2f}%")
            k_cols[3].metric("夏普比率", f"{s['sharpe_ratio']:.2f}")
            k_cols[4].metric("最大回撤", f"{s['max_drawdown_pct']:.2f}%")
            k_cols[5].metric("平均 Rank IC", f"{s['mean_rank_ic']:+.3f}")

            fig_eq = go.Figure()
            fig_eq.add_trace(go.Scatter(x=bt_cs.equity_curve["trade_date"], y=bt_cs.equity_curve["nav"], name="Core-Satellite 淨值"))
            if bt_pa is not None and not bt_pa.equity_curve.empty:
                fig_eq.add_trace(go.Scatter(x=bt_pa.equity_curve["trade_date"], y=bt_pa.equity_curve["nav"], name="Pure Alpha 淨值"))
            fig_eq.add_trace(go.Scatter(x=bt_cs.equity_curve["trade_date"], y=bt_cs.equity_curve["bench_nav"], name="台股基準 ^TWII"))
            fig_eq.update_layout(title="Walk-Forward 累積淨值曲線對比", height=360)
            st.plotly_chart(fig_eq, width="stretch", alt="Walk-forward equity curve comparison")

            if bt_pa is not None and bt_pa.summary:
                cmp_df = pd.DataFrame(
                    [
                        {"策略模式": "Core-Satellite", **{k: round(v, 3) for k, v in bt_cs.summary.items()}},
                        {"策略模式": "Pure Alpha", **{k: round(v, 3) for k, v in bt_pa.summary.items()}},
                    ]
                )
                st.dataframe(cmp_df, width="stretch", hide_index=True, alt="Backtest comparison table")

            if not bt_cs.regime_breakdown.empty:
                st.dataframe(bt_cs.regime_breakdown.round(3), width="stretch", hide_index=True, alt="Regime breakdown table")

        st.divider()
        st.subheader("2. 現階段資料即時推演印證帳本 (Live Prediction Ledger)")
        attr = analyze_live_attribution(repo)
        for msg in attr.insights:
            st.info(msg)

        if not attr.factor_ic.empty:
            c_ic1, c_ic2 = st.columns(2)
            with c_ic1:
                st.dataframe(attr.horizon_summary.round(2), width="stretch", hide_index=True, alt="Live prediction horizon summary")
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
                st.plotly_chart(fig_fic, width="stretch", alt="Live factor Rank IC bar chart")

        ledger_df = repo.load_ledger(limit_runs=3)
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
                alt="Recent live prediction ledger entries",
            )

    # Open modal dialog when a ticker was clicked/searched
    if st.session_state.get("detail_ticker"):
        open_stock_dialog(str(st.session_state["detail_ticker"]))


if __name__ == "__main__":
    main()
