-- SQLite Schema for TW-Gravity-Momentum
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS universe_stocks (
    ticker TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    market TEXT NOT NULL DEFAULT 'TWSE',
    sector_key TEXT NOT NULL DEFAULT 'other',
    is_core_pool INTEGER NOT NULL DEFAULT 0,
    is_watchlist INTEGER NOT NULL DEFAULT 0,
    is_attention INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_prices (
    ticker TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL NOT NULL,
    volume REAL,
    turnover_twd REAL,
    pe_ratio REAL,
    pb_ratio REAL,
    dividend_yield REAL,
    PRIMARY KEY (ticker, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_prices_date ON daily_prices (trade_date);

CREATE TABLE IF NOT EXISTS daily_chips (
    ticker TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    foreign_net REAL DEFAULT 0.0,
    trust_net REAL DEFAULT 0.0,
    dealer_net REAL DEFAULT 0.0,
    margin_balance REAL,
    margin_change REAL DEFAULT 0.0,
    short_balance REAL,
    day_trade_ratio REAL,
    gov_bank_est_net REAL DEFAULT 0.0,
    PRIMARY KEY (ticker, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_chips_date ON daily_chips (trade_date);

CREATE TABLE IF NOT EXISTS monthly_revenues (
    ticker TEXT NOT NULL,
    rev_month TEXT NOT NULL,
    publish_date TEXT NOT NULL,
    revenue REAL NOT NULL,
    yoy_pct REAL,
    mom_pct REAL,
    PRIMARY KEY (ticker, rev_month)
);
CREATE INDEX IF NOT EXISTS idx_rev_pub ON monthly_revenues (ticker, publish_date);

CREATE TABLE IF NOT EXISTS quarterly_financials (
    ticker TEXT NOT NULL,
    fiscal_quarter TEXT NOT NULL,
    publish_date TEXT NOT NULL,
    eps REAL,
    bvps REAL,
    gross_margin REAL,
    op_margin REAL,
    net_margin REAL,
    roe REAL,
    asset_turnover REAL,
    equity_multiplier REAL,
    fcf_per_share REAL,
    debt_ratio REAL,
    PRIMARY KEY (ticker, fiscal_quarter)
);
CREATE INDEX IF NOT EXISTS idx_fin_pub ON quarterly_financials (ticker, publish_date);

CREATE TABLE IF NOT EXISTS macro_series (
    series_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    value REAL NOT NULL,
    PRIMARY KEY (series_id, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_macro_series ON macro_series (series_id, trade_date);

CREATE TABLE IF NOT EXISTS prediction_ledger (
    run_id TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    ticker TEXT NOT NULL,
    sector_key TEXT NOT NULL,
    regime_label TEXT NOT NULL,
    regime_probs_json TEXT NOT NULL,
    scenario_json TEXT NOT NULL,
    entry_price REAL NOT NULL,
    fair_value_mid REAL NOT NULL,
    fundamental_score REAL NOT NULL,
    momentum_score REAL NOT NULL,
    policy_guard_score REAL NOT NULL,
    composite_score REAL NOT NULL,
    recommended_weight REAL NOT NULL,
    expected_direction INTEGER NOT NULL,
    factor_breakdown_json TEXT NOT NULL,
    PRIMARY KEY (run_id, ticker)
);
CREATE INDEX IF NOT EXISTS idx_ledger_date ON prediction_ledger (as_of_date);

CREATE TABLE IF NOT EXISTS prediction_outcomes (
    run_id TEXT NOT NULL,
    ticker TEXT NOT NULL,
    horizon_days INTEGER NOT NULL,
    eval_date TEXT NOT NULL,
    actual_price REAL NOT NULL,
    actual_return REAL NOT NULL,
    benchmark_return REAL NOT NULL,
    excess_return REAL NOT NULL,
    direction_hit INTEGER NOT NULL,
    evaluated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, ticker, horizon_days),
    FOREIGN KEY (run_id, ticker) REFERENCES prediction_ledger(run_id, ticker) ON DELETE CASCADE
);
