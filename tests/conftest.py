"""Shared synthetic market fixtures for deterministic unit tests."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tw_gm.config import AppConfig, load_config


@pytest.fixture
def app_cfg() -> AppConfig:
    return load_config()


@pytest.fixture
def synthetic_market_data():
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2025-01-02", periods=95).strftime("%Y-%m-%d").tolist()

    tickers = [
        ("2330", "台積電", "semiconductor"),
        ("2454", "聯發科", "semiconductor"),
        ("2382", "廣達", "ai_server_hardware"),
        ("3017", "奇鋐", "ai_server_hardware"),
        ("2881", "富邦金", "financials"),
        ("2886", "兆豐金", "financials"),
        ("2603", "長榮", "shipping_cyclical"),
        ("1519", "華城", "heavy_electric_green"),
        ("2412", "中華電", "telecom_domestic_bio"),
    ]

    universe_df = pd.DataFrame(
        [
            {
                "ticker": t,
                "name": nm,
                "market": "TWSE",
                "sector_key": sec,
                "is_core_pool": 1,
                "is_watchlist": 1 if t in {"2330", "2881"} else 0,
                "is_attention": 0,
                "updated_at": "2025-05-15T00:00:00",
            }
            for t, nm, sec in tickers
        ]
    )

    # Macro series
    macro_rows = []
    sox = 4800.0
    nvda = 120.0
    ixic = 18000.0
    twii = 22000.0
    fx = 31.8
    for d in dates:
        sox *= 1.0 + rng.normal(0.001, 0.015)
        nvda *= 1.0 + rng.normal(0.0015, 0.02)
        ixic *= 1.0 + rng.normal(0.0008, 0.01)
        twii *= 1.0 + rng.normal(0.0005, 0.009)
        fx *= 1.0 + rng.normal(-0.0002, 0.002)
        macro_rows.extend(
            [
                {"series_id": "^SOX", "trade_date": d, "value": sox},
                {"series_id": "NVDA", "trade_date": d, "value": nvda},
                {"series_id": "^IXIC", "trade_date": d, "value": ixic},
                {"series_id": "^GSPC", "trade_date": d, "value": 5800.0},
                {"series_id": "^VIX", "trade_date": d, "value": 16.5},
                {"series_id": "^TNX", "trade_date": d, "value": 0.041},
                {"series_id": "TSM", "trade_date": d, "value": 185.0},
                {"series_id": "TWD=X", "trade_date": d, "value": fx},
                {"series_id": "^TWII", "trade_date": d, "value": twii},
                {"series_id": "TW_NDC_SCORE", "trade_date": d, "value": 31.0},
                {"series_id": "TW_M1B_YOY", "trade_date": d, "value": 5.2},
                {"series_id": "TW_M2_YOY", "trade_date": d, "value": 5.0},
                {"series_id": "TW_POLICY_RATE", "trade_date": d, "value": 2.0},
            ]
        )
    macro_df = pd.DataFrame(macro_rows)

    price_rows = []
    chip_rows = []
    for idx, (t, _, sec) in enumerate(tickers):
        p = 100.0 + idx * 50.0
        for d in dates:
            drift = 0.0015 if sec in {"semiconductor", "ai_server_hardware"} else 0.0003
            p *= 1.0 + rng.normal(drift, 0.015)
            vol = float(rng.integers(5_000_000, 25_000_000))
            price_rows.append(
                {
                    "ticker": t,
                    "trade_date": d,
                    "open": p * 0.995,
                    "high": p * 1.01,
                    "low": p * 0.99,
                    "close": p,
                    "volume": vol,
                    "turnover_twd": vol * p,
                    "pe_ratio": 14.0 + idx * 2.0,
                    "pb_ratio": 1.8 + idx * 0.4,
                    "dividend_yield": 3.5,
                }
            )
            chip_rows.append(
                {
                    "ticker": t,
                    "trade_date": d,
                    "foreign_net": float(rng.normal(200_000 if sec == "semiconductor" else -50_000, 300_000)),
                    "trust_net": float(rng.normal(120_000 if sec == "financials" else 20_000, 100_000)),
                    "dealer_net": float(rng.normal(0, 50_000)),
                    "margin_balance": 10000.0,
                    "margin_change": float(rng.normal(50.0, 80.0)),
                    "short_balance": 500.0,
                    "day_trade_ratio": 48.0 if t == "2603" else 28.0,
                    "gov_bank_est_net": 0.0,
                }
            )

    rev_rows = []
    fin_rows = []
    for idx, (t, _, _) in enumerate(tickers):
        for m, pub in [("2025-01", "2025-02-10"), ("2025-02", "2025-03-10"), ("2025-03", "2025-04-10"), ("2025-04", "2025-05-10")]:
            rev_rows.append(
                {
                    "ticker": t,
                    "rev_month": m,
                    "publish_date": pub,
                    "revenue": 1e9 * (1 + 0.1 * idx),
                    "yoy_pct": 25.0 - idx * 3.0,
                    "mom_pct": 4.0,
                }
            )
        fin_rows.append(
            {
                "ticker": t,
                "fiscal_quarter": "2024Q4",
                "publish_date": "2025-04-01",
                "eps": 8.0 + idx,
                "bvps": 60.0 + idx * 15.0,
                "gross_margin": 0.45 - idx * 0.02,
                "op_margin": 0.30 - idx * 0.02,
                "net_margin": 0.25 - idx * 0.015,
                "roe": 0.06,
                "asset_turnover": 0.85,
                "equity_multiplier": 1.6,
                "fcf_per_share": 6.0,
                "debt_ratio": 0.35,
            }
        )

    return {
        "dates": dates,
        "universe": universe_df,
        "prices": pd.DataFrame(price_rows),
        "chips": pd.DataFrame(chip_rows),
        "revenues": pd.DataFrame(rev_rows),
        "financials": pd.DataFrame(fin_rows),
        "macro": macro_df,
    }
