"""Tests for scripts/audit_p1_observation.py (read-only P1 observation audit).

All fixtures are synthetic SQLite databases and synthetic JSONL / head files
under ``tmp_path``; tests never read the legacy workspace, ``.env``, the
canonical ``data/`` / ``ledger/`` files or the network.

The synthetic database is built from the real ``src/tw_gm/db/schema.sql`` (so
the tests exercise the same ``forward_ledger`` / ``forward_ledger_outcomes`` /
``daily_prices`` layout as production); a couple of negative cases use a
minimal ``forward_ledger``-only table without the UNIQUE constraint so that
duplicate keys can be constructed at all.

Note on synthetic ``missed`` rows
---------------------------------
``tw_gm.validation.ledger.record_missed_forward_run`` writes
``composite_score = None`` for a ``v2-baseline`` missed row.
``scripts/verify_forward_ledger_export.py`` distinguishes ``record_type`` for
``v2-baseline``: ``decision`` requires a finite numeric ``composite_score``,
while ``missed`` requires ``composite_score`` to be null (a non-null value is
reported as ``v2_baseline_missed_composite_score_nonnull``). The fixtures use
the real-writer format (``composite_score = None`` for missed rows); the
behaviour is pinned by
``test_real_writer_missed_row_with_null_composite_score_passes_verifier`` and
``test_missed_row_with_nonnull_composite_score_fails_verifier``
(``TASK-20261227-008``).
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "audit_p1_observation.py"
VERIFIER = REPO_ROOT / "scripts" / "verify_forward_ledger_export.py"
SCHEMA = REPO_ROOT / "src" / "tw_gm" / "db" / "schema.sql"
GENESIS = "0" * 64
TAIPEI_OFFSET = timedelta(hours=8)
FIVE_DAYS = ("2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18")

REQUIRED_REPORT_KEYS = {
    "tool",
    "checked_at",
    "status",
    "target_days",
    "observed_days",
    "streak_days",
    "decision_days",
    "missed_days",
    "decision_rows",
    "missed_rows",
    "ledger_dates",
    "decision_dates",
    "missed_dates",
    "mixed_dates",
    "missing_trading_days",
    "calendar_start",
    "calendar_end",
    "data_latest_trade_date",
    "calendar_source",
    "integrity_check",
    "sqlite_rows",
    "jsonl_rows",
    "sqlite_head_sha256",
    "jsonl_chain_head_sha256",
    "sqlite_chain_ok",
    "verify_ok",
    "chains_match",
    "duplicate_key_count",
    "outcomes_rows",
    "outcomes_by_status",
    "notes",
    "errors",
}

MINIMAL_LEDGER_SCHEMA = """
CREATE TABLE forward_ledger (
    record_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    model_version TEXT NOT NULL,
    data_version TEXT NOT NULL,
    horizon_days INTEGER NOT NULL,
    record_type TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    ticker TEXT NOT NULL,
    code_sha256 TEXT NOT NULL,
    data_sha256 TEXT NOT NULL,
    config_sha256 TEXT NOT NULL,
    previous_sha256 TEXT NOT NULL,
    entry_sha256 TEXT NOT NULL
);
"""


# ---------------------------------------------------------------------------
# Synthetic ledger helpers (same entry/hash rules as the verifier fixtures)
# ---------------------------------------------------------------------------


def _canonical_entry_hash(payload: dict, previous_sha256: str) -> str:
    blob = json.dumps(
        {"payload": payload, "previous_sha256": previous_sha256},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _make_payload(
    *,
    as_of_date: str = "2026-12-22",
    model_version: str = "v2-baseline",
    horizon_days: int = 20,
    ticker: str = "2330",
    record_type: str = "decision",
    recorded_at: str = "2026-12-22T08:04:58+08:00",
    tw_data_cutoff: str | None = "2026-12-21",
    us_data_cutoff: str | None = "2026-12-21",
    data_version: str = "sqlite-0123456789ab",
    composite_score: object = 0.512345,
    **overrides: object,
) -> dict:
    payload: dict = {
        "record_id": f"{as_of_date}:{model_version}:{horizon_days}:{ticker}",
        "run_id": f"{as_of_date}_{model_version}_deadbeef",
        "as_of_date": as_of_date,
        "model_version": model_version,
        "data_version": data_version,
        "data_sha256": "a" * 64,
        "horizon_days": horizon_days,
        "record_type": record_type,
        "recorded_at": recorded_at,
        "ticker": ticker,
        "tw_data_cutoff": tw_data_cutoff,
        "us_data_cutoff": us_data_cutoff,
        "module_g": None,
        "module_f": None,
        "module_dp_a": None,
        "module_b": None,
        "module_t": None,
        "module_m": None,
        "module_e": None,
        "score_h": None,
        "composite_score": composite_score,
    }
    payload.update(overrides)
    return payload


def _prev_day(as_of_date: str) -> str:
    return (date.fromisoformat(as_of_date) - timedelta(days=1)).isoformat()


def _decision_payload(
    as_of_date: str,
    *,
    ticker: str = "2330",
    horizon_days: int = 20,
    model_version: str = "v2-baseline",
) -> dict:
    cutoff = _prev_day(as_of_date)
    return _make_payload(
        as_of_date=as_of_date,
        model_version=model_version,
        horizon_days=horizon_days,
        ticker=ticker,
        record_type="decision",
        recorded_at=f"{as_of_date}T08:00:00+08:00",
        tw_data_cutoff=cutoff,
        us_data_cutoff=cutoff,
        composite_score=0.512345,
    )


def _missed_payload(
    as_of_date: str,
    *,
    model_version: str = "v2-baseline",
    composite_score: object = None,
) -> dict:
    """Missed payload in the real writer format (composite_score=None)."""
    return _make_payload(
        as_of_date=as_of_date,
        model_version=model_version,
        horizon_days=0,
        ticker="__MISSED__",
        record_type="missed",
        recorded_at=f"{as_of_date}T10:15:00+08:00",
        tw_data_cutoff=None,
        us_data_cutoff=None,
        composite_score=composite_score,
    )


def _five_day_payloads() -> list[dict]:
    """Five consecutive trading days: decision / decision / missed / decision / missed."""
    return [
        _decision_payload("2026-12-14", ticker="2330"),
        _decision_payload("2026-12-14", ticker="2317"),
        _decision_payload("2026-12-15"),
        _missed_payload("2026-12-16"),
        _decision_payload("2026-12-17"),
        _missed_payload("2026-12-18"),
    ]


def _build_entries(payloads: list[dict], previous_sha256: str = GENESIS) -> list[dict]:
    prev = previous_sha256
    entries: list[dict] = []
    for payload in payloads:
        sha = _canonical_entry_hash(payload, prev)
        entries.append({"payload": payload, "previous_sha256": prev, "entry_sha256": sha})
        prev = sha
    return entries


def _make_head(entries: list[dict], **overrides: object) -> dict:
    last = entries[-1]["payload"]
    head = {
        "as_of_date": last["as_of_date"],
        "model_version": last["model_version"],
        "data_version": last["data_version"],
        "record_type": last["record_type"],
        "latest_entry_sha256": entries[-1]["entry_sha256"],
        "total_entries": len(entries),
        "updated_at": last["recorded_at"],
    }
    head.update(overrides)
    return head


def _write_jsonl(path: Path, entries: list[dict]) -> None:
    lines = [
        json.dumps(entry, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for entry in entries
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_head(path: Path, head: object) -> None:
    path.write_text(
        json.dumps(head, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Synthetic database helpers
# ---------------------------------------------------------------------------

_LEDGER_INSERT = (
    "INSERT INTO forward_ledger ("
    "record_id, run_id, as_of_date, model_version, data_version, horizon_days, "
    "record_type, recorded_at, ticker, code_sha256, data_sha256, config_sha256, "
    "previous_sha256, entry_sha256"
    ") VALUES ("
    ":record_id, :run_id, :as_of_date, :model_version, :data_version, "
    ":horizon_days, :record_type, :recorded_at, :ticker, :code_sha256, "
    ":data_sha256, :config_sha256, :previous_sha256, :entry_sha256)"
)


def _ledger_row(entry: dict) -> dict:
    payload = entry["payload"]
    return {
        "record_id": payload["record_id"],
        "run_id": payload["run_id"],
        "as_of_date": payload["as_of_date"],
        "model_version": payload["model_version"],
        "data_version": payload["data_version"],
        "horizon_days": payload["horizon_days"],
        "record_type": payload["record_type"],
        "recorded_at": payload["recorded_at"],
        "ticker": payload["ticker"],
        "code_sha256": "c" * 64,
        "data_sha256": payload["data_sha256"],
        "config_sha256": "d" * 64,
        "previous_sha256": entry["previous_sha256"],
        "entry_sha256": entry["entry_sha256"],
    }


def _make_db(
    path: Path,
    *,
    entries: list[dict],
    trade_dates: tuple[str, ...] | list[str] = (),
    outcomes: list[tuple] | None = None,
    schema_sql: str | None = None,
    row_transform=None,
) -> Path:
    """Create a synthetic database (real schema unless ``schema_sql`` is given)."""
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            schema_sql if schema_sql is not None else SCHEMA.read_text(encoding="utf-8")
        )
        if trade_dates:
            conn.executemany(
                "INSERT INTO daily_prices (ticker, trade_date, close, volume) VALUES (?, ?, ?, ?)",
                [("2330", d, 1000.0, 30000.0) for d in trade_dates],
            )
        for idx, entry in enumerate(entries, 1):
            row = _ledger_row(entry)
            if row_transform is not None:
                row = row_transform(idx, row)
            if row is None:
                continue
            conn.execute(_LEDGER_INSERT, row)
        for outcome in outcomes or []:
            conn.execute(
                "INSERT INTO forward_ledger_outcomes ("
                "record_id, horizon_days, status, missing_reason, evaluated_at, "
                "previous_sha256, entry_sha256"
                ") VALUES (?, ?, ?, ?, '2026-12-23T08:00:00+08:00', ?, ?)",
                (
                    outcome[0],
                    outcome[1],
                    outcome[2],
                    None if outcome[2] == "settled" else "not_settled",
                    GENESIS,
                    "b" * 64,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return path


# ---------------------------------------------------------------------------
# Case / CLI helpers
# ---------------------------------------------------------------------------


def _setup_case(
    tmp_path: Path,
    *,
    payloads: list[dict] | None = None,
    entries: list[dict] | None = None,
    db_entries: list[dict] | None = None,
    trade_dates: tuple[str, ...] | list[str] = FIVE_DAYS,
    head: dict | None = None,
    db_kwargs: dict | None = None,
    write_jsonl: bool = True,
    write_head: bool = True,
    db_name: str = "tw_gm.sqlite",
) -> dict:
    if entries is None:
        entries = _build_entries(payloads if payloads is not None else _five_day_payloads())
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    ledger_dir = tmp_path / "ledger"
    ledger_dir.mkdir(parents=True, exist_ok=True)
    db = data_dir / db_name
    jsonl = ledger_dir / "forward_ledger.jsonl"
    head_path = ledger_dir / "daily_head.json"
    if write_jsonl:
        _write_jsonl(jsonl, entries)
    if write_head:
        _write_head(head_path, head if head is not None else _make_head(entries))
    kwargs = dict(db_kwargs or {})
    kwargs.setdefault("trade_dates", trade_dates)
    _make_db(db, entries=db_entries if db_entries is not None else entries, **kwargs)
    return {
        "entries": entries,
        "db": db,
        "data_dir": data_dir,
        "jsonl": jsonl,
        "head": head_path,
        "ledger_dir": ledger_dir,
    }


def _cli_args(
    case: dict,
    *,
    db: Path | str | None = None,
    ledger_jsonl: Path | str | None = None,
    ledger_head: Path | str | None = None,
    model_version: str | None = None,
    target_days: int | str | None = None,
    report_out: Path | None = None,
) -> list[str]:
    args = [
        "--db", str(db if db is not None else case["db"]),
        "--ledger-jsonl", str(ledger_jsonl if ledger_jsonl is not None else case["jsonl"]),
        "--ledger-head", str(ledger_head if ledger_head is not None else case["head"]),
    ]
    if model_version is not None:
        args += ["--model-version", model_version]
    if target_days is not None:
        args += ["--target-days", str(target_days)]
    if report_out is not None:
        args += ["--report-out", str(report_out)]
    return args


def _run_cli_raw(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPT), *args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", cwd=cwd)


def _run_cli(case: dict, **overrides: object) -> subprocess.CompletedProcess:
    return _run_cli_raw(_cli_args(case, **overrides))


def _report(proc: subprocess.CompletedProcess) -> dict:
    return json.loads(proc.stdout)


def _errors_starting(report: dict, prefix: str) -> list[str]:
    return [e for e in report["errors"] if e.startswith(prefix)]


def _notes_starting(report: dict, prefix: str) -> list[str]:
    return [n for n in report["notes"] if n.startswith(prefix)]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _dir_names(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(p.name for p in directory.iterdir())


def _sidecars(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(
        p.name
        for p in directory.iterdir()
        if p.name.endswith(("-wal", "-shm", "-journal"))
    )


def _load_script_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("audit_p1_observation", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Positive / contract tests (AC-1, AC-2)
# ---------------------------------------------------------------------------


def test_complete_with_five_consecutive_days_including_missed(tmp_path):
    case = _setup_case(tmp_path)
    report_out = tmp_path / "out" / "p1_observation_report.json"

    proc = _run_cli(case, report_out=report_out)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "COMPLETE"
    assert report["tool"] == "audit_p1_observation"
    assert report["errors"] == []
    assert report["integrity_check"] == "ok"
    assert report["sqlite_rows"] == 6
    assert report["jsonl_rows"] == 6
    assert report["sqlite_chain_ok"] is True
    assert report["verify_ok"] is True
    assert report["verify_errors"] == []
    assert report["chains_match"] is True
    assert report["sqlite_head_sha256"] == case["entries"][-1]["entry_sha256"]
    assert report["jsonl_chain_head_sha256"] == case["entries"][-1]["entry_sha256"]
    assert report["duplicate_key_count"] == 0
    assert report["duplicate_keys"] == []
    assert report["outcomes_rows"] == 0
    assert report["outcomes_by_status"] == {"settled": 0, "unavailable": 0}
    assert report["target_days"] == 5
    # observation statistics (AC-2: missed counts as an observed day)
    assert report["observed_days"] == 5
    assert report["streak_days"] == 5
    assert report["decision_days"] == 3
    assert report["missed_days"] == 2
    assert report["decision_rows"] == 4
    assert report["missed_rows"] == 2
    assert report["model_version_rows"] == 6
    assert report["ledger_dates"] == list(FIVE_DAYS)
    assert report["decision_dates"] == ["2026-12-14", "2026-12-15", "2026-12-17"]
    assert report["missed_dates"] == ["2026-12-16", "2026-12-18"]
    assert report["mixed_dates"] == []
    assert report["decision_rows_by_date"] == {
        "2026-12-14": 2,
        "2026-12-15": 1,
        "2026-12-17": 1,
    }
    assert report["missed_rows_by_date"] == {"2026-12-16": 1, "2026-12-18": 1}
    assert report["calendar_source"] == "daily_prices"
    assert report["calendar_start"] == "2026-12-14"
    assert report["calendar_end"] == "2026-12-18"
    assert report["data_latest_trade_date"] == "2026-12-18"
    assert report["trading_dates_in_range"] == list(FIVE_DAYS)
    assert report["missing_trading_days"] == []
    assert _notes_starting(report, "observation_complete:")
    assert not _notes_starting(report, "observation_incomplete:")
    # AC-2: stdout and --report-out must be identical.
    assert report_out.read_text(encoding="utf-8") == proc.stdout
    # checked_at carries +08:00.
    checked_at = datetime.fromisoformat(report["checked_at"])
    assert checked_at.utcoffset() == TAIPEI_OFFSET


def test_incomplete_when_fewer_than_target_days(tmp_path):
    payloads = [
        _decision_payload("2026-12-14"),
        _decision_payload("2026-12-15"),
        _decision_payload("2026-12-16"),
    ]
    case = _setup_case(
        tmp_path,
        payloads=payloads,
        trade_dates=("2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"),
    )

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "INCOMPLETE"
    assert report["errors"] == []
    assert report["chains_match"] is True
    assert report["observed_days"] == 3
    assert report["streak_days"] == 3
    assert report["decision_days"] == 3
    assert report["missed_days"] == 0
    assert report["missing_trading_days"] == ["2026-12-17"]
    assert report["calendar_start"] == "2026-12-14"
    assert report["calendar_end"] == "2026-12-17"
    assert report["data_latest_trade_date"] == "2026-12-17"
    assert _notes_starting(report, "observation_incomplete:")
    assert _notes_starting(report, "calendar_limit:")


def test_five_consecutive_missed_days_complete(tmp_path):
    payloads = [_missed_payload(d) for d in FIVE_DAYS]
    case = _setup_case(tmp_path, payloads=payloads)

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "COMPLETE"
    assert report["streak_days"] == 5
    assert report["observed_days"] == 5
    assert report["decision_days"] == 0
    assert report["missed_days"] == 5
    assert report["decision_rows"] == 0
    assert report["missed_rows"] == 5
    assert report["decision_dates"] == []
    assert report["missed_dates"] == list(FIVE_DAYS)
    assert report["errors"] == []


def test_target_days_parameter_changes_status(tmp_path):
    payloads = [_decision_payload(d) for d in FIVE_DAYS[:3]]
    case = _setup_case(
        tmp_path,
        payloads=payloads,
        trade_dates=("2026-12-14", "2026-12-15", "2026-12-16"),
    )

    proc3 = _run_cli(case, target_days=3)
    proc4 = _run_cli(case, target_days=4)

    assert proc3.returncode == 0
    report3 = _report(proc3)
    assert report3["target_days"] == 3
    assert report3["streak_days"] == 3
    assert report3["status"] == "COMPLETE"
    assert proc4.returncode == 0
    report4 = _report(proc4)
    assert report4["target_days"] == 4
    assert report4["streak_days"] == 3
    assert report4["status"] == "INCOMPLETE"


def test_report_contains_all_required_fields(tmp_path):
    case = _setup_case(tmp_path)
    report_out = tmp_path / "report.json"

    proc = _run_cli(case, report_out=report_out)
    report = _report(proc)

    assert REQUIRED_REPORT_KEYS <= set(report)
    assert report_out.read_text(encoding="utf-8") == proc.stdout
    assert report["calendar_source"] == "daily_prices"
    assert report["target_days"] == 5
    assert isinstance(report["notes"], list)
    assert isinstance(report["errors"], list)
    assert report["status"] in ("COMPLETE", "INCOMPLETE", "FAIL")
    checked_at = datetime.fromisoformat(report["checked_at"])
    assert checked_at.utcoffset() == TAIPEI_OFFSET


def test_default_paths_are_relative_to_cwd(tmp_path):
    _setup_case(tmp_path)

    proc = _run_cli_raw([], cwd=tmp_path)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "COMPLETE"
    assert report["db"] == "data/tw_gm.sqlite"
    assert report["ledger_jsonl"] == "ledger/forward_ledger.jsonl"
    assert report["ledger_head"] == "ledger/daily_head.json"
    assert report["model_version"] == "v2-baseline"
    assert report["target_days"] == 5


def test_model_version_filter_applies_to_observation_stats(tmp_path):
    payloads = [_decision_payload("2026-12-14")] + [
        _decision_payload(d, model_version="other-model") for d in FIVE_DAYS
    ]
    case = _setup_case(tmp_path, payloads=payloads)

    proc_default = _run_cli(case)
    proc_other = _run_cli(case, model_version="other-model")

    assert proc_default.returncode == 0, proc_default.stdout
    default_report = _report(proc_default)
    assert default_report["status"] == "INCOMPLETE"
    assert default_report["sqlite_rows"] == 6
    assert default_report["jsonl_rows"] == 6
    assert default_report["chains_match"] is True
    assert default_report["observed_days"] == 1
    assert default_report["streak_days"] == 1
    assert default_report["decision_dates"] == ["2026-12-14"]
    assert default_report["model_version_rows"] == 1
    assert default_report["missing_trading_days"] == list(FIVE_DAYS[1:])

    assert proc_other.returncode == 0, proc_other.stdout
    other_report = _report(proc_other)
    assert other_report["status"] == "COMPLETE"
    assert other_report["observed_days"] == 5
    assert other_report["streak_days"] == 5
    assert other_report["decision_dates"] == list(FIVE_DAYS)
    assert other_report["model_version_rows"] == 5
    assert other_report["sqlite_rows"] == 6
    assert other_report["chains_match"] is True


def test_outcomes_counts_total_and_by_status(tmp_path):
    entries = _build_entries(_five_day_payloads())
    first_id = entries[0]["payload"]["record_id"]
    second_id = entries[1]["payload"]["record_id"]
    case = _setup_case(
        tmp_path,
        entries=entries,
        db_kwargs={
            "outcomes": [
                (first_id, 20, "settled"),
                (first_id, 60, "unavailable"),
                (second_id, 20, "settled"),
            ]
        },
    )

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "COMPLETE"
    assert report["outcomes_rows"] == 3
    assert report["outcomes_by_status"] == {"settled": 2, "unavailable": 1}


def test_script_uses_only_stdlib_imports():
    source = SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])
    assert imported, "expected at least one import"
    assert imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)
    for forbidden in ("urllib.request", "http.client", "socket", "requests", "dotenv"):
        assert forbidden not in imported


def test_script_reuses_existing_verifier_and_never_writes_sql():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "verify_forward_ledger_export.py" in source
    assert "mode=ro&immutable=1" in source
    assert "immutable=1" in source
    assert VERIFIER.is_file()
    for pattern in (
        r"\bINSERT\s+INTO\b",
        r"\bUPDATE\s+forward_ledger\b",
        r"\bDELETE\s+FROM\b",
        r"\bDROP\s+TABLE\b",
        r"\bALTER\s+TABLE\b",
        r"\bCREATE\s+TABLE\b",
        r"\bREPLACE\s+INTO\b",
        r"\bATTACH\b",
        r"\bVACUUM\b",
        r"\bbackup\s*\(",
    ):
        assert not re.search(pattern, source, flags=re.IGNORECASE), pattern


def test_readonly_audit_leaves_inputs_untouched_and_creates_no_sidecars(tmp_path):
    case = _setup_case(tmp_path)
    assert _sidecars(case["data_dir"]) == []
    db_sha = _sha256(case["db"])
    jsonl_sha = _sha256(case["jsonl"])
    head_sha = _sha256(case["head"])
    data_names = _dir_names(case["data_dir"])
    ledger_names = _dir_names(case["ledger_dir"])
    report_out = tmp_path / "out" / "report.json"

    proc = _run_cli(case, report_out=report_out)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _sha256(case["db"]) == db_sha
    assert _sha256(case["jsonl"]) == jsonl_sha
    assert _sha256(case["head"]) == head_sha
    assert _dir_names(case["data_dir"]) == data_names == ["tw_gm.sqlite"]
    assert _dir_names(case["ledger_dir"]) == ledger_names == [
        "daily_head.json",
        "forward_ledger.jsonl",
    ]
    assert _sidecars(case["data_dir"]) == []
    assert _sidecars(case["ledger_dir"]) == []
    assert report_out.is_file()


def test_wal_mode_database_audit_creates_no_sidecars(tmp_path):
    case = _setup_case(tmp_path)
    # The real schema.sql sets journal_mode = WAL; the header flag persists even
    # though the cleanly closed DB has no -wal / -shm files.
    header = case["db"].read_bytes()[:20]
    assert header[18] == 2 and header[19] == 2
    assert _sidecars(case["data_dir"]) == []
    db_sha = _sha256(case["db"])
    data_names = _dir_names(case["data_dir"])

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "COMPLETE"
    assert report["integrity_check"] == "ok"
    assert _sidecars(case["data_dir"]) == []
    assert _dir_names(case["data_dir"]) == data_names
    assert _sha256(case["db"]) == db_sha
    assert not _notes_starting(report, "wal_present:")


def test_report_out_write_failure_returns_nonzero(tmp_path):
    case = _setup_case(tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")

    proc = _run_cli(case, report_out=blocker / "report.json")

    assert proc.returncode == 1
    assert "failed to write --report-out" in proc.stderr
    report = _report(proc)
    assert report["status"] == "COMPLETE"


# ---------------------------------------------------------------------------
# Negative / boundary tests (AC-3)
# ---------------------------------------------------------------------------


def test_sqlite_chain_break_fails(tmp_path):
    entries = _build_entries(_five_day_payloads())

    def tamper(idx: int, row: dict) -> dict:
        if idx == 2:
            row["previous_sha256"] = "f" * 64
        return row

    case = _setup_case(tmp_path, entries=entries, db_kwargs={"row_transform": tamper})

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["sqlite_chain_ok"] is False
    assert report["verify_ok"] is True  # the JSONL itself is valid
    assert report["chains_match"] is False
    assert report["sqlite_rows"] == 6
    assert report["jsonl_rows"] == 6
    assert _errors_starting(report, "sqlite_chain_break: row 2")
    assert not _errors_starting(report, "sqlite_chain_break: row 3")
    assert not _errors_starting(report, "verification_failed:")


def test_sqlite_row_count_differs_from_jsonl_fails(tmp_path):
    entries = _build_entries(_five_day_payloads())

    def drop_last(idx: int, row: dict) -> dict | None:
        return None if idx == 6 else row

    case = _setup_case(tmp_path, entries=entries, db_kwargs={"row_transform": drop_last})

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["verify_ok"] is True
    assert report["sqlite_chain_ok"] is True
    assert report["sqlite_rows"] == 5
    assert report["jsonl_rows"] == 6
    assert report["chains_match"] is False
    assert _errors_starting(report, "ledger_mismatch: sqlite_rows=5 jsonl_rows=6")
    assert report["streak_days"] == 4  # statistics reflect the DB rows only


def test_jsonl_head_mismatch_fails(tmp_path):
    entries = _build_entries(_five_day_payloads())
    case = _setup_case(
        tmp_path, entries=entries, head=_make_head(entries, total_entries=len(entries) + 1)
    )

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["verify_ok"] is False
    assert report["sqlite_chain_ok"] is True
    assert report["chains_match"] is False
    assert _errors_starting(report, "verification_failed:")
    assert any(
        e.startswith("verification_error: head_mismatch_total_entries")
        for e in report["errors"]
    )


def test_sqlite_head_differs_from_jsonl_fails(tmp_path):
    jsonl_entries = _build_entries(_five_day_payloads())
    db_payloads = _five_day_payloads()
    db_payloads[0]["composite_score"] = 0.999999
    db_entries = _build_entries(db_payloads)
    assert db_entries[-1]["entry_sha256"] != jsonl_entries[-1]["entry_sha256"]

    # Same row count, both chains internally valid, but different chain heads.
    case = _setup_case(tmp_path, entries=jsonl_entries, db_entries=db_entries)

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["verify_ok"] is True
    assert report["sqlite_chain_ok"] is True
    assert report["sqlite_rows"] == report["jsonl_rows"] == 6
    assert report["sqlite_head_sha256"] == db_entries[-1]["entry_sha256"]
    assert report["jsonl_chain_head_sha256"] == jsonl_entries[-1]["entry_sha256"]
    assert report["chains_match"] is False
    assert _errors_starting(report, "ledger_mismatch: sqlite_head_sha256=")


def test_duplicate_unique_key_fails(tmp_path):
    first = _decision_payload("2026-12-14", ticker="2330", horizon_days=20)
    duplicate = _decision_payload("2026-12-14", ticker="2330", horizon_days=20)
    duplicate["record_id"] = "2026-12-14:v2-baseline:20:2330-dup"
    duplicate["recorded_at"] = "2026-12-14T08:01:00+08:00"
    entries = _build_entries([first, duplicate])
    case = _setup_case(
        tmp_path,
        entries=entries,
        trade_dates=(),
        db_kwargs={"schema_sql": MINIMAL_LEDGER_SCHEMA},
    )

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["sqlite_chain_ok"] is True
    assert report["duplicate_key_count"] == 1
    assert report["duplicate_keys"] == [
        {
            "as_of_date": "2026-12-14",
            "model_version": "v2-baseline",
            "horizon_days": 20,
            "ticker": "2330",
            "count": 2,
        }
    ]
    assert _errors_starting(report, "duplicate_unique_key:")
    # The existing verifier also reports the duplicate in the JSONL.
    assert report["verify_ok"] is False
    assert _errors_starting(report, "verification_failed:")


def test_duplicate_keys_of_other_model_version_not_counted(tmp_path):
    first = _decision_payload("2026-12-14", model_version="other-model")
    duplicate = _decision_payload("2026-12-14", model_version="other-model")
    duplicate["record_id"] = "2026-12-14:other-model:20:2330-dup"
    duplicate["recorded_at"] = "2026-12-14T08:01:00+08:00"
    entries = _build_entries([first, duplicate])
    case = _setup_case(
        tmp_path,
        entries=entries,
        trade_dates=(),
        db_kwargs={"schema_sql": MINIMAL_LEDGER_SCHEMA},
    )

    proc = _run_cli(case, model_version="v2-baseline")

    report = _report(proc)
    assert report["duplicate_key_count"] == 0
    assert report["duplicate_keys"] == []
    assert not _errors_starting(report, "duplicate_unique_key:")


def test_same_date_with_decision_and_missed_fails(tmp_path):
    payloads = [
        _decision_payload("2026-12-14"),
        _missed_payload("2026-12-14"),
        _decision_payload("2026-12-15"),
    ]
    case = _setup_case(
        tmp_path, payloads=payloads, trade_dates=("2026-12-14", "2026-12-15")
    )

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["verify_ok"] is True
    assert report["sqlite_chain_ok"] is True
    assert report["chains_match"] is True  # chains are fine; the dates are not
    assert report["mixed_dates"] == ["2026-12-14"]
    assert report["decision_dates"] == ["2026-12-14", "2026-12-15"]
    assert report["missed_dates"] == ["2026-12-14"]
    assert report["observed_days"] == 2
    assert report["decision_days"] == 2
    assert report["missed_days"] == 1
    assert report["decision_rows"] == 2
    assert report["missed_rows"] == 1
    assert report["streak_days"] == 2
    assert _errors_starting(report, "mixed_record_types: date 2026-12-14")


def test_missing_db_file_fails(tmp_path):
    case = _setup_case(tmp_path)
    missing = tmp_path / "data" / "does_not_exist.sqlite"

    proc = _run_cli(case, db=missing)

    assert proc.returncode == 1
    report = _report(proc)
    assert REQUIRED_REPORT_KEYS <= set(report)
    assert report["status"] == "FAIL"
    assert report["integrity_check"] is None
    assert report["sqlite_rows"] is None
    assert report["sqlite_chain_ok"] is None
    assert report["verify_ok"] is True  # the export files are still valid
    assert report["jsonl_rows"] == 6
    assert report["chains_match"] is False
    assert _errors_starting(report, f"db_missing: database file not found: {missing}")
    assert not missing.exists()


def test_integrity_check_failure_fails(tmp_path):
    case = _setup_case(tmp_path)
    # Corrupt a leaf page that is not part of forward_ledger (an unrelated
    # table's autoindex) by writing an invalid b-tree page type byte, so the
    # database still opens and PRAGMA integrity_check reports errors instead
    # of 'ok'.
    conn = sqlite3.connect(case["db"])
    try:
        page = conn.execute(
            "SELECT pageno FROM dbstat WHERE name = 'sqlite_autoindex_universe_stocks_1' LIMIT 1"
        ).fetchone()[0]
    finally:
        conn.close()
    raw = bytearray(case["db"].read_bytes())
    page_size = int.from_bytes(raw[16:18], "big")
    raw[(page - 1) * page_size] = 0x07  # invalid b-tree page type
    case["db"].write_bytes(bytes(raw))
    db_sha = _sha256(case["db"])

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["integrity_check"] not in (None, "ok")
    assert _errors_starting(report, "integrity_check_failed:")
    assert report["sqlite_rows"] is None
    assert report["sqlite_chain_ok"] is None
    assert report["chains_match"] is False
    assert _sha256(case["db"]) == db_sha
    assert _sidecars(case["data_dir"]) == []


def test_corrupt_non_sqlite_database_file_fails(tmp_path):
    case = _setup_case(tmp_path)
    case["db"].write_text("this is not a sqlite database\n", encoding="utf-8")

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["integrity_check"] is None
    assert report["sqlite_rows"] is None
    assert _errors_starting(report, "db_open_failed:")
    assert case["db"].read_text(encoding="utf-8") == "this is not a sqlite database\n"


def test_database_without_forward_ledger_table_fails(tmp_path):
    case = _setup_case(tmp_path)
    conn = sqlite3.connect(case["db"])
    try:
        conn.execute("DROP TRIGGER trg_fwd_ledger_no_delete")
        conn.execute("DROP TABLE forward_ledger_outcomes")
        conn.execute("DROP TABLE forward_ledger")
        conn.commit()
    finally:
        conn.close()
    db_sha = _sha256(case["db"])

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["integrity_check"] == "ok"
    assert report["sqlite_rows"] is None
    assert report["sqlite_chain_ok"] is None
    assert report["chains_match"] is False
    assert _errors_starting(report, "forward_ledger_missing:")
    assert _sha256(case["db"]) == db_sha


def test_empty_ledger_is_incomplete(tmp_path):
    case = _setup_case(
        tmp_path,
        entries=[],
        write_jsonl=False,
        write_head=False,
        trade_dates=FIVE_DAYS,
    )

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "INCOMPLETE"
    assert report["errors"] == []
    assert report["empty_ledger"] is True
    assert report["integrity_check"] == "ok"
    assert report["sqlite_rows"] == 0
    assert report["jsonl_rows"] == 0
    assert report["sqlite_head_sha256"] is None
    assert report["jsonl_chain_head_sha256"] is None
    assert report["sqlite_chain_ok"] is True
    assert report["verify_ok"] is True
    assert report["chains_match"] is True
    assert report["duplicate_key_count"] == 0
    assert report["outcomes_rows"] == 0
    assert report["observed_days"] == 0
    assert report["streak_days"] == 0
    assert report["ledger_dates"] == []
    assert report["calendar_start"] is None
    assert report["calendar_end"] == "2026-12-18"
    assert report["data_latest_trade_date"] == "2026-12-18"
    assert report["missing_trading_days"] == []
    assert _notes_starting(report, "empty_ledger:")
    assert _notes_starting(report, "no_ledger_dates:")
    # Raw verifier errors are kept for transparency.
    assert any(e.startswith("jsonl_missing") for e in report["verify_errors"])
    assert any(e.startswith("head_missing") for e in report["verify_errors"])


def test_empty_ledger_with_empty_jsonl_file_and_empty_head_is_incomplete(tmp_path):
    case = _setup_case(
        tmp_path,
        entries=[],
        write_jsonl=False,
        write_head=False,
        trade_dates=FIVE_DAYS,
    )
    case["jsonl"].write_text("", encoding="utf-8")
    _write_head(case["head"], {"total_entries": 0, "latest_entry_sha256": None})

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "INCOMPLETE"
    assert report["errors"] == []
    assert report["empty_ledger"] is True
    assert report["verify_ok"] is True
    assert report["chains_match"] is True
    assert any(e.startswith("jsonl_empty") for e in report["verify_errors"])


def test_empty_ledger_with_inconsistent_head_fails(tmp_path):
    case = _setup_case(
        tmp_path,
        entries=[],
        write_jsonl=False,
        write_head=False,
        trade_dates=FIVE_DAYS,
    )
    _write_head(
        case["head"],
        {
            "as_of_date": "2026-12-18",
            "model_version": "v2-baseline",
            "data_version": "sqlite-0123456789ab",
            "record_type": "decision",
            "latest_entry_sha256": "a" * 64,
            "total_entries": 6,
            "updated_at": "2026-12-18T08:00:00+08:00",
        },
    )

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["empty_ledger"] is False
    assert report["verify_ok"] is False
    assert report["chains_match"] is False
    assert _errors_starting(report, "verification_failed:")
    assert any(e.startswith("verification_error: head_mismatch_") for e in report["errors"])


def test_no_rows_for_model_version_is_incomplete(tmp_path):
    payloads = [_decision_payload(d, model_version="other-model") for d in FIVE_DAYS]
    case = _setup_case(tmp_path, payloads=payloads)

    proc = _run_cli(case, model_version="v2-baseline")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "INCOMPLETE"
    assert report["errors"] == []
    assert report["empty_ledger"] is False
    assert report["verify_ok"] is True
    assert report["sqlite_rows"] == 5
    assert report["jsonl_rows"] == 5
    assert report["chains_match"] is True
    assert report["model_version_rows"] == 0
    assert report["observed_days"] == 0
    assert report["streak_days"] == 0
    assert report["ledger_dates"] == []
    assert report["decision_rows"] == 0
    assert report["missed_rows"] == 0
    assert report["calendar_start"] is None
    assert report["calendar_end"] == "2026-12-18"
    assert _notes_starting(report, "no_ledger_dates:")


def test_ledger_date_later_than_data_latest_gives_zero_streak(tmp_path):
    payloads = [_decision_payload("2026-12-23")]
    case = _setup_case(
        tmp_path,
        payloads=payloads,
        trade_dates=("2026-12-18", "2026-12-21", "2026-12-22"),
    )

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "INCOMPLETE"
    assert report["errors"] == []
    assert report["chains_match"] is True
    assert report["observed_days"] == 1
    assert report["streak_days"] == 0
    assert report["calendar_start"] == "2026-12-23"
    assert report["calendar_end"] == "2026-12-23"
    assert report["data_latest_trade_date"] == "2026-12-22"
    assert report["trading_dates_in_range"] == []
    assert report["missing_trading_days"] == []
    streak_notes = _notes_starting(report, "streak_zero:")
    assert streak_notes, report["notes"]
    assert any(
        "2026-12-23" in n and "2026-12-22" in n and "sync new data" in n
        for n in streak_notes
    )
    assert _notes_starting(report, "data_stale:")


def test_gap_breaks_streak_and_lists_missing_trading_days(tmp_path):
    payloads = [
        _decision_payload("2026-12-14"),
        _decision_payload("2026-12-15"),
        _decision_payload("2026-12-17"),
        _decision_payload("2026-12-18"),
    ]
    case = _setup_case(tmp_path, payloads=payloads)

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "INCOMPLETE"
    assert report["observed_days"] == 4
    assert report["streak_days"] == 2
    assert report["calendar_start"] == "2026-12-14"
    assert report["calendar_end"] == "2026-12-18"
    assert report["trading_dates_in_range"] == list(FIVE_DAYS)
    assert report["missing_trading_days"] == ["2026-12-16"]
    assert report["errors"] == []


def test_ledger_starting_mid_range_streak_counts_from_calendar_start(tmp_path):
    payloads = [
        _decision_payload("2026-12-16"),
        _missed_payload("2026-12-17"),
    ]
    case = _setup_case(tmp_path, payloads=payloads)

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "INCOMPLETE"
    assert report["calendar_start"] == "2026-12-16"
    assert report["calendar_end"] == "2026-12-18"
    assert report["trading_dates_in_range"] == ["2026-12-16", "2026-12-17", "2026-12-18"]
    assert report["streak_days"] == 2
    assert report["observed_days"] == 2
    assert report["decision_days"] == 1
    assert report["missed_days"] == 1
    assert report["missing_trading_days"] == ["2026-12-18"]


def test_missing_daily_prices_and_outcomes_tables_are_noted_not_failed(tmp_path):
    payloads = [_decision_payload("2026-12-14")]
    case = _setup_case(
        tmp_path,
        payloads=payloads,
        trade_dates=(),
        db_kwargs={"schema_sql": MINIMAL_LEDGER_SCHEMA},
    )

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "INCOMPLETE"
    assert report["errors"] == []
    assert report["chains_match"] is True
    assert report["calendar_source"] == "daily_prices"
    assert report["data_latest_trade_date"] is None
    assert report["calendar_start"] == "2026-12-14"
    assert report["calendar_end"] == "2026-12-14"
    assert report["trading_dates_in_range"] == []
    assert report["streak_days"] == 0
    assert report["outcomes_rows"] is None
    assert report["outcomes_by_status"] == {}
    assert _notes_starting(report, "calendar_missing:")
    assert _notes_starting(report, "outcomes_table_missing:")
    assert _notes_starting(report, "streak_zero:")


def test_non_empty_wal_sidecar_is_noted(tmp_path):
    case = _setup_case(tmp_path)
    wal = case["db"].with_name(case["db"].name + "-wal")
    wal.write_bytes(b"not a real wal but non-empty")
    wal_sha = _sha256(wal)

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "COMPLETE"
    assert _notes_starting(report, "wal_present:")
    assert _sha256(wal) == wal_sha
    assert wal.exists()


def test_real_writer_missed_row_with_null_composite_score_passes_verifier(tmp_path):
    """A real-writer-format missed row (composite_score=None) passes and counts.

    ``tw_gm.validation.ledger.record_missed_forward_run`` writes a v2-baseline
    missed payload with ``composite_score = None``. Since
    ``TASK-20261227-008`` the export verifier accepts that (the missed
    null-composite rule) so the audit counts the missed day in
    ``missed_days`` / ``observed_days`` / ``streak_days`` instead of failing.
    """
    payloads = [
        _decision_payload("2026-12-14"),
        _missed_payload("2026-12-15", composite_score=None),
    ]
    case = _setup_case(
        tmp_path,
        payloads=payloads,
        trade_dates=("2026-12-14", "2026-12-15"),
    )

    proc = _run_cli(case)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["status"] == "INCOMPLETE"  # 2 < target 5
    assert report["sqlite_chain_ok"] is True
    assert report["verify_ok"] is True
    assert report["verify_errors"] == []
    assert report["chains_match"] is True
    assert report["errors"] == []
    assert report["observed_days"] == 2
    assert report["streak_days"] == 2
    assert report["decision_days"] == 1
    assert report["missed_days"] == 1
    assert report["missed_dates"] == ["2026-12-15"]
    assert report["missed_rows"] == 1
    assert report["missing_trading_days"] == []


def test_missed_row_with_nonnull_composite_score_fails_verifier(tmp_path):
    """A missed row with a non-null composite_score is rejected -> FAIL."""
    payloads = [
        _decision_payload("2026-12-14"),
        _missed_payload("2026-12-15", composite_score=0.0),
    ]
    case = _setup_case(
        tmp_path,
        payloads=payloads,
        trade_dates=("2026-12-14", "2026-12-15"),
    )

    proc = _run_cli(case)

    assert proc.returncode == 1
    report = _report(proc)
    assert report["status"] == "FAIL"
    assert report["sqlite_chain_ok"] is True
    assert report["verify_ok"] is False
    assert report["chains_match"] is False
    assert _errors_starting(report, "verification_failed:")
    assert any(
        "v2_baseline_missed_composite_score_nonnull" in e for e in report["verify_errors"]
    )
    assert not any(
        "v2_baseline_composite_score_invalid" in e for e in report["verify_errors"]
    )


@pytest.mark.parametrize("value", ["0", "-1", "-5", "abc"])
def test_target_days_must_be_positive_integer(tmp_path, value):
    case = _setup_case(tmp_path)

    proc = _run_cli(case, target_days=value)

    assert proc.returncode == 2
    assert proc.stdout == ""
    assert "--target-days" in proc.stderr


def test_empty_model_version_is_rejected(tmp_path):
    case = _setup_case(tmp_path)

    proc = _run_cli(case, model_version="")

    assert proc.returncode == 2
    assert proc.stdout == ""
    assert "--model-version" in proc.stderr


def test_direct_api_matches_cli_report(tmp_path):
    case = _setup_case(tmp_path)
    module = _load_script_module()

    report = module.audit_observation(
        case["db"], case["jsonl"], case["head"], "v2-baseline", 5
    )
    proc = _run_cli(case)

    assert report["status"] == "COMPLETE"
    assert report["streak_days"] == 5
    cli_report = _report(proc)
    for key in ("status", "observed_days", "streak_days", "sqlite_rows", "jsonl_rows",
                "chains_match", "duplicate_key_count", "outcomes_rows"):
        assert report[key] == cli_report[key]
    assert report["sqlite_head_sha256"] == cli_report["sqlite_head_sha256"]
