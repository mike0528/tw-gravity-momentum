#!/usr/bin/env python3
"""Controlled, non-overwriting import of exported P1 forward-ledger files.

Copies an exported ``forward_ledger.jsonl`` + ``daily_head.json`` pair into a
local destination directory (default ``ledger/``) only after the sources have
been verified by the existing read-only verifier
(``scripts/verify_forward_ledger_export.py``) and, when ``--baseline`` is
given, match the committed baseline manifest (``ledger/formal_ledger_baseline.json``).

Safety rules (task TASK-20261226-004 SPEC §3.2):

- sources are opened read-only and never modified;
- destination files are never overwritten: if either destination file already
  exists, the import fails without touching anything;
- files are first written to same-directory temporary files, verified against
  the source sha256, then placed atomically;
- any failure removes temporary files created by this run and rolls back
  destination files created by this run; pre-existing files are never deleted.

The tool is **stdlib-only** so it can run with the project venv or a system
Python. It does not use the network, does not read ``.env`` and does not touch
the SQLite database. The JSON report is printed to stdout; with ``--report-out``
the exact same JSON text is also written to that path. Exit code is 0 only on a
successful import, 1 on any failure (usage errors exit 2 via argparse).

Known limit: this imports the export files only. It does not restore or touch
the SQLite ``forward_ledger`` table.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

TOOL = "import_forward_ledger_export"
VERIFIER_NAME = "verify_forward_ledger_export.py"
JSONL_NAME = "forward_ledger.jsonl"
HEAD_NAME = "daily_head.json"
TAIPEI_TZ = timezone(timedelta(hours=8))


class _DestinationExistsError(RuntimeError):
    """Raised when a destination file already exists (never overwrite)."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _count_lines(raw: bytes) -> int:
    """Line count using the same rule as the verifier (``str.splitlines``)."""
    if not raw:
        return 0
    return raw.count(b"\n") + (0 if raw.endswith(b"\n") else 1)


def _read_source(path: Path, label: str) -> tuple[bytes | None, str | None]:
    """Read a source file read-only. Never creates or modifies files."""
    if not path.is_file():
        return None, f"source_missing: {label} file not found: {path}"
    try:
        return path.read_bytes(), None
    except OSError as exc:
        return None, f"source_unreadable: {label}: {exc}"


def _compare_file_meta(
    kind: str, meta: dict[str, Any], source_path: Path, raw: bytes
) -> list[str]:
    errors: list[str] = []
    declared_name = meta.get("file")
    if isinstance(declared_name, str) and declared_name and declared_name != source_path.name:
        errors.append(
            f"baseline_mismatch: {kind}.file expected {declared_name!r}, "
            f"source file name is {source_path.name!r}"
        )
    expected_bytes = meta.get("bytes")
    if not isinstance(expected_bytes, int) or isinstance(expected_bytes, bool):
        errors.append(
            f"baseline_invalid_structure: {kind}.bytes must be an integer, got {expected_bytes!r}"
        )
    elif expected_bytes != len(raw):
        errors.append(
            f"baseline_mismatch: {kind} bytes expected {expected_bytes}, got {len(raw)}"
        )
    expected_sha = meta.get("sha256")
    if not isinstance(expected_sha, str) or not expected_sha:
        errors.append(
            f"baseline_invalid_structure: {kind}.sha256 must be a non-empty string, "
            f"got {expected_sha!r}"
        )
    elif expected_sha != _sha256(raw):
        errors.append(
            f"baseline_mismatch: {kind} sha256 expected {expected_sha}, got {_sha256(raw)}"
        )
    return errors


def _validate_baseline(
    baseline_path: Path,
    jsonl_path: Path,
    head_path: Path,
    jsonl_raw: bytes,
    head_raw: bytes,
) -> tuple[bool, list[str], dict[str, Any] | None]:
    """Compare sources with the baseline manifest (size / sha256 / line count).

    Returns ``(matches, errors, baseline_dict_or_None)``.
    """
    if not baseline_path.is_file():
        return False, [f"baseline_unreadable: baseline file not found: {baseline_path}"], None
    try:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return False, [f"baseline_unreadable: {exc}"], None
    except json.JSONDecodeError as exc:
        return False, [f"baseline_invalid_json: {exc}"], None
    if not isinstance(baseline, dict):
        return False, ["baseline_invalid_structure: baseline must be a JSON object"], None

    errors: list[str] = []
    jsonl_meta = baseline.get("jsonl")
    head_meta = baseline.get("head")
    if isinstance(jsonl_meta, dict):
        errors.extend(_compare_file_meta("jsonl", jsonl_meta, jsonl_path, jsonl_raw))
        expected_lines = jsonl_meta.get("lines")
        actual_lines = _count_lines(jsonl_raw)
        if not isinstance(expected_lines, int) or isinstance(expected_lines, bool):
            errors.append(
                f"baseline_invalid_structure: jsonl.lines must be an integer, "
                f"got {expected_lines!r}"
            )
        elif expected_lines != actual_lines:
            errors.append(
                f"baseline_mismatch: jsonl lines expected {expected_lines}, got {actual_lines}"
            )
    else:
        errors.append("baseline_invalid_structure: missing 'jsonl' object")

    if isinstance(head_meta, dict):
        errors.extend(_compare_file_meta("head", head_meta, head_path, head_raw))
    else:
        errors.append("baseline_invalid_structure: missing 'head' object")

    return len(errors) == 0, errors, baseline


def _validate_baseline_chain(
    baseline: dict[str, Any], verify_report: dict[str, Any]
) -> list[str]:
    """If the manifest declares a chain head, it must equal the verified head."""
    chain = baseline.get("chain")
    if not isinstance(chain, dict):
        return []
    expected_head = chain.get("head_sha256")
    if not isinstance(expected_head, str) or not expected_head:
        return []
    actual_head = verify_report.get("chain_head_sha256")
    if expected_head != actual_head:
        return [
            f"baseline_mismatch: chain.head_sha256 expected {expected_head}, got {actual_head}"
        ]
    return []


def _run_verifier(
    jsonl_path: Path, head_path: Path
) -> tuple[dict[str, Any] | None, list[str]]:
    """Run the existing read-only verifier with the current Python interpreter."""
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


def _write_temp(dest: Path, data: bytes, temp_paths: list[Path]) -> Path:
    """Write ``data`` to a new same-directory temp file and verify its sha256."""
    base = f".{dest.name}.tmp-{os.getpid()}"
    for attempt in range(100):
        tmp = dest.with_name(base if attempt == 0 else f"{base}-{attempt}")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue
        temp_paths.append(tmp)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if _sha256(tmp.read_bytes()) != _sha256(data):
            raise OSError(f"temporary file sha256 mismatch: {tmp}")
        return tmp
    raise OSError(f"could not allocate a temporary file for {dest}")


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


def _rollback(placed: list[Path]) -> None:
    """Remove destination files created by this run (pre-existing ones are never touched)."""
    for path in reversed(placed):
        try:
            if os.path.lexists(path):
                path.unlink()
        except OSError:
            pass


def _clear_dest_fields(report: dict[str, Any]) -> None:
    for key in ("jsonl", "head"):
        report[key]["dest_bytes"] = None
        report[key]["dest_sha256"] = None


def import_export(
    jsonl_path: Path,
    head_path: Path,
    dest_dir: Path,
    baseline_path: Path | None = None,
) -> dict[str, Any]:
    """Run the controlled import and return the report dict (never raises on expected failures)."""
    dest_jsonl = dest_dir / JSONL_NAME
    dest_head = dest_dir / HEAD_NAME
    report: dict[str, Any] = {
        "tool": TOOL,
        "ok": False,
        "imported_at": None,
        "dest_dir": str(dest_dir),
        "baseline_path": str(baseline_path) if baseline_path is not None else None,
        "baseline_matches": None,
        "jsonl": {
            "source_path": str(jsonl_path),
            "dest_path": str(dest_jsonl),
            "source_bytes": None,
            "source_sha256": None,
            "dest_bytes": None,
            "dest_sha256": None,
        },
        "head": {
            "source_path": str(head_path),
            "dest_path": str(dest_head),
            "source_bytes": None,
            "source_sha256": None,
            "dest_bytes": None,
            "dest_sha256": None,
        },
        "line_count": None,
        "chain_head_sha256": None,
        "verification": None,
        "errors": [],
    }
    errors: list[str] = []

    def finish() -> dict[str, Any]:
        report["errors"] = list(errors)
        report["ok"] = not errors
        if report["ok"]:
            report["imported_at"] = datetime.now(TAIPEI_TZ).isoformat(timespec="seconds")
        return report

    # 1. Read sources read-only.
    jsonl_raw, jsonl_err = _read_source(jsonl_path, "jsonl")
    head_raw, head_err = _read_source(head_path, "head")
    for err in (jsonl_err, head_err):
        if err:
            errors.append(err)
    if jsonl_raw is None or head_raw is None:
        return finish()
    source_jsonl_sha = _sha256(jsonl_raw)
    source_head_sha = _sha256(head_raw)
    report["jsonl"].update({"source_bytes": len(jsonl_raw), "source_sha256": source_jsonl_sha})
    report["head"].update({"source_bytes": len(head_raw), "source_sha256": source_head_sha})

    # 2. Baseline manifest check (optional argument; required for the formal import).
    baseline: dict[str, Any] | None = None
    if baseline_path is not None:
        matches, baseline_errors, baseline = _validate_baseline(
            baseline_path, jsonl_path, head_path, jsonl_raw, head_raw
        )
        report["baseline_matches"] = matches
        errors.extend(baseline_errors)
        if errors:
            return finish()

    # 3. Verify sources with the existing read-only verifier (rules untouched).
    verify_report, verify_errors = _run_verifier(jsonl_path, head_path)
    if verify_report is not None:
        report["line_count"] = verify_report.get("line_count")
        report["chain_head_sha256"] = verify_report.get("chain_head_sha256")
        report["verification"] = {
            "ok": verify_report.get("ok"),
            "error_count": verify_report.get("error_count"),
            "head_matches": verify_report.get("head_matches"),
            "line_count": verify_report.get("line_count"),
            "unique_key_count": verify_report.get("unique_key_count"),
            "duplicate_key_count": verify_report.get("duplicate_key_count"),
            "chain_head_sha256": verify_report.get("chain_head_sha256"),
        }
    errors.extend(verify_errors)
    if verify_report is None:
        return finish()
    if verify_report.get("ok") is not True:
        errors.append(
            "verification_failed: verify_forward_ledger_export.py reported ok=false"
        )
        for item in verify_report.get("errors") or []:
            errors.append(f"verification_error: {item}")
        return finish()

    # 3b. If the baseline declares a chain head, it must match the verified one.
    if baseline is not None:
        chain_errors = _validate_baseline_chain(baseline, verify_report)
        if chain_errors:
            report["baseline_matches"] = False
            errors.extend(chain_errors)
            return finish()

    # 4. Refuse to overwrite existing destination files (either or both).
    if dest_dir.exists() and not dest_dir.is_dir():
        errors.append(
            f"destination_dir_invalid: {dest_dir} exists and is not a directory"
        )
        return finish()
    existing = [p for p in (dest_jsonl, dest_head) if os.path.lexists(p)]
    if existing:
        for path in existing:
            errors.append(f"destination_exists: refusing to overwrite {path}")
        return finish()

    # 5. Write temp files, verify hashes, then place atomically.
    temp_paths: list[Path] = []
    placed: list[Path] = []
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        tmp_jsonl = _write_temp(dest_jsonl, jsonl_raw, temp_paths)
        tmp_head = _write_temp(dest_head, head_raw, temp_paths)
        _place_without_overwrite(tmp_jsonl, dest_jsonl)
        placed.append(dest_jsonl)
        _place_without_overwrite(tmp_head, dest_head)
        placed.append(dest_head)

        dest_jsonl_raw = dest_jsonl.read_bytes()
        dest_head_raw = dest_head.read_bytes()
        report["jsonl"].update(
            {"dest_bytes": len(dest_jsonl_raw), "dest_sha256": _sha256(dest_jsonl_raw)}
        )
        report["head"].update(
            {"dest_bytes": len(dest_head_raw), "dest_sha256": _sha256(dest_head_raw)}
        )
        if report["jsonl"]["dest_sha256"] != source_jsonl_sha:
            raise OSError("destination jsonl sha256 does not match source after import")
        if report["head"]["dest_sha256"] != source_head_sha:
            raise OSError("destination head sha256 does not match source after import")
    except _DestinationExistsError as exc:
        errors.append(f"destination_exists: refusing to overwrite {exc}")
        _rollback(placed)
        _clear_dest_fields(report)
        return finish()
    except Exception as exc:  # noqa: BLE001 - any failure must roll back and report
        errors.append(f"import_failed: {exc}")
        _rollback(placed)
        _clear_dest_fields(report)
        return finish()
    finally:
        for tmp in temp_paths:
            try:
                if os.path.lexists(tmp):
                    tmp.unlink()
            except OSError:
                pass

    return finish()


def render_report(report: dict[str, Any]) -> str:
    """Serialize the report deterministically (stdout and --report-out share this text)."""
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Controlled import of exported P1 forward ledger files "
            "(forward_ledger.jsonl + daily_head.json) into a local directory. "
            "Sources are verified read-only and existing destination files are never overwritten."
        )
    )
    parser.add_argument(
        "--jsonl", required=True, help="Source path to forward_ledger.jsonl (read-only)"
    )
    parser.add_argument(
        "--head", required=True, help="Source path to daily_head.json (read-only)"
    )
    parser.add_argument(
        "--dest-dir", default="ledger", help="Destination directory (default: ledger)"
    )
    parser.add_argument(
        "--baseline",
        default=None,
        help=(
            "Optional baseline manifest (ledger/formal_ledger_baseline.json); "
            "required for the formal import"
        ),
    )
    parser.add_argument(
        "--report-out", default=None, help="Optional path to write the JSON import report"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    report = import_export(
        Path(args.jsonl),
        Path(args.head),
        Path(args.dest_dir),
        Path(args.baseline) if args.baseline else None,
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
