"""Forward Prediction Ledger (v4 / P1: append-only, SHA-256 hash-chained, SQLite + JSONL).

Canonical JSON & hash-chain verification pattern adapted from:
  stock-research/src/stock_research/forward_ledger.py

v4 Specification alignment:
- Unique key: (as_of_date, model_version, data_version, horizon_days, ticker)
- Horizons: 20 (1M), 60 (1Q), 252 (LT >= 1Y; flagged limited sample until matured)
- Pool tiers: `primary_twse_nonfin` (round-1 validation pool) vs `observation_fin_or_tpex`
- Module fields: G (gravity), F (force), Dp_a (depth multiplier), B (damping),
  T (transfer), M (stock price trend), E (synthesized external force = B(a*F))
- Timing: recorded BEFORE 09:00 Asia/Taipei on trading day T
  - TW data cutoff <= T-1
  - US data cutoff < T (includes morning close before 09:00 on T)
  - Entry basis: `decision_session_open` (T open -> T+h open settlement)
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import asdict
from datetime import datetime, time
from pathlib import Path
from typing import Any, Iterable, Tuple
from zoneinfo import ZoneInfo

import pandas as pd

from tw_gm.backtest.pit_aligner import trading_offset_date
from tw_gm.config import PROJECT_ROOT
from tw_gm.db.repository import MarketRepository
from tw_gm.model.engine import EngineOutput

TAIPEI = ZoneInfo("Asia/Taipei")
TAIPEI_OPEN = time(9, 0)
GENESIS = "0" * 64
DEFAULT_MODEL_VERSION = "v2-baseline"
DEFAULT_HORIZONS = (20, 60, 252)
DEFAULT_JSONL_PATH = PROJECT_ROOT / "ledger" / "forward_ledger.jsonl"
DEFAULT_HEAD_PATH = PROJECT_ROOT / "ledger" / "daily_head.json"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")


def _entry_hash(payload: dict[str, Any], previous_sha256: str) -> str:
    return hashlib.sha256(_canonical({
        "payload": payload, "previous_sha256": previous_sha256,
    })).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_code_sha256() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, stderr=subprocess.DEVNULL, text=True
        ).strip()
        if out:
            return hashlib.sha256(out.encode("utf-8")).hexdigest()
    except Exception:
        pass
    h = hashlib.sha256()
    for p in sorted((PROJECT_ROOT / "src" / "tw_gm").rglob("*.py")):
        h.update(p.read_bytes())
    return h.hexdigest()


def compute_config_sha256() -> str:
    h = hashlib.sha256()
    for rel in ["config/default_config.yaml", "config/sector_mapping.yaml", "config/tw_macro_history.csv"]:
        p = PROJECT_ROOT / rel
        if p.is_file():
            h.update(rel.encode("utf-8"))
            h.update(p.read_bytes())
    return h.hexdigest()


def compute_data_sha256(repo: MarketRepository) -> str:
    if repo.db_path.is_file():
        return _sha256_file(repo.db_path)
    return GENESIS


def _pool_tier(market: str, sector_key: str) -> str:
    if str(market).upper() == "TWSE":
        return "primary_twse_fin" if str(sector_key) == "financials" else "primary_twse_nonfin"
    return "observation_tpex"


def _read_jsonl_chain(path: Path) -> Tuple[list[dict[str, Any]], str]:
    if not path.exists():
        return [], GENESIS
    content = path.read_text(encoding="utf-8")
    if not content:
        return [], GENESIS
    if not content.endswith("\n"):
        raise ValueError("JSONL 帳本結尾缺少換行，拒絕讀取不完整紀錄")
    payloads: list[dict[str, Any]] = []
    previous = GENESIS
    for idx, line in enumerate(content.splitlines(), 1):
        if not line.strip():
            raise ValueError(f"JSONL 帳本第 {idx} 行為空")
        entry = json.loads(line)
        if set(entry) != {"payload", "previous_sha256", "entry_sha256"}:
            raise ValueError(f"JSONL 帳本第 {idx} 行結構無效")
        if entry["previous_sha256"] != previous:
            raise ValueError(f"JSONL 帳本第 {idx} 行雜湊鏈中斷")
        if entry["entry_sha256"] != _entry_hash(entry["payload"], previous):
            raise ValueError(f"JSONL 帳本第 {idx} 行內容與雜湊不符")
        payloads.append(entry["payload"])
        previous = entry["entry_sha256"]
    return payloads, previous


def _append_jsonl_entry(path: Path, payload: dict[str, Any], previous: str, entry_sha256: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"payload": payload, "previous_sha256": previous, "entry_sha256": entry_sha256}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(_canonical(entry).decode("utf-8") + "\n")


def _write_daily_head(
    head_path: Path,
    as_of_date: str,
    model_version: str,
    data_version: str,
    latest_sha256: str,
    total_entries: int,
    recorded_at: str,
    record_type: str,
) -> None:
    head_path.parent.mkdir(parents=True, exist_ok=True)
    head_obj = {
        "as_of_date": as_of_date,
        "model_version": model_version,
        "data_version": data_version,
        "record_type": record_type,
        "latest_entry_sha256": latest_sha256,
        "total_entries": total_entries,
        "updated_at": recorded_at,
    }
    head_path.write_text(
        json.dumps(head_obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _taipei_now_iso(now_dt: datetime | None = None) -> tuple[datetime, str]:
    dt = (now_dt or datetime.now(TAIPEI)).astimezone(TAIPEI)
    return dt, dt.isoformat(timespec="seconds")


def verify_forward_ledger_chain(
    repo: MarketRepository,
    jsonl_path: Path = DEFAULT_JSONL_PATH,
) -> dict[str, Any]:
    with repo.connect() as conn:
        rows = conn.execute(
            "SELECT record_id, previous_sha256, entry_sha256 FROM forward_ledger ORDER BY rowid ASC"
        ).fetchall()
    prev = GENESIS
    for idx, r in enumerate(rows, 1):
        if r["previous_sha256"] != prev:
            raise ValueError(f"SQLite forward_ledger 第 {idx} 筆雜湊鏈中斷 ({r['record_id']})")
        prev = r["entry_sha256"]

    jsonl_payloads, jsonl_head = _read_jsonl_chain(jsonl_path)
    return {
        "sqlite_rows": len(rows),
        "sqlite_head_sha256": prev,
        "jsonl_rows": len(jsonl_payloads),
        "jsonl_head_sha256": jsonl_head,
        "chains_match": (len(rows) == len(jsonl_payloads) and prev == jsonl_head),
    }


def record_forward_prediction(
    repo: MarketRepository,
    output: EngineOutput,
    decision_date: str,
    model_version: str = DEFAULT_MODEL_VERSION,
    horizons: Iterable[int] = DEFAULT_HORIZONS,
    top_n_to_log: int | None = None,
    recorded_at: datetime | None = None,
    enforce_premarket: bool = True,
    jsonl_path: Path = DEFAULT_JSONL_PATH,
    head_path: Path = DEFAULT_HEAD_PATH,
) -> Tuple[str, int, str]:
    """Append v4-aligned premarket decision rows for (T, model_version, data_version, horizon, ticker)."""
    if output.rankings.empty:
        return "", 0, GENESIS

    dt_tpe, now_iso = _taipei_now_iso(recorded_at)
    if enforce_premarket and dt_tpe.date().isoformat() == decision_date and dt_tpe.time() >= TAIPEI_OPEN:
        raise ValueError(
            f"盤前帳本必須在台北時間 09:00 前寫入（目前 {now_iso}）；請改用 record_missed_forward_run() 記錄漏跑。"
        )

    code_sha = compute_code_sha256()
    cfg_sha = compute_config_sha256()
    data_sha = compute_data_sha256(repo)
    data_version = f"sqlite-{data_sha[:12]}"

    # Idempotency check across (decision_date, model_version)
    existing = repo.load_forward_ledger(as_of_date=decision_date, model_version=model_version)
    if not existing.empty:
        with repo.connect() as conn:
            last = conn.execute("SELECT entry_sha256 FROM forward_ledger ORDER BY rowid DESC LIMIT 1").fetchone()
            head = last["entry_sha256"] if last else GENESIS
        return str(existing.iloc[0]["run_id"]), 0, head

    jsonl_payloads, prev_sha = _read_jsonl_chain(jsonl_path)
    with repo.connect() as conn:
        last_db = conn.execute("SELECT entry_sha256 FROM forward_ledger ORDER BY rowid DESC LIMIT 1").fetchone()
        db_prev = last_db["entry_sha256"] if last_db else GENESIS
    if db_prev != prev_sha:
        raise ValueError(f"SQLite 與 JSONL 雜湊鏈頭不一致 (db={db_prev[:12]} vs jsonl={prev_sha[:12]})")

    df = output.rankings
    subset = df.head(top_n_to_log) if top_n_to_log is not None else df
    run_id = f"{decision_date}_{model_version}_{code_sha[:8]}"
    probs_json = json.dumps(output.regime.probabilities, ensure_ascii=False, sort_keys=True)
    scen_json = json.dumps(asdict(output.scenario), ensure_ascii=False, sort_keys=True)
    missing_flags = list(output.missing_flags)
    if model_version == "v2-baseline":
        # v2-baseline only produces single composite_score; v4 module/horizon columns stay NULL
        for flag in ["v2_baseline_single_score_only", "v4_modules_not_populated"]:
            if flag not in missing_flags:
                missing_flags.append(flag)
    missing_json = json.dumps(missing_flags, ensure_ascii=False)

    insert_sql = """
    INSERT INTO forward_ledger (
        record_id, run_id, as_of_date, model_version, data_version, horizon_days,
        record_type, recorded_at, ticker, pool_tier, sector_key, regime_label,
        regime_probs_json, scenario_json, tw_data_cutoff, us_data_cutoff,
        macro_data_cutoff, missing_flags_json, code_sha256, data_sha256,
        config_sha256, entry_basis, raw_close, fair_value_mid,
        module_g, module_f, module_dp_a, module_b, module_t, module_m, module_e,
        score_h, composite_score, recommended_weight, expected_direction, factor_breakdown_json,
        previous_sha256, entry_sha256
    ) VALUES (
        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
    )
    """

    inserted = 0
    with repo.connect() as conn:
        for r in subset.itertuples(index=False):
            ticker = str(r.ticker)
            market = str(getattr(r, "market", "TWSE"))
            sec = str(r.sector_key)
            tier = _pool_tier(market, sec)

            comp_score = round(float(r.composite_score), 6)
            # For v2-baseline, leave v4 module_g..module_e and score_h as None (do NOT convert)
            mod_g = mod_f = mod_dp_a = mod_b = mod_t = mod_m = mod_e = score_val = None

            breakdown = {
                "v2_fundamental_score": round(float(r.fundamental_score), 6),
                "v2_momentum_score": round(float(r.momentum_score), 6),
                "v2_us_fx_score": round(float(r.us_fx_score), 6),
                "v2_chip_flow_score": round(float(r.chip_flow_score), 6),
                "v2_sector_flux_score": round(float(r.sector_flux_score), 6),
                "v2_retail_penalty": round(float(r.retail_penalty), 6),
                "v2_policy_guard_score": round(float(r.policy_guard_score), 6),
                "v2_scenario_adj": round(float(r.scenario_adj), 6),
                "valuation_gap_pct": round(float(r.valuation_gap_pct), 4),
                "is_baseline_evidence_only": (model_version == "v2-baseline"),
            }
            bd_json = json.dumps(breakdown, ensure_ascii=False, sort_keys=True)

            for h in horizons:
                h_int = int(h)
                record_id = f"{decision_date}:{model_version}:{h_int}:{ticker}"
                payload = {
                    "record_id": record_id,
                    "run_id": run_id,
                    "as_of_date": decision_date,
                    "model_version": model_version,
                    "data_version": data_version,
                    "horizon_days": h_int,
                    "record_type": "decision",
                    "recorded_at": now_iso,
                    "ticker": ticker,
                    "pool_tier": tier,
                    "sector_key": sec,
                    "regime_label": output.regime.dominant_label,
                    "regime_probs_json": probs_json,
                    "scenario_json": scen_json,
                    "tw_data_cutoff": output.tw_data_cutoff,
                    "us_data_cutoff": output.us_data_cutoff,
                    "macro_data_cutoff": output.macro_data_cutoff,
                    "missing_flags_json": missing_json,
                    "code_sha256": code_sha,
                    "data_sha256": data_sha,
                    "config_sha256": cfg_sha,
                    "entry_basis": "decision_session_open",
                    "raw_close": round(float(r.close), 6),
                    "fair_value_mid": round(float(r.fair_value_mid), 6),
                    "module_g": mod_g,
                    "module_f": mod_f,
                    "module_dp_a": mod_dp_a,
                    "module_b": mod_b,
                    "module_t": mod_t,
                    "module_m": mod_m,
                    "module_e": mod_e,
                    "score_h": score_val,
                    "composite_score": comp_score,
                    "recommended_weight": round(float(r.recommended_weight), 6),
                    "expected_direction": int(r.expected_direction),
                    "factor_breakdown_json": bd_json,
                }
                entry_sha = _entry_hash(payload, prev_sha)
                conn.execute(
                    insert_sql,
                    (
                        record_id, run_id, decision_date, model_version, data_version, h_int,
                        "decision", now_iso, ticker, tier, sec, payload["regime_label"],
                        probs_json, scen_json, payload["tw_data_cutoff"], payload["us_data_cutoff"],
                        payload["macro_data_cutoff"], missing_json, code_sha, data_sha,
                        cfg_sha, "decision_session_open", payload["raw_close"], payload["fair_value_mid"],
                        mod_g, mod_f, mod_dp_a, mod_b, mod_t, mod_m, mod_e,
                        score_val, comp_score, payload["recommended_weight"], payload["expected_direction"], bd_json,
                        prev_sha, entry_sha,
                    ),
                )
                _append_jsonl_entry(jsonl_path, payload, prev_sha, entry_sha)
                prev_sha = entry_sha
                inserted += 1

    _write_daily_head(
        head_path, decision_date, model_version, data_version,
        prev_sha, len(jsonl_payloads) + inserted, now_iso, "decision",
    )
    return run_id, inserted, prev_sha


def record_missed_forward_run(
    repo: MarketRepository,
    decision_date: str,
    reason: str,
    model_version: str = DEFAULT_MODEL_VERSION,
    recorded_at: datetime | None = None,
    jsonl_path: Path = DEFAULT_JSONL_PATH,
    head_path: Path = DEFAULT_HEAD_PATH,
) -> Tuple[str, str]:
    existing = repo.load_forward_ledger(as_of_date=decision_date, model_version=model_version)
    if not existing.empty:
        with repo.connect() as conn:
            last = conn.execute("SELECT entry_sha256 FROM forward_ledger ORDER BY rowid DESC LIMIT 1").fetchone()
            return str(existing.iloc[0]["run_id"]), (last["entry_sha256"] if last else GENESIS)

    jsonl_payloads, prev_sha = _read_jsonl_chain(jsonl_path)
    _, now_iso = _taipei_now_iso(recorded_at)
    code_sha = compute_code_sha256()
    cfg_sha = compute_config_sha256()
    data_sha = compute_data_sha256(repo)
    data_version = f"sqlite-{data_sha[:12]}"
    run_id = f"{decision_date}_{model_version}_missed"
    record_id = f"{decision_date}:{model_version}:0:__MISSED__"
    missing_json = json.dumps([f"missed_run:{reason}"], ensure_ascii=False)

    payload = {
        "record_id": record_id,
        "run_id": run_id,
        "as_of_date": decision_date,
        "model_version": model_version,
        "data_version": data_version,
        "horizon_days": 0,
        "record_type": "missed",
        "recorded_at": now_iso,
        "ticker": "__MISSED__",
        "pool_tier": "",
        "sector_key": "",
        "regime_label": "",
        "regime_probs_json": "{}",
        "scenario_json": "{}",
        "tw_data_cutoff": None,
        "us_data_cutoff": None,
        "macro_data_cutoff": None,
        "missing_flags_json": missing_json,
        "code_sha256": code_sha,
        "data_sha256": data_sha,
        "config_sha256": cfg_sha,
        "entry_basis": "decision_session_open",
        "raw_close": None,
        "fair_value_mid": None,
        "module_g": None,
        "module_f": None,
        "module_dp_a": None,
        "module_b": None,
        "module_t": None,
        "module_m": None,
        "module_e": None,
        "score_h": None,
        "composite_score": None,
        "recommended_weight": None,
        "expected_direction": None,
        "factor_breakdown_json": "{}",
    }
    entry_sha = _entry_hash(payload, prev_sha)
    with repo.connect() as conn:
        conn.execute(
            """
            INSERT INTO forward_ledger (
                record_id, run_id, as_of_date, model_version, data_version, horizon_days,
                record_type, recorded_at, ticker, pool_tier, sector_key, regime_label,
                regime_probs_json, scenario_json, tw_data_cutoff, us_data_cutoff,
                macro_data_cutoff, missing_flags_json, code_sha256, data_sha256,
                config_sha256, entry_basis, raw_close, fair_value_mid,
                module_g, module_f, module_dp_a, module_b, module_t, module_m, module_e,
                score_h, composite_score, recommended_weight, expected_direction, factor_breakdown_json,
                previous_sha256, entry_sha256
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                record_id, run_id, decision_date, model_version, data_version, 0,
                "missed", now_iso, "__MISSED__", "", "", "", "{}", "{}",
                None, None, None, missing_json, code_sha, data_sha, cfg_sha,
                "decision_session_open", None, None, None, None, None, None, None, None, None,
                None, None, None, None, "{}", prev_sha, entry_sha,
            ),
        )
    _append_jsonl_entry(jsonl_path, payload, prev_sha, entry_sha)
    _write_daily_head(
        head_path, decision_date, model_version, data_version,
        entry_sha, len(jsonl_payloads) + 1, now_iso, "missed",
    )
    return run_id, entry_sha


def evaluate_forward_outcomes(repo: MarketRepository) -> int:
    """Append terminal outcomes for forward_ledger rows using T open -> T+h open timing."""
    fwd = repo.load_forward_ledger()
    if fwd.empty:
        return 0
    fwd = fwd[fwd["record_type"] == "decision"]
    if fwd.empty:
        return 0

    existing = repo.load_forward_outcomes()
    done_keys = set(zip(existing["record_id"], existing["horizon_days"])) if not existing.empty else set()

    min_date = str(fwd["as_of_date"].min())
    prices = repo.load_prices(start_date=min_date)
    if prices.empty:
        return 0

    open_piv = prices.pivot_table(index="trade_date", columns="ticker", values="open").sort_index()
    calendar = list(open_piv.index)

    macro = repo.load_macro(series_ids=["0050.TW", "^TWII"], start_date=min_date)
    bench_map: dict[str, float] = {}
    if not macro.empty:
        for sym in ["0050.TW", "^TWII"]:
            sub = macro[macro["series_id"] == sym].sort_values("trade_date")
            if not sub.empty:
                bench_map = sub.set_index("trade_date")["value"].reindex(calendar).ffill().dropna().to_dict()
                if bench_map:
                    break

    with repo.connect() as conn:
        last = conn.execute("SELECT entry_sha256 FROM forward_ledger_outcomes ORDER BY rowid DESC LIMIT 1").fetchone()
        prev_sha = last["entry_sha256"] if last else GENESIS

    _, now_iso = _taipei_now_iso()
    appended = 0
    with repo.connect() as conn:
        for r in fwd.itertuples(index=False):
            rec_id = str(r.record_id)
            t = str(r.ticker)
            d0 = str(r.as_of_date)
            h = int(r.horizon_days)
            if (rec_id, h) in done_keys:
                continue
            if d0 not in open_piv.index or t not in open_piv.columns:
                continue
            eval_dt = trading_offset_date(calendar, d0, h)
            if not eval_dt:
                continue

            entry_open = open_piv.loc[d0, t]
            eval_open = open_piv.loc[eval_dt, t]
            status = "settled"
            missing_reason = None
            act_ret = bench_ret = excess = None
            hit = None

            if pd.isna(entry_open) or float(entry_open) <= 0:
                status = "unavailable"
                missing_reason = "missing_entry_open"
            elif pd.isna(eval_open) or float(eval_open) <= 0:
                status = "unavailable"
                missing_reason = "missing_eval_open"
            elif d0 not in bench_map or eval_dt not in bench_map or bench_map[d0] <= 0:
                status = "unavailable"
                missing_reason = "missing_benchmark"
            else:
                act_ret = float(eval_open) / float(entry_open) - 1.0
                bench_ret = float(bench_map[eval_dt]) / float(bench_map[d0]) - 1.0
                excess = act_ret - bench_ret
                exp_dir = int(r.expected_direction or 0)
                if exp_dir > 0:
                    hit = 1 if excess > 0 else 0
                elif exp_dir < 0:
                    hit = 1 if excess < 0 else 0
                else:
                    hit = 1 if abs(excess) < 0.03 else 0

            payload = {
                "record_id": rec_id,
                "horizon_days": h,
                "status": status,
                "missing_reason": missing_reason,
                "entry_date": d0,
                "entry_open_price": None if pd.isna(entry_open) else float(entry_open),
                "eval_date": eval_dt,
                "eval_open_price": None if pd.isna(eval_open) else float(eval_open),
                "actual_return": act_ret,
                "benchmark_return": bench_ret,
                "excess_return": excess,
                "direction_hit": hit,
                "evaluated_at": now_iso,
            }
            entry_sha = _entry_hash(payload, prev_sha)
            conn.execute(
                """
                INSERT INTO forward_ledger_outcomes (
                    record_id, horizon_days, status, missing_reason,
                    entry_date, entry_open_price, eval_date, eval_open_price,
                    actual_return, benchmark_return, excess_return, direction_hit,
                    evaluated_at, previous_sha256, entry_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec_id, h, status, missing_reason,
                    d0, payload["entry_open_price"], eval_dt, payload["eval_open_price"],
                    act_ret, bench_ret, excess, hit, now_iso, prev_sha, entry_sha,
                ),
            )
            prev_sha = entry_sha
            appended += 1
    return appended


# ---------------- Legacy helpers kept intact for backward compatibility ----------------

def record_live_prediction(
    repo: MarketRepository,
    output: EngineOutput,
    top_n_to_log: int = 30,
) -> Tuple[str, int]:
    """Legacy snapshot logger (writes to prediction_ledger marked model_version='legacy')."""
    if output.rankings.empty:
        return "", 0
    import uuid

    df = output.rankings
    top_part = df.head(top_n_to_log)
    watch_part = df[df["is_watchlist"] == 1]
    tail_part = df.tail(5)
    subset = pd.concat([top_part, watch_part, tail_part], ignore_index=True).drop_duplicates("ticker")

    run_id = f"{output.as_of_date}_{uuid.uuid4().hex[:8]}"
    now_str = datetime.now(TAIPEI).isoformat(timespec="seconds")
    probs_json = json.dumps(output.regime.probabilities, ensure_ascii=False)
    scen_json = json.dumps(asdict(output.scenario), ensure_ascii=False)

    rows = []
    for r in subset.itertuples(index=False):
        breakdown = {
            "fundamental_score": round(float(r.fundamental_score), 4),
            "momentum_score": round(float(r.momentum_score), 4),
            "us_fx_score": round(float(r.us_fx_score), 4),
            "chip_flow_score": round(float(r.chip_flow_score), 4),
            "sector_flux_score": round(float(r.sector_flux_score), 4),
            "retail_penalty": round(float(r.retail_penalty), 4),
            "policy_guard_score": round(float(r.policy_guard_score), 4),
            "scenario_adj": round(float(r.scenario_adj), 4),
            "valuation_gap_pct": round(float(r.valuation_gap_pct), 2),
        }
        rows.append(
            {
                "run_id": run_id,
                "as_of_date": output.as_of_date,
                "created_at": now_str,
                "ticker": str(r.ticker),
                "sector_key": str(r.sector_key),
                "regime_label": output.regime.dominant_label,
                "regime_probs_json": probs_json,
                "scenario_json": scen_json,
                "entry_price": float(r.close),
                "fair_value_mid": float(r.fair_value_mid),
                "fundamental_score": float(r.fundamental_score),
                "momentum_score": float(r.momentum_score),
                "policy_guard_score": float(r.policy_guard_score),
                "composite_score": float(r.composite_score),
                "recommended_weight": float(r.recommended_weight),
                "expected_direction": int(r.expected_direction),
                "factor_breakdown_json": json.dumps(breakdown, ensure_ascii=False),
                "model_version": "legacy",
                "is_forward_evidence": 0,
            }
        )

    inserted = repo.upsert_dataframe("prediction_ledger", pd.DataFrame(rows), ["run_id", "ticker"])
    return run_id, inserted


def evaluate_pending_predictions(
    repo: MarketRepository,
    horizons: Iterable[int] = (5, 20, 60),
) -> int:
    fwd_cnt = evaluate_forward_outcomes(repo)
    ledger = repo.load_ledger()
    if ledger.empty:
        return fwd_cnt

    existing_outcomes = repo.load_outcomes()
    done_keys = set()
    if not existing_outcomes.empty:
        done_keys = set(
            zip(existing_outcomes["run_id"], existing_outcomes["ticker"], existing_outcomes["horizon_days"])
        )

    prices = repo.load_prices(start_date=ledger["as_of_date"].min())
    if prices.empty:
        return fwd_cnt
    p_pivot = prices.pivot_table(index="trade_date", columns="ticker", values="close").sort_index()
    calendar = list(p_pivot.index)

    macro = repo.load_macro(series_ids=["^TWII", "0050.TW"], start_date=ledger["as_of_date"].min())
    bench_map: dict[str, float] = {}
    if not macro.empty:
        for sym in ["^TWII", "0050.TW"]:
            sub = macro[macro["series_id"] == sym].sort_values("trade_date")
            if not sub.empty:
                bench_map = sub.set_index("trade_date")["value"].reindex(calendar).ffill().dropna().to_dict()
                if bench_map:
                    break

    now_str = datetime.now(TAIPEI).isoformat(timespec="seconds")
    new_outcomes = []
    for r in ledger.itertuples(index=False):
        t = str(r.ticker)
        d0 = str(r.as_of_date)
        entry_p = float(r.entry_price)
        if entry_p <= 0 or t not in p_pivot.columns:
            continue
        for h in horizons:
            key = (str(r.run_id), t, int(h))
            if key in done_keys:
                continue
            eval_dt = trading_offset_date(calendar, d0, int(h))
            if not eval_dt:
                continue
            actual_p = p_pivot.loc[eval_dt, t] if eval_dt in p_pivot.index else None
            if actual_p is None or pd.isna(actual_p) or float(actual_p) <= 0:
                continue
            act_ret = float(actual_p) / entry_p - 1.0
            if d0 in bench_map and eval_dt in bench_map and bench_map[d0] > 0:
                bench_ret = bench_map[eval_dt] / bench_map[d0] - 1.0
            else:
                continue
            excess = act_ret - bench_ret
            exp_dir = int(r.expected_direction)
            if exp_dir > 0:
                hit = 1 if excess > 0 else 0
            elif exp_dir < 0:
                hit = 1 if excess < 0 else 0
            else:
                hit = 1 if abs(excess) < 0.03 else 0
            new_outcomes.append(
                {
                    "run_id": str(r.run_id),
                    "ticker": t,
                    "horizon_days": int(h),
                    "eval_date": eval_dt,
                    "actual_price": float(actual_p),
                    "actual_return": act_ret,
                    "benchmark_return": bench_ret,
                    "excess_return": excess,
                    "direction_hit": hit,
                    "evaluated_at": now_str,
                }
            )

    if not new_outcomes:
        return fwd_cnt
    return fwd_cnt + repo.upsert_dataframe(
        "prediction_outcomes",
        pd.DataFrame(new_outcomes),
        ["run_id", "ticker", "horizon_days"],
    )
