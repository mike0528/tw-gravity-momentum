#!/usr/bin/env python3
"""Read-only P1 observation-period audit for the tw-gravity-momentum forward ledger.

Task TASK-20261226-006 SPEC §3.1. This tool answers "is the P1 continuous
trading-day observation period complete, which trading days are still missing,
and are the SQLite / JSONL chains consistent?" without writing anything:

1. opens ``--db`` with a read-only SQLite URI (``mode=ro&immutable=1``) and
   runs ``PRAGMA integrity_check`` (must be ``ok``);
2. reads ``forward_ledger`` (``ORDER BY rowid ASC``) and verifies the SQLite
   hash chain from 64 zeros, counts duplicate unique keys
   ``(as_of_date, model_version, horizon_days, ticker)`` for the selected
   model version (SQL ``GROUP BY ... HAVING COUNT(*) > 1``), and counts
   ``forward_ledger_outcomes`` rows in total and by ``status``;
3. runs the existing read-only export verifier
   ``scripts/verify_forward_ledger_export.py --jsonl ... --head ...`` as a
   subprocess (its rules are untouched) and parses ``ok`` / ``line_count`` /
   ``chain_head_sha256`` / ``errors``;
4. ``chains_match`` = verify ok, SQLite chain intact, same row count and same
   chain head;
5. observation statistics for ``--model-version``: distinct ``as_of_date``
   values (decision / missed / mixed), observed days, and the streak of
   consecutive observed trading days starting at the earliest ledger date,
   using the distinct ``daily_prices.trade_date`` values as a trading-calendar
   proxy;
6. status: ``FAIL`` (integrity / chain / duplicate-key / mixed-date /
   unreadable input problem), ``COMPLETE`` (streak >= ``--target-days``) or
   ``INCOMPLETE`` (streak < ``--target-days``).

The tool is stdlib-only, never connects to the network, never reads ``.env``
or the legacy workspace, and only issues SELECT / PRAGMA read queries. The
report is printed to stdout as JSON; with ``--report-out`` the exact same JSON
text is written to that path. Exit code: 0 when the audit completed with status
``COMPLETE`` or ``INCOMPLETE``; 1 when the status is ``FAIL`` (or the
``--report-out`` file could not be written); 2 for usage errors (argparse).

Notes on the report fields
--------------------------
- ``sqlite_rows`` / ``jsonl_rows`` / chain head fields cover the whole ledger
  (all model versions) because the hash chain is global; ``decision_rows`` /
  ``missed_rows`` / ``observed_days`` / ``streak_days`` and the date lists are
  limited to ``--model-version`` (``model_version_rows`` is the row count for
  that model version).
- ``outcomes_rows`` is ``null`` when the ``forward_ledger_outcomes`` table does
  not exist (reported in ``notes``).

Known limits (SPEC §7)
----------------------
- The trading calendar is only a proxy: distinct ``daily_prices.trade_date``.
  If data sync lags behind the ledger, later trading days are unknown; the
  report states ``data_latest_trade_date`` / ``calendar_source`` and adds a
  ``notes`` reminder instead of treating missing sync as completion.
- ``mode=ro&immutable=1`` does not read a non-empty ``-wal`` sidecar (and does
  not create ``-shm`` / ``-wal`` files next to the database). Audit after
  writers have closed / checkpointed; a non-empty ``-wal`` is reported in
  ``notes``.
- An empty ledger (no ``forward_ledger`` rows, no export entries, head absent
  or empty) is a valid "not started yet" state: the export verifier reports
  ``jsonl_empty`` / ``jsonl_missing`` / ``head_missing`` for it. Those raw
  errors are kept in ``verify_errors``; the state is reported as
  ``empty_ledger: true``, ``verify_ok: true`` (nothing to verify, consistent
  no-data) and status ``INCOMPLETE`` (0 observed days). As soon as either side
  has entries the ledger is verified strictly.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

TOOL = "audit_p1_observation"
VERIFIER_NAME = "verify_forward_ledger_export.py"
GENESIS = "0" * 64
TAIPEI_TZ = timezone(timedelta(hours=8))
CALENDAR_SOURCE = "daily_prices"
OUTCOMES_TABLE = "forward_ledger_outcomes"
OUTCOMES_STATUSES = ("settled", "unavailable")
DEFAULT_TARGET_DAYS = 5
MAX_REPORTED_VERIFY_ERRORS = 50


def _sidecar(path: Path, suffix: str) -> Path:
    return path.with_name(path.name + suffix)


def _integrity_check(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("PRAGMA integrity_check").fetchall()
    return [str(row[0]) for row in rows]


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {str(row[0]) for row in rows}


def _read_ledger_rows(conn: sqlite3.Connection) -> list[tuple]:
    """Read ``forward_ledger`` in rowid order (the hash-chain order)."""
    return conn.execute(
        "SELECT record_id, as_of_date, model_version, horizon_days, ticker, "
        "record_type, recorded_at, previous_sha256, entry_sha256 "
        "FROM forward_ledger ORDER BY rowid ASC"
    ).fetchall()


def _check_sqlite_chain(rows: list[tuple]) -> tuple[str | None, list[str]]:
    """Verify the SQLite hash chain linkage starting from 64 zeros.

    Returns ``(last_entry_sha256, errors)``. Same linkage rule as
    ``tw_gm.validation.ledger.verify_forward_ledger_chain`` and
    ``scripts/restore_p2_database.py``.
    """
    errors: list[str] = []
    expected_prev: str | None = GENESIS
    head: str | None = None
    for idx, row in enumerate(rows, 1):
        record_id, previous, entry = row[0], row[7], row[8]
        if expected_prev is not None and previous != expected_prev:
            errors.append(
                f"sqlite_chain_break: row {idx} record_id={record_id!r} "
                f"previous_sha256 mismatch (expected {expected_prev}, got {previous!r})"
            )
        if not isinstance(entry, str) or not entry:
            errors.append(
                f"sqlite_chain_break: row {idx} record_id={record_id!r} "
                f"entry_sha256 missing or invalid ({entry!r})"
            )
            expected_prev = None
            head = None
            continue
        expected_prev = entry
        head = entry
    return head, errors


def _duplicate_keys(conn: sqlite3.Connection, model_version: str) -> list[dict[str, Any]]:
    """Duplicate unique keys (as_of_date, model_version, horizon_days, ticker)."""
    rows = conn.execute(
        "SELECT as_of_date, model_version, horizon_days, ticker, COUNT(*) AS n "
        "FROM forward_ledger WHERE model_version = ? "
        "GROUP BY as_of_date, model_version, horizon_days, ticker "
        "HAVING n > 1 ORDER BY as_of_date, horizon_days, ticker",
        (model_version,),
    ).fetchall()
    return [
        {
            "as_of_date": row[0],
            "model_version": row[1],
            "horizon_days": row[2],
            "ticker": row[3],
            "count": int(row[4]),
        }
        for row in rows
    ]


def _outcomes_counts(
    conn: sqlite3.Connection, tables: set[str]
) -> tuple[int | None, dict[str, int], list[str]]:
    notes: list[str] = []
    if OUTCOMES_TABLE not in tables:
        notes.append(
            f"outcomes_table_missing: {OUTCOMES_TABLE} table not found; outcomes not counted"
        )
        return None, {}, notes
    total_row = conn.execute(f"SELECT COUNT(*) FROM {OUTCOMES_TABLE}").fetchone()
    total = int(total_row[0]) if total_row is not None else 0
    counts: dict[str, int] = {status: 0 for status in OUTCOMES_STATUSES}
    for row in conn.execute(f"SELECT status, COUNT(*) FROM {OUTCOMES_TABLE} GROUP BY status"):
        counts[str(row[0])] = int(row[1])
    return total, counts, notes


def _trading_calendar(conn: sqlite3.Connection, tables: set[str]) -> tuple[list[str], list[str]]:
    """Trading-calendar proxy: distinct ``daily_prices.trade_date`` (ascending)."""
    notes: list[str] = []
    if CALENDAR_SOURCE not in tables:
        notes.append(
            f"calendar_missing: {CALENDAR_SOURCE} table not found; trading calendar proxy is empty"
        )
        return [], notes
    rows = conn.execute(
        f"SELECT DISTINCT trade_date FROM {CALENDAR_SOURCE} "
        "WHERE trade_date IS NOT NULL AND trade_date != '' ORDER BY trade_date ASC"
    ).fetchall()
    return [str(row[0]) for row in rows], notes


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


def _jsonl_has_no_entries(path: Path) -> bool:
    if not path.is_file():
        return True
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return raw.strip() == ""


def _head_is_empty_or_absent(path: Path) -> bool:
    if not path.is_file():
        return True
    try:
        head = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(head, dict):
        return False
    total = head.get("total_entries")
    latest = head.get("latest_entry_sha256")
    total_empty = total is None or (
        isinstance(total, int) and not isinstance(total, bool) and total == 0
    )
    latest_empty = latest is None or latest == "" or latest == GENESIS
    return total_empty and latest_empty


def _empty_report(
    db: Path, ledger_jsonl: Path, ledger_head: Path, model_version: str, target_days: int
) -> dict[str, Any]:
    return {
        "tool": TOOL,
        "checked_at": None,
        "status": "FAIL",
        "model_version": model_version,
        "target_days": target_days,
        "db": str(db),
        "ledger_jsonl": str(ledger_jsonl),
        "ledger_head": str(ledger_head),
        "observed_days": 0,
        "streak_days": 0,
        "decision_days": 0,
        "missed_days": 0,
        "decision_rows": 0,
        "missed_rows": 0,
        "model_version_rows": 0,
        "ledger_dates": [],
        "decision_dates": [],
        "missed_dates": [],
        "mixed_dates": [],
        "decision_rows_by_date": {},
        "missed_rows_by_date": {},
        "trading_dates_in_range": [],
        "missing_trading_days": [],
        "calendar_start": None,
        "calendar_end": None,
        "data_latest_trade_date": None,
        "calendar_source": CALENDAR_SOURCE,
        "integrity_check": None,
        "sqlite_rows": None,
        "jsonl_rows": None,
        "sqlite_head_sha256": None,
        "jsonl_chain_head_sha256": None,
        "sqlite_chain_ok": None,
        "verify_ok": None,
        "verify_errors": [],
        "chains_match": False,
        "duplicate_key_count": 0,
        "duplicate_keys": [],
        "outcomes_rows": None,
        "outcomes_by_status": {},
        "empty_ledger": False,
        "notes": [],
        "errors": [],
    }


def _fill_observation_stats(
    report: dict[str, Any],
    ledger_rows: list[tuple],
    model_version: str,
    calendar: list[str],
) -> None:
    """Fill the observation-period statistics (limited to ``model_version``)."""
    notes: list[str] = report["notes"]
    errors: list[str] = report["errors"]

    decision_by_date: dict[str, int] = {}
    missed_by_date: dict[str, int] = {}
    ledger_dates_set: set[str] = set()
    model_rows = 0
    other_rows = 0

    for row in ledger_rows:
        _record_id, as_of_date, mv, _horizon, _ticker, record_type = (
            row[0], row[1], row[2], row[3], row[4], row[5],
        )
        if mv != model_version:
            continue
        model_rows += 1
        dated = isinstance(as_of_date, str) and as_of_date != ""
        if dated:
            ledger_dates_set.add(as_of_date)
        if record_type == "decision":
            if dated:
                decision_by_date[as_of_date] = decision_by_date.get(as_of_date, 0) + 1
        elif record_type == "missed":
            if dated:
                missed_by_date[as_of_date] = missed_by_date.get(as_of_date, 0) + 1
        else:
            other_rows += 1

    ledger_dates = sorted(ledger_dates_set)
    decision_dates = sorted(decision_by_date)
    missed_dates = sorted(missed_by_date)
    mixed_dates = sorted(set(decision_dates) & set(missed_dates))
    observed_set = set(decision_dates) | set(missed_dates)

    report["model_version_rows"] = model_rows
    report["decision_rows"] = sum(decision_by_date.values())
    report["missed_rows"] = sum(missed_by_date.values())
    report["decision_rows_by_date"] = {d: decision_by_date[d] for d in decision_dates}
    report["missed_rows_by_date"] = {d: missed_by_date[d] for d in missed_dates}
    report["ledger_dates"] = ledger_dates
    report["decision_dates"] = decision_dates
    report["missed_dates"] = missed_dates
    report["mixed_dates"] = mixed_dates
    report["observed_days"] = len(observed_set)
    report["decision_days"] = len(decision_dates)
    report["missed_days"] = len(missed_dates)

    if other_rows:
        notes.append(
            f"unknown_record_type_rows: {other_rows} row(s) for model_version={model_version} "
            f"have a record_type other than decision/missed and are ignored for day counts"
        )
    for date in mixed_dates:
        errors.append(
            f"mixed_record_types: date {date} has both decision and missed records "
            f"for model_version={model_version}"
        )

    data_latest = calendar[-1] if calendar else None
    report["data_latest_trade_date"] = data_latest

    calendar_start = ledger_dates[0] if ledger_dates else None
    end_candidates = [d for d in (data_latest, ledger_dates[-1] if ledger_dates else None) if d]
    calendar_end = max(end_candidates) if end_candidates else None
    report["calendar_start"] = calendar_start
    report["calendar_end"] = calendar_end

    if calendar_start is not None and calendar_end is not None:
        trading_in_range = [d for d in calendar if calendar_start <= d <= calendar_end]
    else:
        trading_in_range = []
    report["trading_dates_in_range"] = trading_in_range
    report["missing_trading_days"] = [d for d in trading_in_range if d not in observed_set]

    streak = 0
    if not ledger_dates:
        notes.append(
            f"no_ledger_dates: no forward_ledger rows for model_version={model_version}; "
            f"streak_days=0"
        )
    elif calendar_start not in trading_in_range:
        if data_latest is None:
            notes.append(
                f"streak_zero: calendar_start {calendar_start} is not in the trading calendar "
                f"proxy because daily_prices has no trade_date rows (or the table is missing); "
                f"streak_days=0"
            )
        else:
            notes.append(
                f"streak_zero: calendar_start {calendar_start} is not in the trading calendar "
                f"proxy (daily_prices latest trade_date is {data_latest}); "
                f"streak_days=0 — sync new data before continuing the observation period"
            )
    else:
        for date in trading_in_range:
            if date in observed_set:
                streak += 1
            else:
                break
    report["streak_days"] = streak

    if data_latest is None:
        if calendar_start is not None:
            notes.append(
                "calendar_empty: daily_prices has no trade_date rows; trading calendar proxy is empty"
            )
    elif calendar_end is not None and data_latest < calendar_end:
        notes.append(
            f"data_stale: daily_prices latest trade_date {data_latest} is earlier than "
            f"calendar_end {calendar_end}; sync new data before continuing the observation period"
        )
    elif ledger_dates:
        notes.append(
            f"calendar_limit: trading calendar proxy ends at daily_prices latest trade_date "
            f"{data_latest}; trading days after it are unknown until new data is synced"
        )


def _finalize(report: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = report["errors"]
    streak = int(report["streak_days"])
    target = int(report["target_days"])
    if errors:
        status = "FAIL"
    elif streak >= target:
        status = "COMPLETE"
    else:
        status = "INCOMPLETE"
    report["status"] = status
    if not errors:
        if status == "COMPLETE":
            report["notes"].append(
                f"observation_complete: streak_days={streak} >= target_days={target}"
            )
        else:
            report["notes"].append(
                f"observation_incomplete: streak_days={streak} < target_days={target}"
            )
    report["checked_at"] = datetime.now(TAIPEI_TZ).isoformat(timespec="seconds")
    return report


def audit_observation(
    db: Path,
    ledger_jsonl: Path,
    ledger_head: Path,
    model_version: str = "v2-baseline",
    target_days: int = DEFAULT_TARGET_DAYS,
) -> dict[str, Any]:
    """Run the read-only P1 observation audit and return the report dict.

    Expected failures (missing database, integrity failure, chain break,
    duplicate keys, mixed dates, verifier failure, ...) are reported through
    ``report["status"] == "FAIL"`` and ``report["errors"]``; the function does
    not raise for them.
    """
    report = _empty_report(db, ledger_jsonl, ledger_head, model_version, target_days)
    errors: list[str] = report["errors"]
    notes: list[str] = report["notes"]

    ledger_rows: list[tuple] | None = None
    calendar: list[str] = []
    tables: set[str] = set()
    conn: sqlite3.Connection | None = None

    if not db.is_file():
        errors.append(f"db_missing: database file not found: {db}")
    else:
        wal = _sidecar(db, "-wal")
        shm = _sidecar(db, "-shm")
        try:
            if wal.is_file() and wal.stat().st_size > 0:
                notes.append(
                    f"wal_present: non-empty {wal.name} next to the database is not read with "
                    f"mode=ro&immutable=1; close writers and checkpoint before auditing"
                )
            if shm.is_file():
                notes.append(
                    f"shm_present: {shm.name} exists next to the database; a writer may be active"
                )
        except OSError:
            pass
        # Read-only SQLite URI; immutable=1 stops SQLite from creating -shm / -wal
        # sidecar files next to the database (nothing is written).
        uri = f"file:{quote(str(db.resolve()))}?mode=ro&immutable=1"
        try:
            conn = sqlite3.connect(uri, uri=True)
        except sqlite3.Error as exc:
            errors.append(f"db_open_failed: {exc}")
            conn = None

    if conn is not None:
        try:
            integrity: list[str] | None
            try:
                integrity = _integrity_check(conn)
            except sqlite3.Error as exc:
                errors.append(f"db_open_failed: cannot read database: {exc}")
                integrity = None
            if integrity is not None:
                if integrity == ["ok"]:
                    report["integrity_check"] = "ok"
                else:
                    text = "; ".join(integrity)[:500]
                    report["integrity_check"] = text
                    errors.append(f"integrity_check_failed: {text}")

            if report["integrity_check"] == "ok":
                try:
                    tables = _table_names(conn)
                except sqlite3.Error as exc:
                    errors.append(f"db_read_failed: {exc}")
                    tables = set()

                if "forward_ledger" not in tables:
                    errors.append(
                        "forward_ledger_missing: database has no forward_ledger table"
                    )
                else:
                    try:
                        ledger_rows = _read_ledger_rows(conn)
                    except sqlite3.Error as exc:
                        errors.append(f"forward_ledger_read_failed: {exc}")
                        ledger_rows = None

                if ledger_rows is not None:
                    head_sha, chain_errors = _check_sqlite_chain(ledger_rows)
                    report["sqlite_rows"] = len(ledger_rows)
                    report["sqlite_head_sha256"] = head_sha
                    report["sqlite_chain_ok"] = not chain_errors
                    errors.extend(chain_errors)
                    try:
                        dups = _duplicate_keys(conn, model_version)
                    except sqlite3.Error as exc:
                        errors.append(f"duplicate_key_check_failed: {exc}")
                        dups = []
                    report["duplicate_keys"] = dups
                    report["duplicate_key_count"] = len(dups)
                    for dup in dups:
                        errors.append(
                            f"duplicate_unique_key: (as_of_date={dup['as_of_date']}, "
                            f"model_version={dup['model_version']}, "
                            f"horizon_days={dup['horizon_days']}, ticker={dup['ticker']}) "
                            f"count={dup['count']}"
                        )

                try:
                    outcomes_rows, outcomes_by_status, outcome_notes = _outcomes_counts(
                        conn, tables
                    )
                    report["outcomes_rows"] = outcomes_rows
                    report["outcomes_by_status"] = outcomes_by_status
                    notes.extend(outcome_notes)
                except sqlite3.Error as exc:
                    errors.append(f"outcomes_read_failed: {exc}")

                try:
                    calendar, calendar_notes = _trading_calendar(conn, tables)
                    notes.extend(calendar_notes)
                except sqlite3.Error as exc:
                    errors.append(f"daily_prices_read_failed: {exc}")
                    calendar = []
        finally:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    # Existing read-only export verifier (rules untouched).
    verify_report, verify_errors = _run_verifier(ledger_jsonl, ledger_head)
    errors.extend(verify_errors)
    empty_ledger = False
    if verify_report is None:
        report["verify_ok"] = False
    else:
        verify_items = [str(item) for item in (verify_report.get("errors") or [])]
        if len(verify_items) > MAX_REPORTED_VERIFY_ERRORS:
            extra = len(verify_items) - MAX_REPORTED_VERIFY_ERRORS
            report["verify_errors"] = verify_items[:MAX_REPORTED_VERIFY_ERRORS] + [
                f"... ({extra} more verification errors not listed)"
            ]
        else:
            report["verify_errors"] = verify_items
        report["verify_ok"] = verify_report.get("ok") is True
        report["jsonl_rows"] = verify_report.get("line_count")
        report["jsonl_chain_head_sha256"] = verify_report.get("chain_head_sha256")

        if (
            ledger_rows is not None
            and len(ledger_rows) == 0
            and report["jsonl_rows"] == 0
            and _jsonl_has_no_entries(ledger_jsonl)
            and _head_is_empty_or_absent(ledger_head)
        ):
            # Valid "not started yet" state: nothing on either side to verify.
            empty_ledger = True
            report["empty_ledger"] = True
            report["verify_ok"] = True
            report["sqlite_chain_ok"] = True
            report["sqlite_head_sha256"] = None
            report["jsonl_chain_head_sha256"] = None
            prefixes = sorted({item.split(":", 1)[0] for item in verify_items})
            notes.append(
                "empty_ledger: forward_ledger has no rows and the export files contain no "
                "entries; the export verifier reports "
                + (", ".join(prefixes) if prefixes else "no errors")
                + " which are expected for an empty ledger and treated as consistent no-data"
            )
        elif not report["verify_ok"]:
            errors.append(
                "verification_failed: verify_forward_ledger_export.py reported ok=false"
            )
            for item in report["verify_errors"]:
                errors.append(f"verification_error: {item}")

    if empty_ledger:
        report["chains_match"] = True
    elif (
        ledger_rows is not None
        and report["verify_ok"] is True
        and report["sqlite_chain_ok"] is True
    ):
        rows_match = (
            report["sqlite_rows"] is not None
            and report["sqlite_rows"] == report["jsonl_rows"]
        )
        head_match = (
            report["sqlite_head_sha256"] is not None
            and report["sqlite_head_sha256"] == report["jsonl_chain_head_sha256"]
        )
        report["chains_match"] = bool(rows_match and head_match)
        if not rows_match:
            errors.append(
                f"ledger_mismatch: sqlite_rows={report['sqlite_rows']} "
                f"jsonl_rows={report['jsonl_rows']}"
            )
        if not head_match:
            errors.append(
                f"ledger_mismatch: sqlite_head_sha256={report['sqlite_head_sha256']} "
                f"jsonl_chain_head_sha256={report['jsonl_chain_head_sha256']}"
            )
    else:
        report["chains_match"] = False

    if ledger_rows is not None:
        _fill_observation_stats(report, ledger_rows, model_version, calendar)

    return _finalize(report)


def render_report(report: dict[str, Any]) -> str:
    """Serialize the report deterministically (stdout and --report-out share this text)."""
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"must be an integer, got {value!r}") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {parsed}")
    return parsed


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only audit of the P1 forward-ledger observation period: SQLite "
            "chain, JSONL/head verification (via verify_forward_ledger_export.py), "
            "duplicate keys, decision/missed dates, trading-calendar proxy and "
            "COMPLETE / INCOMPLETE / FAIL status. Writes nothing to the inputs."
        )
    )
    parser.add_argument(
        "--db", default="data/tw_gm.sqlite",
        help="SQLite database path, opened read-only (default: data/tw_gm.sqlite)",
    )
    parser.add_argument(
        "--ledger-jsonl", default="ledger/forward_ledger.jsonl",
        help="Canonical forward ledger JSONL (default: ledger/forward_ledger.jsonl)",
    )
    parser.add_argument(
        "--ledger-head", default="ledger/daily_head.json",
        help="Canonical daily head JSON (default: ledger/daily_head.json)",
    )
    parser.add_argument(
        "--model-version", default="v2-baseline",
        help="Model version whose observation days are counted (default: v2-baseline)",
    )
    parser.add_argument(
        "--target-days", type=_positive_int, default=DEFAULT_TARGET_DAYS,
        help="Consecutive observed trading days required for COMPLETE (default: 5, must be >= 1)",
    )
    parser.add_argument(
        "--report-out", default=None,
        help="Optional path to write the JSON report (stdout gets the same text)",
    )
    args = parser.parse_args(argv)
    if not args.model_version or not args.model_version.strip():
        parser.error("--model-version must be a non-empty string")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    report = audit_observation(
        Path(args.db),
        Path(args.ledger_jsonl),
        Path(args.ledger_head),
        args.model_version,
        args.target_days,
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
    return 1 if report["status"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
