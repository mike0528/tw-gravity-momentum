"""Tests for P1 append-only hash-chained forward ledger and separate TW/US cutoffs."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tw_gm.db.repository import MarketRepository
from tw_gm.model.engine import GravityMomentumEngine
from tw_gm.model.momentum_field import align_macro_for_taiwan_close
from tw_gm.validation.ledger import (
    evaluate_forward_outcomes,
    record_forward_prediction,
    record_missed_forward_run,
    verify_forward_ledger_chain,
)

TAIPEI = ZoneInfo("Asia/Taipei")


def test_premarket_tw_and_us_separate_cutoffs(synthetic_market_data):
    """On premarket day T, TW uses <= T-1 while US includes morning close strictly < T."""
    macro = synthetic_market_data["macro"].copy()
    t_day = "2025-05-15"
    t_minus_1 = "2025-05-14"

    aligned = align_macro_for_taiwan_close(macro, as_of_date=t_minus_1, us_as_of_date=t_day)
    us_max = aligned[aligned["series_id"] == "^SOX"]["trade_date"].max()
    tw_max = aligned[aligned["series_id"] == "^TWII"]["trade_date"].max()

    # US morning close on T came from US session T-1 (2025-05-14 < 2025-05-15)
    assert us_max == t_minus_1
    # TW latest close is T-1 (2025-05-14 <= 2025-05-14)
    assert tw_max == t_minus_1


def test_premarket_ledger_append_only_idempotent_and_tamper_detection(tmp_path, app_cfg, synthetic_market_data):
    db_file = tmp_path / "fwd.sqlite"
    jsonl_file = tmp_path / "forward_ledger.jsonl"
    head_file = tmp_path / "daily_head.json"
    repo = MarketRepository(db_file)
    repo.upsert_dataframe("universe_stocks", synthetic_market_data["universe"], ["ticker"])
    repo.upsert_dataframe("daily_prices", synthetic_market_data["prices"], ["ticker", "trade_date"])
    repo.upsert_dataframe("macro_series", synthetic_market_data["macro"], ["series_id", "trade_date"])

    dates = synthetic_market_data["dates"]
    decision_day = dates[72]   # T
    tw_prev_day = dates[71]    # T-1

    out = GravityMomentumEngine(app_cfg).run_snapshot(
        synthetic_market_data["universe"],
        synthetic_market_data["prices"],
        synthetic_market_data["chips"],
        synthetic_market_data["revenues"],
        synthetic_market_data["financials"],
        synthetic_market_data["macro"],
        as_of_date=tw_prev_day,
        us_as_of_date=decision_day,
    )

    # Reject writes at or after 09:00 Asia/Taipei on decision_day
    late_dt = datetime.fromisoformat(f"{decision_day}T09:05:00+08:00")
    with pytest.raises(ValueError, match="09:00"):
        record_forward_prediction(
            repo, out, decision_date=decision_day, model_version="v2-baseline",
            recorded_at=late_dt, enforce_premarket=True,
            jsonl_path=jsonl_file, head_path=head_file,
        )

    # Accept premarket write before 09:00 Asia/Taipei (v4 default horizons: 20, 60, 252)
    early_dt = datetime.fromisoformat(f"{decision_day}T08:30:00+08:00")
    run_id, inserted, head = record_forward_prediction(
        repo, out, decision_date=decision_day, model_version="v2-baseline",
        horizons=(20, 60, 252),
        recorded_at=early_dt, enforce_premarket=True,
        jsonl_path=jsonl_file, head_path=head_file,
    )
    assert inserted == len(out.rankings) * 3
    assert head_file.is_file()
    head_data = json.loads(head_file.read_text(encoding="utf-8"))
    assert head_data["latest_entry_sha256"] == head
    assert head_data["model_version"] == "v2-baseline"
    assert head_data["data_version"].startswith("sqlite-")

    # Verify v4 module fields and score_h are NULL for v2-baseline (no fake conversion), while composite_score is populated
    fwd_df = repo.load_forward_ledger(as_of_date=decision_day)
    assert set(fwd_df["horizon_days"].unique()) == {20, 60, 252}
    for col in ["module_g", "module_f", "module_dp_a", "module_b", "module_t", "module_m", "module_e", "score_h"]:
        assert fwd_df[col].isna().all(), f"{col} should be NULL for v2-baseline"
    assert fwd_df["composite_score"].notna().all()
    assert "primary_twse_nonfin" in set(fwd_df["pool_tier"].unique())
    assert "primary_twse_fin" in set(fwd_df["pool_tier"].unique())

    # Unique key must not include data_version: changing data_sha256 on same (as_of_date, model_version, horizon, ticker) is blocked
    with pytest.raises(sqlite3.IntegrityError):
        with repo.connect() as conn:
            conn.execute(
                """
                INSERT INTO forward_ledger (
                    record_id, run_id, as_of_date, model_version, data_version, horizon_days,
                    record_type, recorded_at, ticker, pool_tier, code_sha256, data_sha256,
                    config_sha256, previous_sha256, entry_sha256
                ) VALUES (
                    'dup_rec', 'dup_run', ?, 'v2-baseline', 'sqlite-different', 20,
                    'decision', ?, '2330', 'primary_twse_nonfin', 'a', 'b', 'c', 'd', 'e'
                )
                """,
                (decision_day, early_dt.isoformat(timespec="seconds")),
            )

    # Rerun is idempotent: zero duplicates added
    _, inserted2, head2 = record_forward_prediction(
        repo, out, decision_date=decision_day, model_version="v2-baseline",
        horizons=(20, 60, 252),
        recorded_at=early_dt, enforce_premarket=True,
        jsonl_path=jsonl_file, head_path=head_file,
    )
    assert inserted2 == 0
    assert head2 == head

    # Verify both chains match
    check = verify_forward_ledger_chain(repo, jsonl_path=jsonl_file)
    assert check["chains_match"] is True
    assert check["sqlite_rows"] == inserted

    # SQLite triggers block UPDATE and DELETE on forward_ledger
    with pytest.raises(sqlite3.IntegrityError):
        with repo.connect() as conn:
            conn.execute("UPDATE forward_ledger SET score_h = 9.9")
    with pytest.raises(sqlite3.IntegrityError):
        with repo.connect() as conn:
            conn.execute("DELETE FROM forward_ledger")

    # Missed run entry appends cleanly on next day
    missed_day = dates[73]
    _, m_head = record_missed_forward_run(
        repo, decision_date=missed_day, reason="network_outage",
        recorded_at=datetime.fromisoformat(f"{missed_day}T10:00:00+08:00"),
        jsonl_path=jsonl_file, head_path=head_file,
    )
    assert m_head != head
    assert verify_forward_ledger_chain(repo, jsonl_path=jsonl_file)["chains_match"] is True

    # Evaluate outcomes uses T open -> T+h open (only 20D has enough future bars out of 95 total)
    appended = evaluate_forward_outcomes(repo)
    assert appended == len(out.rankings)

    # Tampering JSONL breaks hash verification
    tampered = jsonl_file.read_text(encoding="utf-8").replace("v2-baseline", "v2-tampered", 1)
    jsonl_file.write_text(tampered, encoding="utf-8")
    with pytest.raises(ValueError, match="雜湊"):
        verify_forward_ledger_chain(repo, jsonl_path=jsonl_file)
