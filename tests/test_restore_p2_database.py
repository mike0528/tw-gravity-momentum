"""Tests for scripts/restore_p2_database.py (controlled DB restore / P2 schema migration).

All fixtures are synthetic SQLite databases and synthetic JSONL / head files
under ``tmp_path``; tests never read the legacy workspace database, ``.env`` or
the network. The real ``src/tw_gm/db/schema.sql`` is applied to the synthetic
"old schema" database (the old schema is derived from it by removing the P2
tables), so the tests exercise the same schema file as the real run.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "restore_p2_database.py"
SCHEMA = REPO_ROOT / "src" / "tw_gm" / "db" / "schema.sql"
GENESIS = "0" * 64
P2_MARKER = "-- P2: price observations"
P2_TABLES = ("price_observations", "benchmark_series")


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


def _default_payloads() -> list[dict]:
    return [
        _make_payload(horizon_days=h, ticker=t)
        for t in ("2330", "2317")
        for h in (20, 60, 252)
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
# Synthetic "old schema" database helpers
# ---------------------------------------------------------------------------


def _old_schema_sql() -> str:
    """The real schema.sql without the P2 tables (mirrors the legacy DB layout)."""
    text = SCHEMA.read_text(encoding="utf-8")
    assert P2_MARKER in text
    old = text[: text.index(P2_MARKER)]
    assert "forward_ledger" in old and "forward_ledger_outcomes" in old
    for name in P2_TABLES:
        assert name not in old
    return old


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


def _make_old_db(
    path: Path,
    *,
    entries: list[dict],
    outcomes: int = 2,
    schema_sql: str | None = None,
    include_forward_ledger: bool = True,
    skip_rows: frozenset[int] = frozenset(),
    row_transform=None,
) -> Path:
    """Create a synthetic legacy database (old schema, WAL mode, cleanly closed)."""
    conn = sqlite3.connect(path)
    conn.executescript(schema_sql if schema_sql is not None else _old_schema_sql())
    conn.execute(
        "INSERT INTO universe_stocks (ticker, name, sector_key, updated_at) "
        "VALUES ('2330', '台積電', 'semiconductor', '2026-12-21T00:00:00+08:00')"
    )
    conn.executemany(
        "INSERT INTO daily_prices (ticker, trade_date, close, volume) VALUES (?, ?, ?, ?)",
        [
            ("2330", "2026-12-17", 1000.0, 30000.0),
            ("2330", "2026-12-18", 1010.0, 31000.0),
            ("2330", "2026-12-21", 1020.5, 32000.0),
        ],
    )
    conn.execute(
        "INSERT INTO daily_chips (ticker, trade_date, day_trade_ratio, gov_bank_est_net) "
        "VALUES ('2330', '2026-12-21', NULL, 0.0)"
    )
    if include_forward_ledger:
        for idx, entry in enumerate(entries, 1):
            if idx in skip_rows:
                continue
            row = _ledger_row(entry)
            if row_transform is not None:
                row = row_transform(idx, row)
            conn.execute(
                "INSERT INTO forward_ledger ("
                "record_id, run_id, as_of_date, model_version, data_version, horizon_days, "
                "record_type, recorded_at, ticker, code_sha256, data_sha256, config_sha256, "
                "previous_sha256, entry_sha256"
                ") VALUES ("
                ":record_id, :run_id, :as_of_date, :model_version, :data_version, "
                ":horizon_days, :record_type, :recorded_at, :ticker, :code_sha256, "
                ":data_sha256, :config_sha256, :previous_sha256, :entry_sha256)",
                row,
            )
    for idx in range(outcomes):
        conn.execute(
            "INSERT INTO forward_ledger_outcomes ("
            "record_id, horizon_days, status, missing_reason, evaluated_at, "
            "previous_sha256, entry_sha256"
            ") VALUES (?, ?, 'unavailable', 'not_settled', "
            "'2026-12-23T08:00:00+08:00', ?, ?)",
            (
                entries[idx]["payload"]["record_id"],
                20,
                GENESIS,
                "b" * 64,
            ),
        )
    conn.commit()
    conn.close()
    return path


# ---------------------------------------------------------------------------
# Case / CLI helpers
# ---------------------------------------------------------------------------


def _setup_case(
    tmp_path: Path,
    *,
    entries: list[dict] | None = None,
    head: dict | None = None,
    source_db_kwargs: dict | None = None,
    source_name: str = "old.sqlite",
) -> dict:
    entries = entries if entries is not None else _build_entries(_default_payloads())
    ledger_dir = tmp_path / "ledger"
    ledger_dir.mkdir(parents=True, exist_ok=True)
    jsonl = ledger_dir / "forward_ledger.jsonl"
    head_path = ledger_dir / "daily_head.json"
    _write_jsonl(jsonl, entries)
    _write_head(head_path, head if head is not None else _make_head(entries))
    source_dir = tmp_path / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    source = source_dir / source_name
    kwargs = dict(source_db_kwargs or {})
    _make_old_db(source, entries=entries, **kwargs)
    return {
        "entries": entries,
        "jsonl": jsonl,
        "head": head_path,
        "source": source,
        "source_dir": source_dir,
        "dest": tmp_path / "data" / "tw_gm.sqlite",
        "schema": SCHEMA,
    }


def _cli_args(case: dict, **overrides: object) -> list[str]:
    values = {
        "source_db": case["source"],
        "dest_db": case["dest"],
        "schema": case["schema"],
        "ledger_jsonl": case["jsonl"],
        "ledger_head": case["head"],
    }
    values.update(overrides)
    return [
        "--source-db", str(values["source_db"]),
        "--dest-db", str(values["dest_db"]),
        "--schema", str(values["schema"]),
        "--ledger-jsonl", str(values["ledger_jsonl"]),
        "--ledger-head", str(values["ledger_head"]),
    ]


def _run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPT), *args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", cwd=cwd)


def _report(proc: subprocess.CompletedProcess) -> dict:
    return json.loads(proc.stdout)


def _errors_starting(report: dict, prefix: str) -> list[str]:
    return [e for e in report["errors"] if e.startswith(prefix)]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _dir_names(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(p.name for p in directory.iterdir())


def _temp_leftovers(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(
        p.name
        for p in directory.iterdir()
        if ".tmp" in p.name
        or p.name.endswith(("-wal", "-shm", "-journal"))
    )


def _table_rows(db: Path, table: str) -> list[tuple]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
    finally:
        conn.close()


def _table_names(db: Path) -> set[str]:
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        return {row[0] for row in rows}
    finally:
        conn.close()


def _sqlite_master_sql(db: Path, *, exclude: tuple[str, ...] = ()) -> dict[str, str]:
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL"
        ).fetchall()
    finally:
        conn.close()
    return {name: sql for name, sql in rows if name not in exclude}


def _load_script_module():
    spec = importlib.util.spec_from_file_location("restore_p2_database", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Positive / contract tests
# ---------------------------------------------------------------------------


def test_restore_succeeds_with_synthetic_old_db(tmp_path):
    case = _setup_case(tmp_path)
    source_sha = _sha256(case["source"])
    source_files = _dir_names(case["source_dir"])
    source_size = case["source"].stat().st_size
    source_header = case["source"].read_bytes()[:100]
    report_out = tmp_path / "reports" / "db_restore_report.json"

    proc = _run_cli(*_cli_args(case), "--report-out", str(report_out))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["tool"] == "restore_p2_database"
    assert report["ok"] is True
    assert report["errors"] == []
    assert report["source_db"] == str(case["source"])
    assert report["dest_db"] == str(case["dest"])
    assert report["schema_path"] == str(SCHEMA)
    assert report["ledger_jsonl"] == str(case["jsonl"])
    assert report["ledger_head"] == str(case["head"])
    assert report["source_size_bytes"] == source_size
    assert report["source_wal_present"] is False
    assert report["source_snapshot_method"] == "readonly_backup"
    assert report["dest_size_bytes"] == case["dest"].stat().st_size
    assert report["integrity_check"] == "ok"
    assert report["schema_applied"] is True
    assert report["new_tables_present"] == {
        "price_observations": True,
        "benchmark_series": True,
    }
    assert report["schema_tables_added"] == sorted(P2_TABLES)

    p1 = report["p1_ledger"]
    entries = case["entries"]
    assert p1["sqlite_rows"] == len(entries) == 6
    assert p1["jsonl_rows"] == len(entries) == 6
    assert p1["sqlite_head_sha256"] == entries[-1]["entry_sha256"]
    assert p1["jsonl_chain_head_sha256"] == entries[-1]["entry_sha256"]
    assert p1["sqlite_chain_ok"] is True
    assert p1["verify_ok"] is True
    assert p1["verify_errors"] == []
    assert p1["chains_match"] is True
    assert p1["outcomes_rows"] == 2

    restored_at = datetime.fromisoformat(report["restored_at"])
    assert restored_at.utcoffset() == timedelta(hours=8)

    # stdout and --report-out are identical.
    assert report_out.read_text(encoding="utf-8") == proc.stdout

    # Destination exists and is a single self-contained DB file.
    assert _dir_names(case["dest"].parent) == ["tw_gm.sqlite"]
    assert _temp_leftovers(case["dest"].parent) == []

    # Source is untouched: same sha256, same directory contents, same DB header
    # (including the WAL journal-mode bytes 18/19 of the SQLite header).
    assert _sha256(case["source"]) == source_sha
    assert _dir_names(case["source_dir"]) == source_files == ["old.sqlite"]
    assert case["source"].read_bytes()[:100] == source_header
    assert source_header[18:20] == b"\x02\x02"

    # Restored DB: integrity ok, P2 tables present and empty, journal_mode delete.
    conn = sqlite3.connect(case["dest"])
    try:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert conn.execute("SELECT COUNT(*) FROM price_observations").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM benchmark_series").fetchone()[0] == 0
        triggers = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            ).fetchall()
        }
    finally:
        conn.close()
    assert {
        "trg_fwd_ledger_no_update",
        "trg_fwd_ledger_no_delete",
        "trg_fwd_outcomes_no_update",
        "trg_fwd_outcomes_no_delete",
    } <= triggers

    # Original data preserved: forward_ledger rows, daily_prices, outcomes.
    assert _table_rows(case["dest"], "forward_ledger") == _table_rows(
        case["source"], "forward_ledger"
    )
    assert _table_rows(case["dest"], "daily_prices") == [
        ("2330", "2026-12-17", None, None, None, 1000.0, 30000.0, None, None, None, None),
        ("2330", "2026-12-18", None, None, None, 1010.0, 31000.0, None, None, None, None),
        ("2330", "2026-12-21", None, None, None, 1020.5, 32000.0, None, None, None, None),
    ]
    assert _table_rows(case["dest"], "forward_ledger_outcomes") == _table_rows(
        case["source"], "forward_ledger_outcomes"
    )
    assert len(_table_rows(case["dest"], "forward_ledger")) == 6


def test_restore_preserves_old_table_definitions_and_all_rows(tmp_path):
    case = _setup_case(tmp_path)
    source_master = _sqlite_master_sql(case["source"])
    old_tables = [
        "universe_stocks",
        "daily_prices",
        "daily_chips",
        "monthly_revenues",
        "quarterly_financials",
        "macro_series",
        "prediction_ledger",
        "prediction_outcomes",
        "forward_ledger",
        "forward_ledger_outcomes",
    ]

    proc = _run_cli(*_cli_args(case))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _report(proc)["ok"] is True
    # Applying schema.sql must not rewrite any pre-existing table/index/trigger.
    dest_master = _sqlite_master_sql(
        case["dest"],
        exclude=("price_observations", "benchmark_series")
        + (
            "idx_price_obs_date",
            "idx_price_obs_source",
            "idx_benchmark_series_date",
        ),
    )
    assert dest_master == source_master
    for table in old_tables:
        assert _table_rows(case["dest"], table) == _table_rows(case["source"], table)


def test_default_paths_are_relative_to_cwd(tmp_path):
    entries = _build_entries(_default_payloads())
    # Lay out the default paths relative to a working directory.
    (tmp_path / "ledger").mkdir()
    jsonl = tmp_path / "ledger" / "forward_ledger.jsonl"
    head = tmp_path / "ledger" / "daily_head.json"
    _write_jsonl(jsonl, entries)
    _write_head(head, _make_head(entries))
    (tmp_path / "src" / "tw_gm" / "db").mkdir(parents=True)
    (tmp_path / "src" / "tw_gm" / "db" / "schema.sql").write_text(
        SCHEMA.read_text(encoding="utf-8"), encoding="utf-8"
    )
    source_dir = tmp_path / "legacy"
    source_dir.mkdir()
    source = source_dir / "old.sqlite"
    _make_old_db(source, entries=entries)

    proc = _run_cli("--source-db", str(source), cwd=tmp_path)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["ok"] is True
    assert report["dest_db"] == "data/tw_gm.sqlite"
    assert report["schema_path"] == "src/tw_gm/db/schema.sql"
    assert report["ledger_jsonl"] == "ledger/forward_ledger.jsonl"
    assert report["ledger_head"] == "ledger/daily_head.json"
    dest = tmp_path / "data" / "tw_gm.sqlite"
    assert dest.is_file()
    assert report["dest_size_bytes"] == dest.stat().st_size
    assert _dir_names(dest.parent) == ["tw_gm.sqlite"]
    assert set(P2_TABLES) <= _table_names(dest)
    assert len(_table_rows(dest, "forward_ledger")) == len(entries)


def test_source_with_live_wal_is_snapshotted_without_touching_source_dir(tmp_path):
    case = _setup_case(tmp_path)
    # Simulate a writer that left committed transactions in a non-empty -wal file.
    writer = sqlite3.connect(case["source"])
    try:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute(
            "INSERT INTO daily_prices (ticker, trade_date, close) "
            "VALUES ('2330', '2026-12-22', 1030.0)"
        )
        writer.commit()
        wal = Path(str(case["source"]) + "-wal")
        assert wal.is_file() and wal.stat().st_size > 0
        source_files_before = _dir_names(case["source_dir"])
        source_sha_before = _sha256(case["source"])

        proc = _run_cli(*_cli_args(case))

        assert proc.returncode == 0, proc.stdout + proc.stderr
        report = _report(proc)
        assert report["ok"] is True
        assert report["source_wal_present"] is True
        assert report["source_snapshot_method"] == "wal_copy_snapshot"
        # The source directory is untouched (no new -shm/-wal created by this run).
        assert _dir_names(case["source_dir"]) == source_files_before
        assert _sha256(case["source"]) == source_sha_before
        assert _temp_leftovers(case["dest"].parent) == []
        # The committed WAL transaction is part of the snapshot.
        closes = [row[5] for row in _table_rows(case["dest"], "daily_prices")]
        assert 1030.0 in closes
        assert report["p1_ledger"]["chains_match"] is True
    finally:
        writer.close()


def test_restore_from_non_wal_source_database(tmp_path):
    case = _setup_case(tmp_path)
    conn = sqlite3.connect(case["source"])
    assert conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
    conn.close()
    assert not Path(str(case["source"]) + "-wal").exists()
    source_sha = _sha256(case["source"])

    proc = _run_cli(*_cli_args(case))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["ok"] is True
    assert report["source_wal_present"] is False
    assert report["source_snapshot_method"] == "readonly_backup"
    assert report["p1_ledger"]["chains_match"] is True
    assert _dir_names(case["dest"].parent) == ["tw_gm.sqlite"]
    assert _dir_names(case["source_dir"]) == ["old.sqlite"]
    assert _sha256(case["source"]) == source_sha


def test_outcomes_table_absent_in_source_is_created_empty(tmp_path):
    case = _setup_case(tmp_path, source_db_kwargs={"outcomes": 0})
    # Drop the outcomes table from the synthetic legacy DB to mimic an older DB.
    conn = sqlite3.connect(case["source"])
    conn.execute("DROP TABLE forward_ledger_outcomes")
    conn.commit()
    conn.close()

    proc = _run_cli(*_cli_args(case))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["ok"] is True
    assert report["p1_ledger"]["outcomes_rows"] == 0
    assert "forward_ledger_outcomes" in report["schema_tables_added"]
    assert set(P2_TABLES) <= _table_names(case["dest"])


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
    for forbidden in (
        "urllib.request",
        "http.client",
        "import socket",
        "import requests",
        "import dotenv",
        "from dotenv",
    ):
        assert forbidden not in source


def test_script_reuses_existing_verifier_and_never_writes_ledger_rows():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "verify_forward_ledger_export.py" in source
    for forbidden in (
        "INSERT INTO forward_ledger",
        "UPDATE forward_ledger",
        "DELETE FROM forward_ledger",
        "DROP TABLE",
        "ALTER TABLE",
        "import requests",
    ):
        assert forbidden not in source


# ---------------------------------------------------------------------------
# Negative / boundary tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("sidecar", ["", "-wal", "-shm"])
def test_existing_destination_refused_and_untouched(tmp_path, sidecar):
    case = _setup_case(tmp_path)
    dest = case["dest"]
    dest.parent.mkdir(parents=True)
    existing = dest.with_name(dest.name + sidecar) if sidecar else dest
    existing.write_bytes(b"pre-existing destination sentinel\n")
    sentinel = existing.read_bytes()
    source_sha = _sha256(case["source"])
    report_out = tmp_path / "report.json"

    proc = _run_cli(*_cli_args(case), "--report-out", str(report_out))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["restored_at"] is None
    assert _errors_starting(report, "destination_exists:")
    assert report["dest_size_bytes"] is None
    assert report["p1_ledger"]["chains_match"] is None
    assert report["source_size_bytes"] is None
    assert existing.read_bytes() == sentinel
    # No new files (no temp files, no extra sidecars, no destination DB).
    assert _dir_names(dest.parent) == [existing.name]
    assert _sha256(case["source"]) == source_sha
    assert report_out.read_text(encoding="utf-8") == proc.stdout


def test_missing_source_rejected_without_writing(tmp_path):
    case = _setup_case(tmp_path)
    missing = tmp_path / "no_such_dir" / "missing.sqlite"

    proc = _run_cli(*_cli_args(case, source_db=missing))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["restored_at"] is None
    assert _errors_starting(report, "source_missing:")
    assert report["source_size_bytes"] is None
    assert not case["dest"].exists()
    assert not case["dest"].parent.exists()
    assert report["p1_ledger"]["chains_match"] is None


def test_invalid_source_database_rejected_and_temp_cleaned(tmp_path):
    case = _setup_case(tmp_path)
    garbage = tmp_path / "source" / "garbage.sqlite"
    garbage.write_text("this is not a sqlite database\n", encoding="utf-8")
    garbage_sha = _sha256(garbage)

    proc = _run_cli(*_cli_args(case, source_db=garbage))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["restored_at"] is None
    assert _errors_starting(report, "backup_failed:"), report["errors"]
    assert report["integrity_check"] is None
    assert report["schema_applied"] is False
    assert report["p1_ledger"]["chains_match"] is None
    assert not case["dest"].exists()
    assert _temp_leftovers(tmp_path) == []
    assert _dir_names(case["dest"].parent) == []
    assert _sha256(garbage) == garbage_sha


def test_source_directory_path_rejected_as_missing(tmp_path):
    case = _setup_case(tmp_path)
    a_directory = tmp_path / "source" / "dir_as_db"
    a_directory.mkdir()

    proc = _run_cli(*_cli_args(case, source_db=a_directory))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert _errors_starting(report, "source_missing:")
    assert not case["dest"].exists()


def test_source_without_forward_ledger_table_rejected(tmp_path):
    entries = _build_entries(_default_payloads())
    case = _setup_case(
        tmp_path,
        entries=entries,
        source_db_kwargs={"include_forward_ledger": False, "outcomes": 0},
    )
    # Also drop the table itself (schema.sql would recreate an empty one).
    conn = sqlite3.connect(case["source"])
    conn.execute("DROP TABLE forward_ledger_outcomes")
    conn.execute("DROP TABLE forward_ledger")
    conn.commit()
    conn.close()

    proc = _run_cli(*_cli_args(case))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["restored_at"] is None
    assert _errors_starting(report, "forward_ledger_missing:")
    assert report["schema_applied"] is False
    assert not case["dest"].exists()
    assert _temp_leftovers(tmp_path) == []


def test_sqlite_chain_break_rejected_without_destination(tmp_path):
    def break_row_3(idx: int, row: dict) -> dict:
        if idx == 3:
            row = dict(row)
            row["previous_sha256"] = "f" * 64
        return row

    case = _setup_case(tmp_path, source_db_kwargs={"row_transform": break_row_3})

    proc = _run_cli(*_cli_args(case))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["restored_at"] is None
    p1 = report["p1_ledger"]
    assert p1["sqlite_rows"] == 6
    assert p1["jsonl_rows"] == 6
    assert p1["sqlite_chain_ok"] is False
    assert p1["verify_ok"] is True  # the canonical JSONL itself is valid
    assert p1["chains_match"] is False
    assert _errors_starting(report, "p1_ledger_chain_break: row 3")
    assert not case["dest"].exists()
    assert _temp_leftovers(tmp_path) == []
    assert _dir_names(case["dest"].parent) == []


def test_sqlite_row_count_mismatch_rejected(tmp_path):
    case = _setup_case(tmp_path, source_db_kwargs={"skip_rows": frozenset({6})})

    proc = _run_cli(*_cli_args(case))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    p1 = report["p1_ledger"]
    assert p1["sqlite_rows"] == 5
    assert p1["jsonl_rows"] == 6
    assert p1["sqlite_chain_ok"] is True
    assert p1["chains_match"] is False
    assert _errors_starting(report, "p1_ledger_mismatch: sqlite_rows=5 jsonl_rows=6")
    assert not case["dest"].exists()
    assert _temp_leftovers(tmp_path) == []


def test_sqlite_head_mismatch_rejected(tmp_path):
    def tamper_last_entry(idx: int, row: dict) -> dict:
        if idx == 6:
            row = dict(row)
            row["entry_sha256"] = "e" * 64
        return row

    case = _setup_case(tmp_path, source_db_kwargs={"row_transform": tamper_last_entry})

    proc = _run_cli(*_cli_args(case))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    p1 = report["p1_ledger"]
    assert p1["sqlite_rows"] == 6
    assert p1["jsonl_rows"] == 6
    assert p1["sqlite_chain_ok"] is True
    assert p1["sqlite_head_sha256"] == "e" * 64
    assert p1["jsonl_chain_head_sha256"] == case["entries"][-1]["entry_sha256"]
    assert p1["chains_match"] is False
    assert _errors_starting(report, "p1_ledger_mismatch: sqlite_head_sha256=")
    assert not case["dest"].exists()
    assert _temp_leftovers(tmp_path) == []


def test_jsonl_head_mismatch_fails_verification_and_restore(tmp_path):
    entries = _build_entries(_default_payloads())
    bad_head = _make_head(entries, total_entries=len(entries) + 1)
    case = _setup_case(tmp_path, entries=entries, head=bad_head)

    proc = _run_cli(*_cli_args(case))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    p1 = report["p1_ledger"]
    assert p1["verify_ok"] is False
    assert p1["chains_match"] is False
    assert _errors_starting(report, "verification_failed:")
    assert any("head_mismatch_total_entries" in e for e in report["errors"])
    assert not case["dest"].exists()
    assert _temp_leftovers(tmp_path) == []


def test_missing_ledger_jsonl_fails_restore(tmp_path):
    case = _setup_case(tmp_path)

    proc = _run_cli(*_cli_args(case, ledger_jsonl=tmp_path / "no_such.jsonl"))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    p1 = report["p1_ledger"]
    assert p1["verify_ok"] is False
    assert p1["chains_match"] is False
    assert _errors_starting(report, "verification_failed:")
    assert any("jsonl_missing" in e for e in report["errors"])
    assert not case["dest"].exists()
    assert _temp_leftovers(tmp_path) == []


def test_missing_schema_file_rejected_and_temp_cleaned(tmp_path):
    case = _setup_case(tmp_path)

    proc = _run_cli(*_cli_args(case, schema=tmp_path / "no_such_schema.sql"))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["restored_at"] is None
    assert _errors_starting(report, "schema_missing:")
    assert report["schema_applied"] is False
    assert report["new_tables_present"] == {
        "price_observations": False,
        "benchmark_series": False,
    }
    assert not case["dest"].exists()
    assert not case["dest"].parent.exists()  # empty dir created by this run was removed
    assert _temp_leftovers(tmp_path) == []


def test_invalid_schema_sql_rejected_and_temp_cleaned(tmp_path):
    case = _setup_case(tmp_path)
    bad_schema = tmp_path / "bad_schema.sql"
    bad_schema.write_text("CREATE TABLE broken (;\n", encoding="utf-8")

    proc = _run_cli(*_cli_args(case, schema=bad_schema))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert _errors_starting(report, "schema_apply_failed:")
    assert report["schema_applied"] is False
    assert not case["dest"].exists()
    assert not case["dest"].parent.exists()
    assert _temp_leftovers(tmp_path) == []


def test_schema_without_p2_tables_rejected(tmp_path):
    case = _setup_case(tmp_path)
    old_schema = tmp_path / "old_only_schema.sql"
    old_schema.write_text(_old_schema_sql(), encoding="utf-8")

    proc = _run_cli(*_cli_args(case, schema=old_schema))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["restored_at"] is None
    assert report["schema_applied"] is False
    assert report["new_tables_present"] == {
        "price_observations": False,
        "benchmark_series": False,
    }
    assert _errors_starting(report, "schema_tables_missing: price_observations, benchmark_series")
    assert not case["dest"].exists()
    assert _temp_leftovers(tmp_path) == []


def test_integrity_check_failure_rejected(tmp_path):
    entries = _build_entries(_default_payloads())
    case = _setup_case(tmp_path, entries=entries)
    # Corrupt the schema catalog (rootpage of an index) so the page-level backup
    # still succeeds but PRAGMA integrity_check on the copy cannot report ok.
    conn = sqlite3.connect(case["source"])
    conn.execute("PRAGMA writable_schema = ON")
    conn.execute(
        "UPDATE sqlite_master SET rootpage = 999999 WHERE name = 'idx_fwd_ledger_date'"
    )
    conn.commit()
    conn.close()
    source_sha = _sha256(case["source"])

    proc = _run_cli(*_cli_args(case))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["restored_at"] is None
    assert _errors_starting(report, "integrity_check_failed:"), report["errors"]
    assert report["integrity_check"] != "ok"
    assert report["schema_applied"] is False
    assert report["p1_ledger"]["chains_match"] is None
    assert not case["dest"].exists()
    assert _temp_leftovers(tmp_path) == []
    assert _dir_names(case["dest"].parent) == []
    assert _sha256(case["source"]) == source_sha


def test_destination_parent_that_is_a_file_rejected(tmp_path):
    case = _setup_case(tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")

    proc = _run_cli(*_cli_args(case, dest_db=blocker / "tw_gm.sqlite"))

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert _errors_starting(report, "destination_dir_invalid:")
    assert blocker.read_text(encoding="utf-8") == "not a directory"
    assert _temp_leftovers(tmp_path) == []


def test_failure_during_placement_leaves_no_destination_or_temp(tmp_path, monkeypatch):
    case = _setup_case(tmp_path)
    source_sha = _sha256(case["source"])
    module = _load_script_module()

    def failing_place(tmp: Path, dest: Path) -> None:
        raise OSError("simulated disk failure")

    monkeypatch.setattr(module, "_place_without_overwrite", failing_place)

    report = module.restore_database(
        case["source"], case["dest"], case["schema"], case["jsonl"], case["head"]
    )

    assert report["ok"] is False
    assert report["restored_at"] is None
    assert report["dest_size_bytes"] is None
    assert any("place_failed: simulated disk failure" in e for e in report["errors"])
    assert not case["dest"].exists()
    assert _temp_leftovers(tmp_path) == []
    assert _dir_names(case["dest"].parent) == []
    assert _sha256(case["source"]) == source_sha
