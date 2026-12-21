"""Interactive TradingView-style Stock Detail View & Decision Card component."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from tw_gm.model.technicals import build_decision_card, compute_technical_series

# Taiwan market convention: Red = Up, Green = Down
TW_UP_COLOR = "#e53935"
TW_DOWN_COLOR = "#2e7d32"

TIMEFRAME_BARS = {
    "1M": 22,
    "3M": 65,
    "6M": 130,
    "1Y": 252,
    "ALL": 2000,
}


def render_stock_detail(
    ticker: str,
    row: pd.Series,
    prices_df: pd.DataFrame,
    revs_df: pd.DataFrame,
    as_of_date: str,
    key_prefix: str = "detail",
) -> None:
    """Render full stock Decision Card, K-line chart with MAs/indicators, waterfall, and revenue YoY."""
    name = str(row.get("name") or ticker)
    sector = str(row.get("sector_key", "other"))
    roe_mode = str(row.get("roe_mode", "Normal"))
    signal = str(row.get("action_signal", "中性觀察輪動"))

    t_prices_full = prices_df[
        (prices_df["ticker"] == ticker) & (prices_df["trade_date"] <= as_of_date)
    ].copy()
    tech_full = compute_technical_series(t_prices_full)
    card = build_decision_card(row, tech_full)

    # Header & badges
    st.markdown(f"### {ticker} {name}  `{sector}`  `{roe_mode}`  **{signal}**")
    st.info(card.thesis, icon=":material/analytics:")

    # Key Actionable Price Levels
    k1, k2, k3, k4, k5, k6 = st.columns(6)
    k1.metric("收盤價", f"{row['close']:.2f}")
    k2.metric(f"公允中軸 ({row['valuation_method']})", f"{row['fair_value_mid']:.2f}", f"{row['valuation_gap_pct']:+.1f}%")
    k3.metric("60日支撐價", f"{card.support_60d:.2f}")
    k4.metric("60日壓力價", f"{card.resistance_60d:.2f}")
    k5.metric("波動參考停損", f"{card.ref_stop_loss:.2f}")
    k6.metric("綜合評分 / 權重", f"{row['composite_score']:+.2f}", f"{row['recommended_weight']:.1%}")

    # TradingView-style controls
    ctrl1, ctrl2, ctrl3 = st.columns([1.2, 2.2, 1.2])
    with ctrl1:
        tf = st.segmented_control(
            "顯示週期",
            options=["1M", "3M", "6M", "1Y", "ALL"],
            default="6M",
            key=f"{key_prefix}_tf_{ticker}",
        ) or "6M"
    with ctrl2:
        overlays = st.pills(
            "疊加指標",
            options=["MA5", "MA20 月線", "MA60 季線", "MA120 半年線", "布林通道", "公允價值帶"],
            default=["MA5", "MA20 月線", "MA60 季線", "公允價值帶"],
            selection_mode="multi",
            key=f"{key_prefix}_ov_{ticker}",
        ) or []
    with ctrl3:
        sub_ind = st.segmented_control(
            "副圖指標",
            options=["成交量", "成交量+RSI", "成交量+MACD"],
            default="成交量+RSI",
            key=f"{key_prefix}_sub_{ticker}",
        ) or "成交量+RSI"

    bars = TIMEFRAME_BARS.get(tf, 130)
    t_view = tech_full.tail(bars).copy()

    if not t_view.empty:
        fig_k = _build_kline_figure(
            t_view=t_view,
            row=row,
            overlays=list(overlays),
            sub_ind=sub_ind,
            title=f"{ticker} {name} K線趨勢圖 ({tf}) — 紅漲綠跌",
        )
        st.plotly_chart(fig_k, width="stretch", alt=f"{ticker} {name} candlestick chart with moving averages")
    else:
        st.warning("此個股尚無足夠歷史日線資料可供繪製 K 線圖。")

    # Decision Checklist + Risks | Factor Attribution Waterfall
    col_l, col_r = st.columns([1.05, 1.0])
    with col_l:
        with st.container(border=True):
            st.markdown("#### 趨勢與基本面檢核清單")
            for passed, label, detail in card.checklist:
                icon = "✅" if passed else "⚠️"
                st.markdown(f"{icon} **{label}** — {detail}")
            if card.risks:
                st.divider()
                st.markdown("#### 風險警示")
                for rk_msg in card.risks:
                    st.warning(rk_msg)

    with col_r:
        comps = [
            ("經濟與基本面引力", float(row.get("contrib_fundamental", 0.0))),
            ("美股與匯率傳導", float(row.get("contrib_us_fx", 0.0))),
            ("三大法人籌碼動能", float(row.get("contrib_chip", 0.0))),
            ("產業動能移轉通量", float(row.get("contrib_flux", 0.0))),
            ("短期價量趨勢", float(row.get("contrib_trend", 0.0))),
            ("散戶過熱/漲停阻尼", float(row.get("contrib_retail", 0.0))),
            ("動能邊界截斷調整", float(row.get("contrib_mom_clip", 0.0))),
            ("國家隊護盤位能", float(row.get("contrib_guard", 0.0))),
            ("情境/法規事件調節", float(row.get("scenario_adj", 0.0))),
        ]
        fig_wf = go.Figure(
            go.Waterfall(
                orientation="v",
                measure=["relative"] * len(comps) + ["total"],
                x=[c[0] for c in comps] + ["綜合總分"],
                y=[c[1] for c in comps] + [0],
            )
        )
        fig_wf.update_layout(title=f"{ticker} 雙層因子歸因瀑布圖", height=360, margin=dict(t=40, b=20, l=20, r=20))
        st.plotly_chart(fig_wf, width="stretch", alt=f"{ticker} factor attribution waterfall chart")

    # Monthly revenue YoY chart
    t_revs = revs_df[(revs_df["ticker"] == ticker) & (revs_df["publish_date"] <= as_of_date)].tail(12)
    if not t_revs.empty:
        fig_rev = px.bar(
            t_revs,
            x="rev_month",
            y="yoy_pct",
            color=t_revs["yoy_pct"].fillna(0.0).apply(lambda v: "成長" if v >= 0 else "衰退"),
            color_discrete_map={"成長": TW_UP_COLOR, "衰退": TW_DOWN_COLOR},
            title=f"{ticker} {name} 近 12 個月營收年增率 (YoY %，已對齊法定公告日)",
            labels={"rev_month": "營收月份", "yoy_pct": "YoY (%)", "color": "狀態"},
        )
        fig_rev.update_layout(height=250, showlegend=False, margin=dict(t=40, b=20, l=20, r=20))
        st.plotly_chart(fig_rev, width="stretch", alt=f"{ticker} monthly revenue year-over-year chart")


def _build_kline_figure(
    t_view: pd.DataFrame,
    row: pd.Series,
    overlays: list[str],
    sub_ind: str,
    title: str,
) -> go.Figure:
    has_third = sub_ind in {"成交量+RSI", "成交量+MACD"}
    n_rows = 3 if has_third else 2
    row_heights = [0.58, 0.20, 0.22] if has_third else [0.74, 0.26]

    fig = make_subplots(
        rows=n_rows,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.04,
        row_heights=row_heights,
    )

    x_dates = t_view["trade_date"].astype(str)
    # Row 1: Candlestick (TW style: red up, green down)
    fig.add_trace(
        go.Candlestick(
            x=x_dates,
            open=t_view["open"],
            high=t_view["high"],
            low=t_view["low"],
            close=t_view["close"],
            increasing_line_color=TW_UP_COLOR,
            increasing_fillcolor=TW_UP_COLOR,
            decreasing_line_color=TW_DOWN_COLOR,
            decreasing_fillcolor=TW_DOWN_COLOR,
            name="K線",
        ),
        row=1,
        col=1,
    )

    # Moving average overlays
    ma_specs = [
        ("MA5", "ma5", "#f59e0b", 1.2),
        ("MA20 月線", "ma20", "#2563eb", 1.6),
        ("MA60 季線", "ma60", "#7c3aed", 1.8),
        ("MA120 半年線", "ma120", "#0891b2", 1.6),
    ]
    for label, col, color, width in ma_specs:
        if label in overlays and col in t_view.columns:
            fig.add_trace(
                go.Scatter(
                    x=x_dates,
                    y=t_view[col],
                    mode="lines",
                    name=label,
                    line=dict(color=color, width=width),
                ),
                row=1,
                col=1,
            )

    if "布林通道" in overlays and "bb_upper" in t_view.columns:
        fig.add_trace(
            go.Scatter(
                x=x_dates, y=t_view["bb_upper"], mode="lines", name="布林上軌",
                line=dict(color="rgba(100,116,139,0.5)", width=1, dash="dot"),
            ),
            row=1, col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=x_dates, y=t_view["bb_lower"], mode="lines", name="布林下軌",
                line=dict(color="rgba(100,116,139,0.5)", width=1, dash="dot"),
                fill="tonexty", fillcolor="rgba(148,163,184,0.10)",
            ),
            row=1, col=1,
        )

    if "公允價值帶" in overlays:
        fv_mid = float(row["fair_value_mid"])
        fv_low = float(row["fair_value_low"])
        fv_high = float(row["fair_value_high"])
        fig.add_hline(y=fv_mid, line_dash="solid", line_color="#16a34a", line_width=1.2,
                      annotation_text=f"公允中軸 {fv_mid:.1f}", row=1, col=1)
        fig.add_hline(y=fv_low, line_dash="dot", line_color="#0d9488", line_width=1.0,
                      annotation_text=f"下緣 {fv_low:.1f}", row=1, col=1)
        fig.add_hline(y=fv_high, line_dash="dot", line_color="#ea580c", line_width=1.0,
                      annotation_text=f"上緣 {fv_high:.1f}", row=1, col=1)

    # Row 2: Volume bars colored by candle direction
    is_up = t_view["close"] >= t_view["open"]
    vol_colors = [TW_UP_COLOR if u else TW_DOWN_COLOR for u in is_up]
    fig.add_trace(
        go.Bar(x=x_dates, y=t_view["volume"], name="成交量", marker_color=vol_colors, opacity=0.75),
        row=2,
        col=1,
    )
    if "vol_ma20" in t_view.columns:
        fig.add_trace(
            go.Scatter(x=x_dates, y=t_view["vol_ma20"], name="量MA20", line=dict(color="#64748b", width=1.1)),
            row=2,
            col=1,
        )

    # Row 3: Optional RSI or MACD
    if sub_ind == "成交量+RSI":
        fig.add_trace(
            go.Scatter(x=x_dates, y=t_view["rsi14"], name="RSI(14)", line=dict(color="#8b5cf6", width=1.5)),
            row=3, col=1,
        )
        fig.add_hline(y=70, line_dash="dot", line_color=TW_UP_COLOR, row=3, col=1)
        fig.add_hline(y=30, line_dash="dot", line_color=TW_DOWN_COLOR, row=3, col=1)
    elif sub_ind == "成交量+MACD":
        hist_colors = [TW_UP_COLOR if v >= 0 else TW_DOWN_COLOR for v in t_view["macd_hist"].fillna(0.0)]
        fig.add_trace(
            go.Bar(x=x_dates, y=t_view["macd_hist"], name="MACD柱", marker_color=hist_colors),
            row=3, col=1,
        )
        fig.add_trace(
            go.Scatter(x=x_dates, y=t_view["macd_dif"], name="DIF", line=dict(color="#2563eb", width=1.3)),
            row=3, col=1,
        )
        fig.add_trace(
            go.Scatter(x=x_dates, y=t_view["macd_signal"], name="MACD線", line=dict(color="#f59e0b", width=1.3)),
            row=3, col=1,
        )

    # Use categorical x-axis so weekend/holiday gaps don't distort candles
    fig.update_xaxes(type="category", nticks=10)
    fig.update_layout(
        title=title,
        height=600 if has_third else 490,
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(t=55, b=25, l=45, r=30),
        hovermode="x unified",
    )
    return fig
