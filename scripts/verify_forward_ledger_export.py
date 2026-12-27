#!/usr/bin/env python3
"""Read-only verifier for exported P1 forward-ledger files (JSONL + daily_head.json).

This tool is intentionally **stdlib-only** so it can be re-run without a project
virtualenv, pandas, or the SQLite database. It verifies the *export files* only:

- canonical entry hash chain (same rule as ``tw_gm.validation.ledger._entry_hash``:
  ``sha256(canonical_json({"payload": payload, "previous_sha256": previous}))``);
- unique key ``(as_of_date, model_version, horizon_days, ticker)`` without
  ``data_version`` / ``data_sha256`` (hash/version columns are record fields only);
- P1 field / time / cutoff contract (v2-baseline null v4 module fields;
  v2-baseline ``decision`` ``composite_score`` is a finite number while
  v2-baseline ``missed`` ``composite_score`` key must be present and null;
  decision ``recorded_at`` before 09:00 +08:00, TW/US cutoff dates);
- consistency of ``daily_head.json`` with the last JSONL entry and line count.

Inputs are opened read-only. The report is printed to stdout as JSON; with
``--json-out`` the exact same JSON text is written to that path. Exit code is 0
only when every check passes, 1 when any check fails (usage errors exit 2 via
argparse).

Known limit (see task SPEC §7): this verifies the export files, not the SQLite
``forward_ledger`` table.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

GENESIS = "0" * 64
EXPECTED_OUTER_KEYS = {"payload", "previous_sha256", "entry_sha256"}
ALLOWED_RECORD_TYPES = ("decision", "missed")
KEY_FIELDS = ("as_of_date", "model_version", "horizon_days", "ticker")
V2_BASELINE_NULL_FIELDS = (
    "module_g",
    "module_f",
    "module_dp_a",
    "module_b",
    "module_t",
    "module_m",
    "module_e",
    "score_h",
)
HEAD_PAYLOAD_FIELDS = ("as_of_date", "model_version", "data_version", "record_type")
TAIPEI_OFFSET = timedelta(hours=8)
PREMARKET_CUTOFF = time(9, 0)


def canonical_bytes(value: Any) -> bytes:
    """Canonical JSON bytes (must match ``tw_gm.validation.ledger._canonical``)."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")


def entry_hash(payload: dict[str, Any], previous_sha256: str) -> str:
    """Entry hash (must match ``tw_gm.validation.ledger._entry_hash``)."""
    return hashlib.sha256(canonical_bytes({
        "payload": payload,
        "previous_sha256": previous_sha256,
    })).hexdigest()


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _bucket_key(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _file_info(path: Path) -> tuple[dict[str, Any], bytes | None]:
    info: dict[str, Any] = {
        "path": str(path),
        "exists": path.is_file(),
        "bytes": None,
        "sha256": None,
    }
    if not info["exists"]:
        return info, None
    try:
        raw = path.read_bytes()
    except OSError:
        info["exists"] = False
        return info, None
    info["bytes"] = len(raw)
    info["sha256"] = hashlib.sha256(raw).hexdigest()
    return info, raw


def verify_export(jsonl_path: Path, head_path: Path) -> dict[str, Any]:
    """Verify exported JSONL ledger + daily head. Never writes to inputs."""
    errors: list[str] = []

    jsonl_info, jsonl_raw = _file_info(jsonl_path)
    head_info, head_raw = _file_info(head_path)

    line_count = 0
    parsed_entry_count = 0
    decision_count = 0
    v2_baseline_count = 0
    chain_head_sha256: str | None = None
    last_payload: dict[str, Any] | None = None
    last_entry_sha: str | None = None

    counts_by_as_of_date: Counter[str] = Counter()
    counts_by_model_version: Counter[str] = Counter()
    counts_by_horizon_days: Counter[str] = Counter()
    counts_by_record_type: Counter[str] = Counter()

    key_lines: dict[tuple[str, str, int, str], list[int]] = {}
    duplicate_errors: list[str] = []

    recorded_at_violation_count = 0
    cutoff_violation_count = 0
    v2_nonnull_fields: Counter[str] = Counter({f: 0 for f in V2_BASELINE_NULL_FIELDS})
    v2_missing_fields: Counter[str] = Counter({f: 0 for f in V2_BASELINE_NULL_FIELDS})
    v2_composite_invalid_count = 0
    v2_missed_composite_nonnull_count = 0
    v2_missed_composite_missing_count = 0

    if jsonl_raw is None:
        errors.append(f"jsonl_missing: cannot read JSONL file {jsonl_path}")
    else:
        try:
            content = jsonl_raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append(f"jsonl_not_utf8: {exc}")
            content = None

        if content is not None:
            if content == "":
                errors.append("jsonl_empty: JSONL file has no entries")
            else:
                if not content.endswith("\n"):
                    errors.append("jsonl_missing_trailing_newline: JSONL must end with a newline")
                lines = content.splitlines()
                line_count = len(lines)

                # None means chain continuity is unknown (previous line unparseable).
                expected_prev: str | None = GENESIS
                seen_entry = False

                for idx, line in enumerate(lines, 1):
                    if not line.strip():
                        errors.append(f"blank_line: line {idx} is blank")
                        expected_prev = None
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError as exc:
                        errors.append(f"invalid_json: line {idx}: {exc}")
                        expected_prev = None
                        continue
                    if not isinstance(entry, dict) or set(entry.keys()) != EXPECTED_OUTER_KEYS:
                        got = sorted(entry.keys()) if isinstance(entry, dict) else type(entry).__name__
                        errors.append(
                            f"invalid_entry_structure: line {idx}: outer keys must be exactly "
                            f"payload/previous_sha256/entry_sha256, got {got!r}"
                        )
                        expected_prev = None
                        continue
                    payload = entry["payload"]
                    prev_field = entry["previous_sha256"]
                    entry_sha = entry["entry_sha256"]
                    if not isinstance(payload, dict):
                        errors.append(f"invalid_entry_structure: line {idx}: payload must be a JSON object")
                        expected_prev = None
                        continue

                    parsed_entry_count += 1

                    # --- hash chain ------------------------------------------------
                    if expected_prev is not None and prev_field != expected_prev:
                        if not seen_entry and expected_prev == GENESIS:
                            errors.append(
                                f"chain_genesis_mismatch: line {idx} previous_sha256 must be 64 zeros, "
                                f"got {prev_field!r}"
                            )
                        else:
                            errors.append(
                                f"chain_break: line {idx} previous_sha256 mismatch "
                                f"(expected {expected_prev}, got {prev_field!r})"
                            )
                    computed_sha = entry_hash(payload, prev_field)
                    if entry_sha != computed_sha:
                        errors.append(
                            f"entry_hash_mismatch: line {idx} entry_sha256 does not match canonical "
                            f"hash of payload+previous_sha256 (expected {computed_sha}, got {entry_sha!r})"
                        )
                    seen_entry = True
                    expected_prev = entry_sha if isinstance(entry_sha, str) else None
                    if isinstance(entry_sha, str):
                        last_entry_sha = entry_sha
                    else:
                        last_entry_sha = None
                    last_payload = payload

                    # --- payload contract -----------------------------------------
                    counts_by_as_of_date[_bucket_key(payload.get("as_of_date"))] += 1
                    counts_by_model_version[_bucket_key(payload.get("model_version"))] += 1
                    counts_by_horizon_days[_bucket_key(payload.get("horizon_days"))] += 1
                    counts_by_record_type[_bucket_key(payload.get("record_type"))] += 1

                    key_ok = True
                    for field in KEY_FIELDS:
                        value = payload.get(field)
                        if field == "horizon_days":
                            if not isinstance(value, int) or isinstance(value, bool):
                                key_ok = False
                                errors.append(
                                    f"invalid_key_field: line {idx} horizon_days must be int, got {value!r}"
                                )
                        elif not isinstance(value, str) or not value:
                            key_ok = False
                            errors.append(
                                f"invalid_key_field: line {idx} {field} must be a non-empty string, "
                                f"got {value!r}"
                            )
                    if key_ok:
                        key = (
                            payload["as_of_date"],
                            payload["model_version"],
                            payload["horizon_days"],
                            payload["ticker"],
                        )
                        lines_for_key = key_lines.setdefault(key, [])
                        lines_for_key.append(idx)
                        if len(lines_for_key) == 2:
                            duplicate_errors.append(
                                f"duplicate_key: line {idx} duplicates unique key "
                                f"(as_of_date={key[0]}, model_version={key[1]}, "
                                f"horizon_days={key[2]}, ticker={key[3]}), "
                                f"first seen at line {lines_for_key[0]}"
                            )

                    record_type = payload.get("record_type")
                    if record_type not in ALLOWED_RECORD_TYPES:
                        errors.append(
                            f"invalid_record_type: line {idx}: record_type must be decision or missed, "
                            f"got {record_type!r}"
                        )

                    if payload.get("model_version") == "v2-baseline":
                        v2_baseline_count += 1
                        for field in V2_BASELINE_NULL_FIELDS:
                            if field not in payload:
                                v2_missing_fields[field] += 1
                                errors.append(
                                    f"v2_baseline_missing_field: line {idx}: field {field} must be present "
                                    f"and null for v2-baseline"
                                )
                                continue
                            value = payload[field]
                            if value is not None:
                                v2_nonnull_fields[field] += 1
                                errors.append(
                                    f"v2_baseline_nonnull_field: line {idx}: field {field} must be null "
                                    f"for v2-baseline, got {value!r}"
                                )
                        comp = payload.get("composite_score")
                        if record_type == "missed":
                            # A missed run has no score: the writer stores the
                            # key with a null value; the key itself must exist.
                            if "composite_score" not in payload:
                                v2_missed_composite_missing_count += 1
                                errors.append(
                                    f"v2_baseline_missed_composite_score_missing: line {idx}: "
                                    f"composite_score key must be present and null for v2-baseline"
                                )
                            elif comp is not None:
                                v2_missed_composite_nonnull_count += 1
                                errors.append(
                                    f"v2_baseline_missed_composite_score_nonnull: line {idx}: "
                                    f"composite_score must be null for a v2-baseline missed record, "
                                    f"got {comp!r}"
                                )
                        elif not _is_number(comp):
                            v2_composite_invalid_count += 1
                            errors.append(
                                f"v2_baseline_composite_score_invalid: line {idx}: composite_score must "
                                f"be a finite number (non-null, non-bool) for v2-baseline, got {comp!r}"
                            )

                    if record_type == "decision":
                        decision_count += 1
                        as_of_date = payload.get("as_of_date")
                        recorded_at = payload.get("recorded_at")
                        dt: datetime | None = None
                        tz_ok = False
                        if not isinstance(recorded_at, str) or not recorded_at:
                            recorded_at_violation_count += 1
                            errors.append(
                                f"recorded_at_invalid: line {idx}: recorded_at missing or not a string, "
                                f"got {recorded_at!r}"
                            )
                        else:
                            try:
                                dt = datetime.fromisoformat(recorded_at)
                            except ValueError:
                                dt = None
                            if dt is None or dt.tzinfo is None or dt.utcoffset() != TAIPEI_OFFSET:
                                recorded_at_violation_count += 1
                                errors.append(
                                    f"recorded_at_tz_invalid: line {idx}: recorded_at must carry "
                                    f"+08:00 timezone, got {recorded_at!r}"
                                )
                            else:
                                tz_ok = True
                        if tz_ok and dt is not None:
                            if (
                                isinstance(as_of_date, str)
                                and dt.date().isoformat() == as_of_date
                                and dt.time() >= PREMARKET_CUTOFF
                            ):
                                recorded_at_violation_count += 1
                                errors.append(
                                    f"recorded_at_not_before_0900: line {idx}: recorded_at "
                                    f"{recorded_at} must be before 09:00 on as_of_date {as_of_date}"
                                )
                        cutoff_bad = False
                        for field in ("tw_data_cutoff", "us_data_cutoff"):
                            cutoff = payload.get(field)
                            if not (
                                isinstance(as_of_date, str)
                                and isinstance(cutoff, str)
                                and cutoff < as_of_date
                            ):
                                cutoff_bad = True
                                errors.append(
                                    f"{field}_violation: line {idx}: {field} must be a date string "
                                    f"< as_of_date ({as_of_date!r}), got {cutoff!r}"
                                )
                        if cutoff_bad:
                            cutoff_violation_count += 1

    # Duplicate unique keys (data_version/data_sha256 are not part of the key).
    duplicate_keys = [
        {
            "as_of_date": key[0],
            "model_version": key[1],
            "horizon_days": key[2],
            "ticker": key[3],
            "count": len(line_numbers),
            "lines": list(line_numbers),
        }
        for key, line_numbers in sorted(key_lines.items())
        if len(line_numbers) > 1
    ]
    # Keep duplicate errors in second-occurrence line order.
    errors.extend(duplicate_errors)

    # --- daily_head.json -----------------------------------------------------
    head_errors: list[str] = []
    head: dict[str, Any] | None = None
    if head_raw is None:
        head_errors.append(f"head_missing: cannot read head file {head_path}")
    else:
        try:
            parsed_head = json.loads(head_raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            parsed_head = None
            head_errors.append(f"head_invalid_json: {exc}")
        if parsed_head is not None and not isinstance(parsed_head, dict):
            head_errors.append(
                f"head_not_object: daily_head.json must be a JSON object, got {type(parsed_head).__name__}"
            )
        elif isinstance(parsed_head, dict):
            head = parsed_head

    if head is not None:
        if last_entry_sha is None:
            head_errors.append("head_mismatch_latest_entry_sha256: JSONL has no valid entries to compare")
        elif head.get("latest_entry_sha256") != last_entry_sha:
            head_errors.append(
                f"head_mismatch_latest_entry_sha256: head={head.get('latest_entry_sha256')!r} "
                f"jsonl_last={last_entry_sha!r}"
            )
        if head.get("total_entries") != line_count:
            head_errors.append(
                f"head_mismatch_total_entries: head={head.get('total_entries')!r} "
                f"jsonl_lines={line_count}"
            )
        if last_payload is None:
            head_errors.append("head_mismatch_last_payload: JSONL has no valid payload to compare")
        else:
            for field in HEAD_PAYLOAD_FIELDS:
                if head.get(field) != last_payload.get(field):
                    head_errors.append(
                        f"head_mismatch_{field}: head={head.get(field)!r} "
                        f"jsonl_last={last_payload.get(field)!r}"
                    )
            if head.get("updated_at") != last_payload.get("recorded_at"):
                head_errors.append(
                    f"head_mismatch_updated_at: head={head.get('updated_at')!r} "
                    f"jsonl_last_recorded_at={last_payload.get('recorded_at')!r}"
                )

    head_matches = len(head_errors) == 0
    errors.extend(head_errors)

    return {
        "tool": "verify_forward_ledger_export",
        "ok": len(errors) == 0,
        "error_count": len(errors),
        "errors": errors,
        "jsonl_path": jsonl_info["path"],
        "jsonl_bytes": jsonl_info["bytes"],
        "jsonl_sha256": jsonl_info["sha256"],
        "head_path": head_info["path"],
        "head_bytes": head_info["bytes"],
        "head_sha256": head_info["sha256"],
        "line_count": line_count,
        "parsed_entry_count": parsed_entry_count,
        "chain_head_sha256": last_entry_sha,
        "head_matches": head_matches,
        "unique_key_count": len(key_lines),
        "duplicate_key_count": len(duplicate_keys),
        "duplicate_keys": duplicate_keys,
        "counts_by_as_of_date": dict(counts_by_as_of_date),
        "counts_by_model_version": dict(counts_by_model_version),
        "counts_by_horizon_days": dict(counts_by_horizon_days),
        "counts_by_record_type": dict(counts_by_record_type),
        "decision_record_count": decision_count,
        "recorded_at_violation_count": recorded_at_violation_count,
        "cutoff_violation_count": cutoff_violation_count,
        "time_cutoff_violation_count": recorded_at_violation_count + cutoff_violation_count,
        "v2_baseline_record_count": v2_baseline_count,
        "v2_baseline_nonnull_fields": {f: v2_nonnull_fields[f] for f in V2_BASELINE_NULL_FIELDS},
        "v2_baseline_missing_fields": {f: v2_missing_fields[f] for f in V2_BASELINE_NULL_FIELDS},
        "v2_baseline_composite_score_invalid_count": v2_composite_invalid_count,
        "v2_baseline_missed_composite_score_nonnull_count": v2_missed_composite_nonnull_count,
        "v2_baseline_missed_composite_score_missing_count": v2_missed_composite_missing_count,
    }


def render_report(report: dict[str, Any]) -> str:
    """Serialize the report deterministically (stdout and --json-out share this text)."""
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only verifier for exported P1 forward ledger files "
            "(forward_ledger.jsonl + daily_head.json)."
        )
    )
    parser.add_argument("--jsonl", required=True, help="Path to forward_ledger.jsonl")
    parser.add_argument("--head", required=True, help="Path to daily_head.json")
    parser.add_argument("--json-out", default=None, help="Optional path to write the JSON report")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    report = verify_export(Path(args.jsonl), Path(args.head))
    text = render_report(report)

    write_failed = False
    if args.json_out:
        out_path = Path(args.json_out)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text, encoding="utf-8")
        except OSError as exc:
            write_failed = True
            sys.stderr.write(f"failed to write --json-out {out_path}: {exc}\n")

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
