"""Tests for Point-in-Time alignment to prevent look-ahead bias."""

from __future__ import annotations

import pandas as pd

from tw_gm.backtest.pit_aligner import (
    date_to_fiscal_quarter,
    filter_pit_latest,
    infer_financial_publish_date,
    infer_revenue_publish_date,
    trading_offset_date,
)


def test_revenue_and_financial_statutory_dates():
    assert infer_revenue_publish_date("2025-11") == "2025-12-10"
    assert infer_revenue_publish_date("2025-12") == "2026-01-10"

    assert infer_financial_publish_date("2025Q1") == "2025-05-16"
    assert infer_financial_publish_date("2025Q2") == "2025-08-15"
    assert infer_financial_publish_date("2025Q3") == "2025-11-15"
    assert infer_financial_publish_date("2025Q4") == "2026-04-01"
    assert date_to_fiscal_quarter("2025-09-30") == "2025Q3"


def test_filter_pit_latest_blocks_future_reports():
    df = pd.DataFrame(
        [
            {"ticker": "2330", "fiscal_quarter": "2024Q4", "publish_date": "2025-04-01", "eps": 10.0},
            {"ticker": "2330", "fiscal_quarter": "2025Q1", "publish_date": "2025-05-16", "eps": 14.0},
        ]
    )
    before_q1 = filter_pit_latest(df, as_of_date="2025-05-15", order_col="fiscal_quarter")
    assert len(before_q1) == 1
    assert before_q1.iloc[0]["fiscal_quarter"] == "2024Q4"

    on_q1 = filter_pit_latest(df, as_of_date="2025-05-16", order_col="fiscal_quarter")
    assert on_q1.iloc[0]["fiscal_quarter"] == "2025Q1"


def test_trading_offset_date():
    cal = ["2025-05-02", "2025-05-05", "2025-05-06", "2025-05-07"]
    assert trading_offset_date(cal, "2025-05-02", 2) == "2025-05-06"
    assert trading_offset_date(cal, "2025-05-02", 10) is None
