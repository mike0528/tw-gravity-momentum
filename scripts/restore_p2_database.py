#!/usr/bin/env python3
"""Controlled restore / P2 schema migration of the existing tw-gm SQLite database.

Task TASK-20261226-005 SPEC §3.1. This tool builds the new mainline local
``data/tw_gm.sqlite`` from the legacy (read-only) database in a controlled,
re-runnable way:

1. refuses to overwrite an existing destination database (main file or its
   ``-wal`` / ``-shm`` sidecars);
2. snapshots the source **without writing anything next to the source** and
   copies it into a same-directory temporary file (``.<dest-name>.tmp-<pid>``);
3. runs ``PRAGMA integrity_check`` on the temporary copy (must return ``ok``);
4. applies ``--schema`` (``schema.sql``; only ``CREATE TABLE/INDEX/TRIGGER IF
   NOT EXISTS`` for the P2 tables ``price_observations`` / ``benchmark_series``;
   existing tables are not rewritten) and checks the tables are present;
5. verifies the P1 SQLite ``forward_ledger`` hash chain (``ORDER BY rowid``,
   starting from 64 zeros) and that row count + chain head match the canonical
   export verified by the existing read-only verifier
   ``scripts/verify_forward_ledger_export.py`` (rules untouched);
6. finalises the temporary copy into a single self-contained DB file
   (checkpoint + journal_mode DELETE, no ``-wal`` / ``-shm`` left), places it
   atomically at ``--dest-db`` without overwriting, then reads it back
   read-only (integrity, tables, row counts).

Any failure removes the temporary files created by this run, leaves no
destination file and never deletes or modifies pre-existing files. The source
database is only read; its sha256 stays identical.

Read-only source access (documented SPEC §3.1 step 2 nuance)
------------------------------------------------------------
The SPEC names ``file:<source>?mode=ro`` + ``sqlite3.Connection.backup()``. On a
WAL-mode database, however, opening ``mode=ro`` makes SQLite create
``<source>-shm`` and ``<source>-wal`` files **in the source directory** (and it
leaves them there after close), which would write into the read-only legacy
workspace. To keep the source directory untouched this tool therefore:

- uses ``file:<source>?mode=ro&immutable=1`` (still a read-only SQLite URI) and
  the ``Connection.backup()`` API when no non-empty ``<source>-wal`` exists
  (the normal case; a cleanly closed database);
- when a non-empty ``<source>-wal`` exists, copies the main file and the WAL
  bytes (plain reads) into the temporary location and lets SQLite recover the
  WAL on that copy (a consistent snapshot; still nothing written next to the
  source).

The tool is **stdlib-only**, does not use the network, does not read ``.env``
and never writes to ``forward_ledger`` / ``forward_ledger_outcomes`` rows. The
JSON report is printed to stdout; with ``--report-out`` the exact same JSON text
is also written to that path. Exit code is 0 only on a successful restore, 1 on
any failure (usage errors exit 2 via argparse).

Known limit: this restores existing data and adds the two empty P2 tables. It
does not backfill external data, does not fetch the total-return index and does
not change the legacy ``daily_prices`` price basis.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

TOOL = "restore_p2_database"
VERIFIER_NAME = "verify_forward_ledger_export.py"
GENESIS = "0" * 64
TAIPEI_TZ = timezone(timedelta(hours=8))
REQUIRED_NEW_TABLES = ("price_observations", "benchmark_series")
REQUIRED_TABLES = ("forward_ledger",) + REQUIRED_NEW_TABLES
OUTCOMES_TABLE = "forward_ledger_outcomes"
MAX_REPORTED_VERIFY_ERRORS = 50


class _DestinationExistsError(RuntimeError):
    """Raised when a destination file already exists (never overwrite)."""


def _sidecar(path: Path, suffix: str) -> Path:
    return path.with_name(path.name + suffix)


def _temp_sidecars(tmp_db: Path) -> list[Path]:
    """All files SQLite may create for a database file (main + sidecars)."""
    return [
        tmp_db,
        _sidecar(tmp_db, "-wal"),
        _sidecar(tmp_db, "-shm"),
        _sidecar(tmp_db, "-journal"),
    ]


def _empty_report(
    source_db: Path,
    dest_db: Path,
    schema_path: Path,
    ledger_jsonl: Path,
    ledger_head: Path,
) -> dict[str, Any]:
    return {
        "tool": TOOL,
        "ok": False,
        "restored_at": None,
        "source_db": str(source_db),
        "dest_db": str(dest_db),
        "schema_path": str(schema_path),
        "ledger_jsonl": str(ledger_jsonl),
        "ledger_head": str(ledger_head),
        "source_size_bytes": None,
        "source_wal_present": None,
        "source_snapshot_method": None,
        "dest_size_bytes": None,
        "integrity_check": None,
        "schema_applied": False,
        "new_tables_present": {name: False for name in REQUIRED_NEW_TABLES},
        "schema_tables_added": [],
        "p1_ledger": {
            "sqlite_rows": None,
            "sqlite_head_sha256": None,
            "sqlite_chain_ok": None,
            "jsonl_rows": None,
            "jsonl_chain_head_sha256": None,
            "verify_ok": None,
            "verify_errors": [],
            "chains_match": None,
            "outcomes_rows": None,
        },
        "errors": [],
    }


def _ensure_dir(path: Path) -> list[Path]:
    """Create ``path`` and missing parents; return the directories created (outermost first)."""
    missing: list[Path] = []
    current = path
    while not current.exists():
        missing.append(current)
        if current.parent == current:
            break
        current = current.parent
    if current.exists() and not current.is_dir():
        raise NotADirectoryError(f"{current} exists and is not a directory")
    created: list[Path] = []
    for directory in reversed(missing):
        directory.mkdir()
        created.append(directory)
    return created


def _reserve_temp(dest_db: Path) -> Path:
    """Reserve a fresh same-directory temp file name (``.<dest>.tmp-<pid>``)."""
    base = f".{dest_db.name}.tmp-{os.getpid()}"
    for attempt in range(100):
        tmp = dest_db.with_name(base if attempt == 0 else f"{base}-{attempt}")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue
        os.close(fd)
        return tmp
    raise OSError(f"could not allocate a temporary file next to {dest_db}")


def _open_temp_copy(source_db: Path, tmp_db: Path) -> tuple[sqlite3.Connection, str]:
    """Snapshot ``source_db`` into ``tmp_db`` without writing next to the source.

    Returns ``(open_temp_connection, method)`` where ``method`` is
    ``"readonly_backup"`` or ``"wal_copy_snapshot"``. Raises ``sqlite3.Error``
    or ``OSError`` on failure (caller cleans up ``tmp_db``).
    """
    wal = _sidecar(source_db, "-wal")
    if wal.is_file() and wal.stat().st_size > 0:
        # Non-empty WAL: plain byte copies of main + WAL into our temp location;
        # SQLite recovers the WAL on the copy, so the source directory is untouched.
        shutil.copyfile(source_db, tmp_db)
        shutil.copyfile(wal, _sidecar(tmp_db, "-wal"))
        conn = sqlite3.connect(tmp_db, isolation_level=None)
        try:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except Exception:
            conn.close()
            raise
        return conn, "wal_copy_snapshot"

    # Read-only SQLite URI. ``immutable=1`` stops SQLite from creating -shm/-wal
    # sidecar files in the source directory of a WAL-mode database.
    uri = f"file:{quote(str(source_db.resolve()))}?mode=ro&immutable=1"
    src_conn = sqlite3.connect(uri, uri=True)
    try:
        conn = sqlite3.connect(tmp_db, isolation_level=None)
        try:
            src_conn.backup(conn)
        except Exception:
            conn.close()
            raise
    finally:
        src_conn.close()
    return conn, "readonly_backup"


def _integrity_check(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("PRAGMA integrity_check").fetchall()
    return [str(row[0]) for row in rows]


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {str(row[0]) for row in rows}


def _count_rows(conn: sqlite3.Connection, table: str) -> int:
    row = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
    return int(row[0]) if row is not None else 0


def _read_sqlite_ledger(
    conn: sqlite3.Connection,
) -> tuple[int, str | None, list[str]]:
    """Read ``forward_ledger`` in rowid order and check the SQLite hash chain.

    Returns ``(row_count, last_entry_sha256, errors)``. The chain starts at 64
    zeros; every row's ``previous_sha256`` must equal the previous row's
    ``entry_sha256``.
    """
    rows = conn.execute(
        "SELECT record_id, previous_sha256, entry_sha256 FROM forward_ledger "
        "ORDER BY rowid ASC"
    ).fetchall()
    errors: list[str] = []
    expected_prev: str | None = GENESIS
    head: str | None = None
    for idx, row in enumerate(rows, 1):
        record_id, previous, entry = row[0], row[1], row[2]
        if expected_prev is not None and previous != expected_prev:
            errors.append(
                f"p1_ledger_chain_break: row {idx} record_id={record_id!r} "
                f"previous_sha256 mismatch (expected {expected_prev}, got {previous!r})"
            )
        if not isinstance(entry, str) or not entry:
            errors.append(
                f"p1_ledger_chain_break: row {idx} record_id={record_id!r} "
                f"entry_sha256 missing or invalid ({entry!r})"
            )
            expected_prev = None
            head = None
            continue
        expected_prev = entry
        head = entry
    return len(rows), head, errors


def _run_verifier(
    jsonl_path: Path, head_path: Path
) -> tuple[dict[str, Any] | None, list[str]]:
    """Run the existing read-only export verifier with the current Python interpreter."""
    verifier = Path(__file__).resolve().parent / VERIFIER_NAME
    if not verifier.is_file():
        return None, [f"verifier_missing: verifier script not found: {verifier}"]
    cmd = [
        sys.executable,
        str(verifier),
        "--jsonl",
        str(jsonl_path),
        "--head",
        str(head_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    except OSError as exc:
        return None, [f"verifier_failed_to_start: {exc}"]
    try:
        report = json.loads(proc.stdout)
    except (json.JSONDecodeError, TypeError):
        stderr_lines = (proc.stderr or "").strip().splitlines()
        tail = stderr_lines[-1] if stderr_lines else ""
        return None, [f"verifier_invalid_output: exit={proc.returncode} stderr={tail!r}"]
    if not isinstance(report, dict):
        return None, ["verifier_invalid_output: report is not a JSON object"]
    errors: list[str] = []
    if proc.returncode != 0 and report.get("ok") is True:
        errors.append(
            f"verifier_failed: verify_forward_ledger_export.py exited {proc.returncode} "
            f"but reported ok=true"
        )
    return report, errors


def _finalize_temp_db(conn: sqlite3.Connection, tmp_db: Path) -> list[str]:
    """Fold the temp DB into one self-contained file and close the connection.

    Checkpoints and switches the journal mode to DELETE so the file can be
    placed alone (no ``-wal`` / ``-shm``). Always tries to close ``conn``.
    """
    errors: list[str] = []
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error as exc:
        errors.append(f"wal_checkpoint_failed: {exc}")
    try:
        row = conn.execute("PRAGMA journal_mode=DELETE").fetchone()
        mode = str(row[0]).lower() if row else None
        if mode != "delete":
            errors.append(
                f"journal_mode_reset_failed: expected 'delete', got {mode!r}"
            )
    except sqlite3.Error as exc:
        errors.append(f"journal_mode_reset_failed: {exc}")
    try:
        conn.close()
    except sqlite3.Error as exc:
        errors.append(f"temp_close_failed: {exc}")
    leftovers = [p for p in _temp_sidecars(tmp_db)[1:] if os.path.lexists(p)]
    if leftovers:
        errors.append(
            "temp_sidecar_leftover: " + ", ".join(sorted(p.name for p in leftovers))
        )
    return errors


def _place_without_overwrite(tmp: Path, dest: Path) -> None:
    """Atomically place ``tmp`` at ``dest``; refuse if ``dest`` already exists."""
    try:
        os.link(tmp, dest)
    except FileExistsError as exc:
        raise _DestinationExistsError(str(dest)) from exc
    except OSError:
        # Filesystem without hard-link support: re-check, then atomic rename.
        if os.path.lexists(dest):
            raise _DestinationExistsError(str(dest))
        os.replace(tmp, dest)
        return
    try:
        os.unlink(tmp)
    except OSError:
        pass


def _verify_placed_database(
    dest_db: Path, expected_rows: int | None, expected_outcomes: int | None
) -> list[str]:
    """Read the placed database back (read-only) and confirm the core facts."""
    errors: list[str] = []
    uri = f"file:{quote(str(dest_db.resolve()))}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        return [f"post_restore_verification_failed: cannot open restored database: {exc}"]
    try:
        integrity = _integrity_check(conn)
        if integrity != ["ok"]:
            errors.append(
                "post_restore_verification_failed: integrity_check="
                + "; ".join(integrity)[:200]
            )
        tables = _table_names(conn)
        for name in REQUIRED_TABLES:
            if name not in tables:
                errors.append(
                    f"post_restore_verification_failed: table missing: {name}"
                )
        rows = _count_rows(conn, "forward_ledger")
        if expected_rows is not None and rows != expected_rows:
            errors.append(
                f"post_restore_verification_failed: forward_ledger rows {rows} != {expected_rows}"
            )
        if expected_outcomes is not None:
            outcomes = _count_rows(conn, OUTCOMES_TABLE)
            if outcomes != expected_outcomes:
                errors.append(
                    f"post_restore_verification_failed: {OUTCOMES_TABLE} rows "
                    f"{outcomes} != {expected_outcomes}"
                )
    except sqlite3.Error as exc:
        errors.append(f"post_restore_verification_failed: {exc}")
    finally:
        conn.close()
    return errors


def restore_database(
    source_db: Path,
    dest_db: Path,
    schema_path: Path,
    ledger_jsonl: Path,
    ledger_head: Path,
) -> dict[str, Any]:
    """Run the controlled restore and return the report dict.

    Expected failures (existing destination, missing source, broken chain, ...)
    are reported through ``report["ok"] == False`` and ``report["errors"]``;
    the function does not raise for them.
    """
    report = _empty_report(source_db, dest_db, schema_path, ledger_jsonl, ledger_head)
    errors: list[str] = []
    p1 = report["p1_ledger"]
    conn: sqlite3.Connection | None = None
    tmp_db: Path | None = None
    created_dirs: list[Path] = []

    def finish() -> dict[str, Any]:
        report["errors"] = list(errors)
        report["ok"] = not errors
        if report["ok"]:
            report["restored_at"] = datetime.now(TAIPEI_TZ).isoformat(timespec="seconds")
        return report

    try:
        # 1. Refuse to overwrite an existing destination (main file or sidecars).
        existing = [
            p
            for p in (
                dest_db,
                _sidecar(dest_db, "-wal"),
                _sidecar(dest_db, "-shm"),
            )
            if os.path.lexists(p)
        ]
        if existing:
            for path in existing:
                errors.append(f"destination_exists: refusing to overwrite {path}")
            return finish()

        # 2. Source must exist as a regular file (opened read-only only).
        if not source_db.is_file():
            errors.append(f"source_missing: source database not found: {source_db}")
            return finish()
        try:
            report["source_size_bytes"] = source_db.stat().st_size
        except OSError as exc:
            errors.append(f"source_unreadable: {exc}")
            return finish()
        source_wal = _sidecar(source_db, "-wal")
        report["source_wal_present"] = (
            source_wal.is_file() and source_wal.stat().st_size > 0
        )

        try:
            created_dirs = _ensure_dir(dest_db.parent)
        except OSError as exc:
            errors.append(f"destination_dir_invalid: {exc}")
            return finish()

        # 3. Snapshot the source into a same-directory temp file (never write next to source).
        try:
            tmp_db = _reserve_temp(dest_db)
        except OSError as exc:
            errors.append(f"temp_reserve_failed: {exc}")
            return finish()
        try:
            conn, method = _open_temp_copy(source_db, tmp_db)
            report["source_snapshot_method"] = method
        except sqlite3.Error as exc:
            errors.append(f"backup_failed: {exc}")
            return finish()
        except OSError as exc:
            errors.append(f"source_unreadable: {exc}")
            return finish()

        # 4. Integrity check on the temp copy.
        try:
            integrity = _integrity_check(conn)
        except sqlite3.Error as exc:
            errors.append(f"integrity_check_failed: {exc}")
            return finish()
        if integrity != ["ok"]:
            text = "; ".join(integrity)[:500]
            report["integrity_check"] = text
            errors.append(f"integrity_check_failed: {text}")
            return finish()
        report["integrity_check"] = "ok"

        # 5. forward_ledger must already exist in the source: schema.sql uses
        #    CREATE TABLE IF NOT EXISTS and would otherwise create an empty table.
        try:
            tables_before = _table_names(conn)
        except sqlite3.Error as exc:
            errors.append(f"source_schema_unreadable: {exc}")
            return finish()
        if "forward_ledger" not in tables_before:
            errors.append(
                "forward_ledger_missing: source database has no forward_ledger table"
            )
            return finish()

        # 6. Apply schema.sql (adds the P2 tables/indexes; existing tables untouched).
        if not schema_path.is_file():
            errors.append(f"schema_missing: schema file not found: {schema_path}")
            return finish()
        try:
            schema_sql = schema_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"schema_unreadable: {exc}")
            return finish()
        try:
            conn.executescript(schema_sql)
        except sqlite3.Error as exc:
            errors.append(f"schema_apply_failed: {exc}")
            return finish()
        try:
            tables_after = _table_names(conn)
        except sqlite3.Error as exc:
            errors.append(f"schema_apply_failed: {exc}")
            return finish()
        report["new_tables_present"] = {
            name: name in tables_after for name in REQUIRED_NEW_TABLES
        }
        report["schema_tables_added"] = sorted(tables_after - tables_before)
        missing_new = [n for n in REQUIRED_NEW_TABLES if n not in tables_after]
        if missing_new:
            errors.append("schema_tables_missing: " + ", ".join(missing_new))
        if "forward_ledger" not in tables_after:
            errors.append(
                "forward_ledger_missing: forward_ledger table missing after schema apply"
            )
        if errors:
            return finish()
        report["schema_applied"] = True

        # 7. P1 ledger: SQLite hash chain vs canonical JSONL/head (via existing verifier).
        if OUTCOMES_TABLE in tables_after:
            try:
                p1["outcomes_rows"] = _count_rows(conn, OUTCOMES_TABLE)
            except sqlite3.Error as exc:
                errors.append(f"outcomes_count_failed: {exc}")
        try:
            sqlite_rows, sqlite_head, chain_errors = _read_sqlite_ledger(conn)
        except sqlite3.Error as exc:
            errors.append(f"p1_ledger_read_failed: {exc}")
            p1["sqlite_chain_ok"] = None
        else:
            p1["sqlite_rows"] = sqlite_rows
            p1["sqlite_head_sha256"] = sqlite_head
            p1["sqlite_chain_ok"] = not chain_errors
            errors.extend(chain_errors)

        verify_report, verify_errors = _run_verifier(ledger_jsonl, ledger_head)
        errors.extend(verify_errors)
        if verify_report is None:
            p1["verify_ok"] = False
            p1["chains_match"] = False
            return finish()
        p1["verify_ok"] = verify_report.get("ok") is True
        p1["jsonl_rows"] = verify_report.get("line_count")
        p1["jsonl_chain_head_sha256"] = verify_report.get("chain_head_sha256")
        verify_items = [str(item) for item in (verify_report.get("errors") or [])]
        if len(verify_items) > MAX_REPORTED_VERIFY_ERRORS:
            extra = len(verify_items) - MAX_REPORTED_VERIFY_ERRORS
            p1["verify_errors"] = verify_items[:MAX_REPORTED_VERIFY_ERRORS] + [
                f"... ({extra} more verification errors not listed)"
            ]
        else:
            p1["verify_errors"] = verify_items
        if not p1["verify_ok"]:
            errors.append(
                "verification_failed: verify_forward_ledger_export.py reported ok=false"
            )
            for item in p1["verify_errors"]:
                errors.append(f"verification_error: {item}")

        rows_match = (
            p1["sqlite_rows"] is not None
            and p1["sqlite_rows"] == p1["jsonl_rows"]
        )
        head_match = (
            p1["sqlite_head_sha256"] is not None
            and p1["sqlite_head_sha256"] == p1["jsonl_chain_head_sha256"]
        )
        p1["chains_match"] = bool(
            p1["verify_ok"] is True
            and p1["sqlite_chain_ok"] is True
            and rows_match
            and head_match
        )
        if not p1["verify_ok"] or not p1["sqlite_chain_ok"] or not rows_match or not head_match:
            if not rows_match:
                errors.append(
                    f"p1_ledger_mismatch: sqlite_rows={p1['sqlite_rows']} "
                    f"jsonl_rows={p1['jsonl_rows']}"
                )
            if not head_match:
                errors.append(
                    f"p1_ledger_mismatch: sqlite_head_sha256={p1['sqlite_head_sha256']} "
                    f"jsonl_chain_head_sha256={p1['jsonl_chain_head_sha256']}"
                )
        if errors:
            return finish()

        # 8. Fold the temp DB into one self-contained file (no -wal / -shm).
        finalize_errors = _finalize_temp_db(conn, tmp_db)
        conn = None  # _finalize_temp_db always tries to close the connection
        errors.extend(finalize_errors)
        if errors:
            return finish()

        # 9. Atomic placement without overwrite.
        try:
            _place_without_overwrite(tmp_db, dest_db)
        except _DestinationExistsError as exc:
            errors.append(f"destination_exists: refusing to overwrite {exc}")
            return finish()
        except OSError as exc:
            errors.append(f"place_failed: {exc}")
            return finish()
        tmp_db = None  # moved into place
        try:
            report["dest_size_bytes"] = dest_db.stat().st_size
        except OSError as exc:
            errors.append(f"place_failed: {exc}")
            _remove_own_destination(dest_db)
            report["dest_size_bytes"] = None
            return finish()

        # 10. Read-back verification of the placed database (read-only).
        readback_errors = _verify_placed_database(
            dest_db, p1["sqlite_rows"], p1["outcomes_rows"]
        )
        if readback_errors:
            errors.extend(readback_errors)
            # dest_db was created by this run (placement refuses to overwrite),
            # so removing it on failure leaves no half-product.
            _remove_own_destination(dest_db)
            report["dest_size_bytes"] = None
            return finish()

        return finish()
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        if tmp_db is not None:
            for path in _temp_sidecars(tmp_db):
                try:
                    if os.path.lexists(path):
                        path.unlink()
                except OSError:
                    pass
        if not report["ok"]:
            # Remove only directories created by this run and only if still empty.
            for directory in reversed(created_dirs):
                try:
                    directory.rmdir()
                except OSError:
                    pass


def _remove_own_destination(dest_db: Path) -> None:
    """Remove a destination file created by this run after a post-placement failure."""
    try:
        if os.path.lexists(dest_db):
            dest_db.unlink()
    except OSError:
        pass


def render_report(report: dict[str, Any]) -> str:
    """Serialize the report deterministically (stdout and --report-out share this text)."""
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Controlled restore / P2 schema migration of the existing tw-gm SQLite "
            "database: read-only source snapshot, integrity check, schema.sql apply, "
            "P1 forward_ledger chain check against the canonical JSONL/head, atomic "
            "placement. Refuses to overwrite an existing destination."
        )
    )
    parser.add_argument(
        "--source-db", required=True, help="Legacy database path (opened read-only)"
    )
    parser.add_argument(
        "--dest-db",
        default="data/tw_gm.sqlite",
        help="Destination database path (default: data/tw_gm.sqlite)",
    )
    parser.add_argument(
        "--schema",
        default="src/tw_gm/db/schema.sql",
        help="Schema SQL file to apply to the temp copy (default: src/tw_gm/db/schema.sql)",
    )
    parser.add_argument(
        "--ledger-jsonl",
        default="ledger/forward_ledger.jsonl",
        help="Canonical forward ledger JSONL (default: ledger/forward_ledger.jsonl)",
    )
    parser.add_argument(
        "--ledger-head",
        default="ledger/daily_head.json",
        help="Canonical daily head JSON (default: ledger/daily_head.json)",
    )
    parser.add_argument(
        "--report-out",
        default=None,
        help="Optional path to write the JSON restore report (stdout gets the same text)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    report = restore_database(
        Path(args.source_db),
        Path(args.dest_db),
        Path(args.schema),
        Path(args.ledger_jsonl),
        Path(args.ledger_head),
    )
    text = render_report(report)

    write_failed = False
    if args.report_out:
        out_path = Path(args.report_out)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text, encoding="utf-8")
        except OSError as exc:
            write_failed = True
            sys.stderr.write(f"failed to write --report-out {out_path}: {exc}\n")

    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except Exception:
        pass
    sys.stdout.write(text)
    sys.stdout.flush()

    if write_failed:
        return 1
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
