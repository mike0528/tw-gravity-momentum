"""Technical indicators and structured white-box Decision Card builder.

Inspired by TradingView Supercharts and daily_stock_analysis Decision Cards:
- MA5 (週線), MA20 (月線), MA60 (季線), MA120 (半年線)
- Bollinger Bands (20, 2)
- RSI (14)
- MACD (12, 26, 9)
- Volume ratio (5D / 20D)
- Support / Resistance levels & Volatility-based reference stop-loss
- Objective checklist & one-line thesis
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

import numpy as np
import pandas as pd


@dataclass
class DecisionCard:
    ticker: str
    name: str
    thesis: str
    ma_alignment: str
    bias_ma20_pct: float
    bias_ma60_pct: float
    rsi_14: float
    macd_signal_label: str
    vol_ratio_5_20: float
    support_60d: float
    resistance_60d: float
    ref_stop_loss: float
    checklist: List[Tuple[bool, str, str]]  # (passed, label, detail)
    risks: List[str]


def compute_technical_series(df: pd.DataFrame) -> pd.DataFrame:
    """Compute OHLCV technical indicators on a single-ticker DataFrame sorted by trade_date."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.sort_values("trade_date").copy()
    close = pd.to_numeric(out["close"], errors="coerce")
    vol = pd.to_numeric(out["volume"], errors="coerce").fillna(0.0)

    out["ma5"] = close.rolling(5).mean()
    out["ma20"] = close.rolling(20).mean()
    out["ma60"] = close.rolling(60).mean()
    out["ma120"] = close.rolling(120).mean()

    std20 = close.rolling(20).std()
    out["bb_mid"] = out["ma20"]
    out["bb_upper"] = out["ma20"] + 2.0 * std20
    out["bb_lower"] = out["ma20"] - 2.0 * std20

    # RSI(14) Wilder-style EMA
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out["rsi14"] = (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)

    # MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    out["macd_dif"] = ema12 - ema26
    out["macd_signal"] = out["macd_dif"].ewm(span=9, adjust=False).mean()
    out["macd_hist"] = out["macd_dif"] - out["macd_signal"]

    out["vol_ma5"] = vol.rolling(5).mean()
    out["vol_ma20"] = vol.rolling(20).mean()
    return out


def build_decision_card(row: pd.Series, tech_df: pd.DataFrame) -> DecisionCard:
    """Build a structured Decision Card combining model metrics + technical trend checks."""
    ticker = str(row.get("ticker", ""))
    name = str(row.get("name") or ticker)
    close = float(row.get("close", 0.0))
    fair_mid = float(row.get("fair_value_mid", close))
    val_gap = float(row.get("valuation_gap_pct", 0.0))
    comp = float(row.get("composite_score", 0.0))
    f_score = float(row.get("fundamental_score", 0.0))
    m_score = float(row.get("momentum_score", 0.0))
    vol_20d = float(row.get("vol_20d", 0.25))
    foreign_5d = float(row.get("foreign_flow_5d", 0.0))
    trust_5d = float(row.get("trust_flow_5d", 0.0))
    retail_pen = float(row.get("retail_penalty", 0.0))
    roe_mode = str(row.get("roe_mode", "Normal"))

    ma5 = ma20 = ma60 = ma120 = float("nan")
    has_ma20 = False
    has_ma60 = False
    rsi14 = 50.0
    macd_label = "中性"
    vol_ratio = 1.0
    sup60 = close * 0.90
    res60 = close * 1.10

    if not tech_df.empty:
        last = tech_df.iloc[-1]
        close = float(last["close"]) if pd.notna(last.get("close")) else close
        if pd.notna(last.get("ma5")):
            ma5 = float(last["ma5"])
        if pd.notna(last.get("ma20")):
            ma20 = float(last["ma20"])
            has_ma20 = True
        if pd.notna(last.get("ma60")):
            ma60 = float(last["ma60"])
            has_ma60 = True
        if pd.notna(last.get("ma120")):
            ma120 = float(last["ma120"])
        rsi14 = float(last["rsi14"]) if pd.notna(last.get("rsi14")) else 50.0
        dif = float(last["macd_dif"]) if pd.notna(last.get("macd_dif")) else 0.0
        sig = float(last["macd_signal"]) if pd.notna(last.get("macd_signal")) else 0.0
        hist = float(last["macd_hist"]) if pd.notna(last.get("macd_hist")) else 0.0
        if dif > sig and hist > 0:
            macd_label = "多頭動能增強"
        elif dif < sig and hist < 0:
            macd_label = "空頭動能轉弱"
        elif dif > sig:
            macd_label = "偏多整理"
        else:
            macd_label = "偏空整理"

        v5 = float(last["vol_ma5"]) if pd.notna(last.get("vol_ma5")) else 0.0
        v20 = float(last["vol_ma20"]) if pd.notna(last.get("vol_ma20")) else 0.0
        vol_ratio = (v5 / v20) if v20 > 0 else 1.0

        tail60 = tech_df.tail(60)
        lows = pd.to_numeric(tail60["low"], errors="coerce").dropna()
        highs = pd.to_numeric(tail60["high"], errors="coerce").dropna()
        if not lows.empty:
            sup60 = float(lows.min())
        if not highs.empty:
            res60 = float(highs.max())

    bias20 = ((close / ma20) - 1.0) * 100.0 if has_ma20 and ma20 > 0 else 0.0
    bias60 = ((close / ma60) - 1.0) * 100.0 if has_ma60 and ma60 > 0 else 0.0

    # MA alignment label (never misreport missing history as bullish alignment)
    if not (has_ma20 and has_ma60):
        ma_align = "歷史資料不足"
    elif np.isfinite(ma5) and close > ma5 > ma20 > ma60:
        ma_align = "強勢多頭排列"
    elif close > ma20 and ma20 >= ma60:
        ma_align = "偏多趨勢"
    elif np.isfinite(ma5) and close < ma5 < ma20 < ma60:
        ma_align = "弱勢空頭排列"
    elif close < ma20 and ma20 <= ma60:
        ma_align = "偏空整理"
    else:
        ma_align = "區間震盪交錯"

    # Reference stop-loss: tighter of 2 * daily volatility (~2 weeks) below close, or 60D support
    daily_vol = max(vol_20d / np.sqrt(252.0), 0.015)
    vol_stop = close * (1.0 - min(max(daily_vol * 2.5, 0.05), 0.12))
    ref_stop = max(vol_stop, sup60 * 0.98) if sup60 < close else vol_stop

    # Checklist inspired by daily_stock_analysis
    ma_passed = bool(has_ma20 and has_ma60 and close >= ma20 and ma20 >= ma60)
    ma_detail = (
        f"距月線 {bias20:+.1f}% / 距季線 {bias60:+.1f}%（{ma_align}）"
        if (has_ma20 and has_ma60)
        else f"歷史資料不足 60 根（目前 {len(tech_df)} 根），無法判讀月/季線"
    )
    checklist: List[Tuple[bool, str, str]] = [
        (val_gap > 0, "基本面估值安全邊際", f"公允價值 {fair_mid:.1f}（偏離 {val_gap:+.1f}%，{roe_mode}）"),
        (ma_passed, "站穩月線與季線", ma_detail),
        ((foreign_5d + trust_5d) > 0, "外資/投信近 5 日偏買", f"外資 {foreign_5d:+.2f} / 投信 {trust_5d:+.2f}"),
        (retail_pen >= -0.05, "籌碼無明顯過熱", f"散戶過熱阻尼 {retail_pen:+.2f}"),
        (has_ma60 and abs(bias60) <= 20.0, "未出現極端乖離追高", f"季線乖離 {bias60:+.1f}%" if has_ma60 else "資料不足"),
        (rsi14 < 75.0, "RSI 未嚴重超買", f"RSI(14) = {rsi14:.1f}"),
    ]

    risks: List[str] = []
    if not has_ma60:
        risks.append("歷史 K 線不足 60 個交易日，技術指標與支撐壓力僅供初步參考。")
    if roe_mode == "Cyclical-TTC":
        risks.append("屬於景氣循環族群，已改採常態化 TTC ROE 估值，仍需留意報價/運價週期反轉。")
    if has_ma60 and bias60 > 18.0:
        risks.append(f"股價高於季線 {bias60:+.1f}%，短線追高拉回風險較大。")
    if rsi14 >= 75.0:
        risks.append(f"RSI(14) 達 {rsi14:.1f} 過熱區，留意高檔震盪獲利了結賣壓。")
    if retail_pen < -0.15:
        risks.append("散戶融資或當沖籌碼偏熱，短線波動可能加劇。")
    if f_score < -0.5 and m_score > 0.5:
        risks.append("基本面偏貴、僅靠資金動能推升，建議嚴守停損紀律。")
    if has_ma60 and close < ma60:
        risks.append("目前股價位於季線下方，反轉確認前宜分批觀察。")

    # One-line thesis
    signal = str(row.get("action_signal", "中性觀察輪動"))
    thesis = (
        f"綜合評分 {comp:+.2f}（{signal}）｜基本面引力 {f_score:+.2f}、動能移轉 {m_score:+.2f}、"
        f"技術結構為「{ma_align}」，量比 {vol_ratio:.2f}×，MACD {macd_label}。"
    )

    return DecisionCard(
        ticker=ticker,
        name=name,
        thesis=thesis,
        ma_alignment=ma_align,
        bias_ma20_pct=bias20,
        bias_ma60_pct=bias60,
        rsi_14=rsi14,
        macd_signal_label=macd_label,
        vol_ratio_5_20=vol_ratio,
        support_60d=sup60,
        resistance_60d=res60,
        ref_stop_loss=ref_stop,
        checklist=checklist,
        risks=risks,
    )
