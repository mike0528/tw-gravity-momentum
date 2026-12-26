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
    model_version TEXT NOT NULL DEFAULT 'legacy',
    is_forward_evidence INTEGER NOT NULL DEFAULT 0,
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

-- Append-only forward prediction ledger (v4 / P1; hash-chained & mirrored to JSONL)
CREATE TABLE IF NOT EXISTS forward_ledger (
    record_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    model_version TEXT NOT NULL,
    data_version TEXT NOT NULL,
    horizon_days INTEGER NOT NULL,
    record_type TEXT NOT NULL CHECK (record_type IN ('decision', 'missed')),
    recorded_at TEXT NOT NULL,
    ticker TEXT NOT NULL,
    pool_tier TEXT NOT NULL DEFAULT 'primary_twse_nonfin',
    sector_key TEXT NOT NULL DEFAULT '',
    regime_label TEXT NOT NULL DEFAULT '',
    regime_probs_json TEXT NOT NULL DEFAULT '{}',
    scenario_json TEXT NOT NULL DEFAULT '{}',
    tw_data_cutoff TEXT,
    us_data_cutoff TEXT,
    macro_data_cutoff TEXT,
    missing_flags_json TEXT NOT NULL DEFAULT '[]',
    code_sha256 TEXT NOT NULL,
    data_sha256 TEXT NOT NULL,
    config_sha256 TEXT NOT NULL,
    entry_basis TEXT NOT NULL DEFAULT 'decision_session_open',
    raw_close REAL,
    fair_value_mid REAL,
    module_g REAL,
    module_f REAL,
    module_dp_a REAL,
    module_b REAL,
    module_t REAL,
    module_m REAL,
    module_e REAL,
    score_h REAL,
    composite_score REAL,
    recommended_weight REAL,
    expected_direction INTEGER,
    factor_breakdown_json TEXT NOT NULL DEFAULT '{}',
    previous_sha256 TEXT NOT NULL,
    entry_sha256 TEXT NOT NULL,
    UNIQUE (as_of_date, model_version, horizon_days, ticker)
);
CREATE INDEX IF NOT EXISTS idx_fwd_ledger_date ON forward_ledger (as_of_date, model_version, horizon_days);

CREATE TABLE IF NOT EXISTS forward_ledger_outcomes (
    record_id TEXT NOT NULL,
    horizon_days INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('settled', 'unavailable')),
    missing_reason TEXT,
    entry_date TEXT,
    entry_open_price REAL,
    eval_date TEXT,
    eval_open_price REAL,
    actual_return REAL,
    benchmark_return REAL,
    excess_return REAL,
    direction_hit INTEGER,
    evaluated_at TEXT NOT NULL,
    previous_sha256 TEXT NOT NULL,
    entry_sha256 TEXT NOT NULL,
    PRIMARY KEY (record_id, horizon_days),
    FOREIGN KEY (record_id) REFERENCES forward_ledger(record_id) ON DELETE RESTRICT
);

CREATE TRIGGER IF NOT EXISTS trg_fwd_ledger_no_update
BEFORE UPDATE ON forward_ledger
BEGIN
    SELECT RAISE(ABORT, 'forward_ledger is append-only: UPDATE forbidden');
END;

CREATE TRIGGER IF NOT EXISTS trg_fwd_ledger_no_delete
BEFORE DELETE ON forward_ledger
BEGIN
    SELECT RAISE(ABORT, 'forward_ledger is append-only: DELETE forbidden');
END;

CREATE TRIGGER IF NOT EXISTS trg_fwd_outcomes_no_update
BEFORE UPDATE ON forward_ledger_outcomes
BEGIN
    SELECT RAISE(ABORT, 'forward_ledger_outcomes is append-only: UPDATE forbidden');
END;

CREATE TRIGGER IF NOT EXISTS trg_fwd_outcomes_no_delete
BEFORE DELETE ON forward_ledger_outcomes
BEGIN
    SELECT RAISE(ABORT, 'forward_ledger_outcomes is append-only: DELETE forbidden');
END;

-- P2: price observations (raw / adjusted kept separate, with source, version and fetch time).
-- Legacy daily_prices is left untouched and is NOT copied or reclassified into this table.
CREATE TABLE IF NOT EXISTS price_observations (
    ticker TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    field TEXT NOT NULL CHECK (field IN ('open','high','low','close')),
    basis TEXT NOT NULL CHECK (basis IN ('raw','adjusted')),
    value REAL,
    source TEXT NOT NULL,
    source_field TEXT NOT NULL DEFAULT '',
    data_version TEXT NOT NULL,
    adjustment_method TEXT NOT NULL DEFAULT 'unknown',
    available_at TEXT,
    fetched_at TEXT NOT NULL,
    quality_flags_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (ticker, trade_date, field, basis, source, data_version)
);
CREATE INDEX IF NOT EXISTS idx_price_obs_date ON price_observations (trade_date);
CREATE INDEX IF NOT EXISTS idx_price_obs_source ON price_observations (source, data_version);

-- P2: benchmark series (e.g. TAIEX_TOTAL_RETURN = 發行量加權股價報酬指數, total return).
-- ^TWII (price index, ex-dividend) must never be stored under the total-return series id.
CREATE TABLE IF NOT EXISTS benchmark_series (
    series_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    value REAL,
    source TEXT NOT NULL,
    data_version TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    quality_flags_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (series_id, trade_date, source, data_version)
);
CREATE INDEX IF NOT EXISTS idx_benchmark_series_date ON benchmark_series (trade_date);
