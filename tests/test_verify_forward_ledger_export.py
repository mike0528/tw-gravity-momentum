"""Tests for scripts/verify_forward_ledger_export.py (stdlib-only export verifier).

All fixtures are synthetic files under ``tmp_path``; tests never read the old
workspace or the network.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "verify_forward_ledger_export.py"
GENESIS = "0" * 64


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


def _write_case(
    tmp_path: Path,
    *,
    payloads: list[dict] | None = None,
    entries: list[dict] | None = None,
    head: dict | None = None,
) -> tuple[Path, Path]:
    if entries is None:
        entries = _build_entries(payloads if payloads is not None else _default_payloads())
    jsonl = tmp_path / "forward_ledger.jsonl"
    head_path = tmp_path / "daily_head.json"
    _write_jsonl(jsonl, entries)
    _write_head(head_path, head if head is not None else _make_head(entries))
    return jsonl, head_path


def _run_cli(jsonl: Path, head: Path, json_out: Path | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPT), "--jsonl", str(jsonl), "--head", str(head)]
    if json_out is not None:
        cmd += ["--json-out", str(json_out)]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")


def _report(proc: subprocess.CompletedProcess) -> dict:
    return json.loads(proc.stdout)


def _errors_starting(report: dict, prefix: str) -> list[str]:
    return [e for e in report["errors"] if e.startswith(prefix)]


def _load_script_module():
    spec = importlib.util.spec_from_file_location("verify_forward_ledger_export", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Positive / contract tests
# ---------------------------------------------------------------------------


def test_positive_synthetic_ledger_passes_and_json_out_matches_stdout(tmp_path):
    entries = _build_entries(_default_payloads())
    jsonl, head = _write_case(tmp_path, entries=entries)
    json_out = tmp_path / "report.json"

    proc = _run_cli(jsonl, head, json_out)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["ok"] is True
    assert report["error_count"] == 0
    assert report["errors"] == []
    assert report["line_count"] == 6
    assert report["parsed_entry_count"] == 6
    assert report["head_matches"] is True
    assert report["unique_key_count"] == 6
    assert report["duplicate_key_count"] == 0
    assert report["duplicate_keys"] == []
    assert report["chain_head_sha256"] == entries[-1]["entry_sha256"]
    assert report["jsonl_bytes"] == jsonl.stat().st_size
    assert report["jsonl_sha256"] == hashlib.sha256(jsonl.read_bytes()).hexdigest()
    assert report["head_bytes"] == head.stat().st_size
    assert report["head_sha256"] == hashlib.sha256(head.read_bytes()).hexdigest()
    assert report["counts_by_as_of_date"] == {"2026-12-22": 6}
    assert report["counts_by_model_version"] == {"v2-baseline": 6}
    assert report["counts_by_horizon_days"] == {"20": 2, "60": 2, "252": 2}
    assert report["counts_by_record_type"] == {"decision": 6}
    assert report["decision_record_count"] == 6
    assert report["recorded_at_violation_count"] == 0
    assert report["cutoff_violation_count"] == 0
    assert report["time_cutoff_violation_count"] == 0
    assert report["v2_baseline_record_count"] == 6
    assert set(report["v2_baseline_nonnull_fields"]) == {
        "module_g", "module_f", "module_dp_a", "module_b",
        "module_t", "module_m", "module_e", "score_h",
    }
    assert all(v == 0 for v in report["v2_baseline_nonnull_fields"].values())
    assert report["v2_baseline_composite_score_invalid_count"] == 0
    assert report["v2_baseline_missed_composite_score_nonnull_count"] == 0
    assert report["v2_baseline_missed_composite_score_missing_count"] == 0
    # AC-2: stdout and --json-out must be identical.
    assert json_out.read_text(encoding="utf-8") == proc.stdout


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


def test_hash_rule_matches_existing_ledger_module():
    from tw_gm.validation.ledger import _canonical, _entry_hash

    script_module = _load_script_module()
    payload = _make_payload()
    assert script_module.entry_hash(payload, GENESIS) == _entry_hash(payload, GENESIS)
    expected_bytes = _canonical({"payload": payload, "previous_sha256": GENESIS})
    assert script_module.canonical_bytes({"payload": payload, "previous_sha256": GENESIS}) == expected_bytes


def _missed_payload(
    *,
    as_of_date: str = "2026-12-22",
    recorded_at: str = "2026-12-22T10:15:00+08:00",
    composite_score: object = None,
    **overrides: object,
) -> dict:
    """v2-baseline missed payload in the real writer format (composite_score=None)."""
    return _make_payload(
        as_of_date=as_of_date,
        horizon_days=0,
        ticker="__MISSED__",
        record_type="missed",
        recorded_at=recorded_at,
        tw_data_cutoff=None,
        us_data_cutoff=None,
        composite_score=composite_score,
        **overrides,
    )


def test_missed_record_not_subject_to_decision_time_and_cutoff_rules(tmp_path):
    payloads = [
        _missed_payload(
            recorded_at="2026-12-22T10:15:00+08:00",
            composite_score=None,
        )
    ]
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries)

    proc = _run_cli(jsonl, head)

    assert proc.returncode == 0, proc.stdout
    report = _report(proc)
    assert report["ok"] is True
    assert report["errors"] == []
    assert report["counts_by_record_type"] == {"missed": 1}
    assert report["decision_record_count"] == 0
    assert report["recorded_at_violation_count"] == 0
    assert report["cutoff_violation_count"] == 0
    assert report["v2_baseline_record_count"] == 1
    assert report["v2_baseline_composite_score_invalid_count"] == 0
    assert report["v2_baseline_missed_composite_score_nonnull_count"] == 0
    assert report["v2_baseline_missed_composite_score_missing_count"] == 0


def test_v2_baseline_missed_with_null_composite_score_passes(tmp_path):
    # Decision + real-writer-format missed (composite_score=None) in one ledger.
    payloads = [
        _make_payload(as_of_date="2026-12-21", recorded_at="2026-12-21T08:04:58+08:00",
                      tw_data_cutoff="2026-12-18", us_data_cutoff="2026-12-18"),
        _missed_payload(as_of_date="2026-12-22", recorded_at="2026-12-22T10:15:00+08:00"),
    ]
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries)

    proc = _run_cli(jsonl, head)

    assert proc.returncode == 0, proc.stdout
    report = _report(proc)
    assert report["ok"] is True
    assert report["error_count"] == 0
    assert report["errors"] == []
    assert report["counts_by_record_type"] == {"decision": 1, "missed": 1}
    assert report["decision_record_count"] == 1
    assert report["v2_baseline_record_count"] == 2
    assert report["v2_baseline_composite_score_invalid_count"] == 0
    assert report["v2_baseline_missed_composite_score_nonnull_count"] == 0
    assert report["v2_baseline_missed_composite_score_missing_count"] == 0
    assert all(v == 0 for v in report["v2_baseline_nonnull_fields"].values())


@pytest.mark.parametrize("value", [0.0, 1.0, -0.25, 0, 1, False, True, "0.5", [], {}])
def test_v2_baseline_missed_with_nonnull_composite_score_rejected(tmp_path, value):
    payloads = [_missed_payload(composite_score=value)]
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries)

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["v2_baseline_missed_composite_score_nonnull_count"] == 1
    assert report["v2_baseline_missed_composite_score_missing_count"] == 0
    # missed null-composite rule must not leak into the decision counter.
    assert report["v2_baseline_composite_score_invalid_count"] == 0
    errors = _errors_starting(report, "v2_baseline_missed_composite_score_nonnull: line 1")
    assert errors
    assert f"got {value!r}" in errors[0]
    assert not _errors_starting(report, "v2_baseline_composite_score_invalid")
    assert not _errors_starting(report, "v2_baseline_missed_composite_score_missing")


def test_v2_baseline_missed_missing_composite_score_key_rejected(tmp_path):
    # TASK-20261227-009: a missed payload that omits the composite_score key
    # entirely must not be treated as null (payload.get would hide it).
    payload = _missed_payload()
    del payload["composite_score"]
    assert "composite_score" not in payload
    entries = _build_entries([payload])
    jsonl, head = _write_case(tmp_path, entries=entries)

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["v2_baseline_missed_composite_score_missing_count"] == 1
    assert report["v2_baseline_composite_score_invalid_count"] == 0
    assert report["v2_baseline_missed_composite_score_nonnull_count"] == 0
    errors = _errors_starting(report, "v2_baseline_missed_composite_score_missing: line 1")
    assert errors
    assert "composite_score key must be present and null for v2-baseline" in errors[0]
    assert not _errors_starting(report, "v2_baseline_composite_score_invalid")
    assert not _errors_starting(report, "v2_baseline_missed_composite_score_nonnull")


def test_v2_baseline_decision_missing_composite_score_key_still_invalid(tmp_path):
    # The decision rule is unchanged: a missing key reads as None -> invalid.
    payload = _make_payload(record_type="decision")
    del payload["composite_score"]
    entries = _build_entries([payload])
    jsonl, head = _write_case(tmp_path, entries=entries)

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["v2_baseline_composite_score_invalid_count"] == 1
    assert report["v2_baseline_missed_composite_score_nonnull_count"] == 0
    assert report["v2_baseline_missed_composite_score_missing_count"] == 0
    assert _errors_starting(report, "v2_baseline_composite_score_invalid: line 1")
    assert not _errors_starting(report, "v2_baseline_missed_composite_score_missing")
    assert not _errors_starting(report, "v2_baseline_missed_composite_score_nonnull")


def test_v2_baseline_missed_still_requires_null_module_fields(tmp_path):
    payloads = [_missed_payload(module_g=0.1, score_h=1.0)]
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries)

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["v2_baseline_missed_composite_score_nonnull_count"] == 0
    assert report["v2_baseline_nonnull_fields"]["module_g"] == 1
    assert report["v2_baseline_nonnull_fields"]["score_h"] == 1
    assert _errors_starting(report, "v2_baseline_nonnull_field: line 1: field module_g")
    assert _errors_starting(report, "v2_baseline_nonnull_field: line 1: field score_h")


def test_recorded_at_on_other_date_is_not_flagged_for_0900_rule(tmp_path):
    # SPEC §7 only restricts records whose recorded_at local date == as_of_date.
    payloads = _default_payloads()
    payloads[0]["recorded_at"] = "2026-12-21T15:30:00+08:00"
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries)

    proc = _run_cli(jsonl, head)

    assert proc.returncode == 0, proc.stdout
    assert _report(proc)["recorded_at_violation_count"] == 0


# ---------------------------------------------------------------------------
# Negative tests (each must exit non-zero and explain the reason in errors)
# ---------------------------------------------------------------------------


def test_payload_tampered_detected(tmp_path):
    entries = _build_entries(_default_payloads())
    # Tamper payload AFTER hashing (entry_sha256 left untouched).
    entries[2]["payload"]["composite_score"] = 0.999999
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert _errors_starting(report, "entry_hash_mismatch: line 3")
    assert not _errors_starting(report, "chain_break")


def test_previous_sha256_chain_break_detected(tmp_path):
    entries = _build_entries(_default_payloads())
    # Re-link entry 3 to a wrong previous hash and recompute its own hash so only
    # the chain linkage is wrong (no payload tampering).
    wrong_prev = "f" * 64
    entries[2]["previous_sha256"] = wrong_prev
    entries[2]["entry_sha256"] = _canonical_entry_hash(entries[2]["payload"], wrong_prev)
    # Entry 4 still points at the old entry-3 hash -> chain break at lines 3 and 4.
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert _errors_starting(report, "chain_break: line 3")
    assert _errors_starting(report, "chain_break: line 4")
    assert not _errors_starting(report, "entry_hash_mismatch")


def test_first_entry_genesis_previous_sha256_required(tmp_path):
    entries = _build_entries(_default_payloads())
    wrong_prev = "1" * 64
    entries[0]["previous_sha256"] = wrong_prev
    entries[0]["entry_sha256"] = _canonical_entry_hash(entries[0]["payload"], wrong_prev)
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert _errors_starting(report, "chain_genesis_mismatch: line 1")


def test_duplicate_unique_key_with_different_data_version(tmp_path):
    payloads = _default_payloads()
    # Same (as_of_date, model_version, horizon_days, ticker) but different
    # data_version / recorded_at -> must still be treated as a duplicate key.
    payloads.append(
        _make_payload(
            horizon_days=20,
            ticker="2330",
            data_version="sqlite-ffffffffffff",
            recorded_at="2026-12-22T08:04:59+08:00",
        )
    )
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["unique_key_count"] == 6
    assert report["duplicate_key_count"] == 1
    assert len(report["duplicate_keys"]) == 1
    dup = report["duplicate_keys"][0]
    assert dup["as_of_date"] == "2026-12-22"
    assert dup["model_version"] == "v2-baseline"
    assert dup["horizon_days"] == 20
    assert dup["ticker"] == "2330"
    assert dup["count"] == 2
    assert dup["lines"] == [1, 7]
    assert _errors_starting(report, "duplicate_key:")


def test_head_total_entries_mismatch(tmp_path):
    entries = _build_entries(_default_payloads())
    head = _make_head(entries, total_entries=len(entries) + 1)
    jsonl, head_path = _write_case(tmp_path, entries=entries, head=head)

    proc = _run_cli(jsonl, head_path)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["head_matches"] is False
    assert _errors_starting(report, "head_mismatch_total_entries")


def test_head_field_mismatches_detected(tmp_path):
    entries = _build_entries(_default_payloads())
    head = _make_head(
        entries,
        latest_entry_sha256="0" * 64,
        as_of_date="2026-12-21",
        data_version="sqlite-000000000000",
        updated_at="2026-12-22T08:00:00+08:00",
    )
    jsonl, head_path = _write_case(tmp_path, entries=entries, head=head)

    proc = _run_cli(jsonl, head_path)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["head_matches"] is False
    assert _errors_starting(report, "head_mismatch_latest_entry_sha256")
    assert _errors_starting(report, "head_mismatch_as_of_date")
    assert _errors_starting(report, "head_mismatch_data_version")
    assert _errors_starting(report, "head_mismatch_updated_at")
    assert not _errors_starting(report, "head_mismatch_total_entries")
    assert not _errors_starting(report, "head_mismatch_model_version")
    assert not _errors_starting(report, "head_mismatch_record_type")


def test_head_not_object_detected(tmp_path):
    entries = _build_entries(_default_payloads())
    jsonl, head_path = _write_case(tmp_path, entries=entries, head=[])

    proc = _run_cli(jsonl, head_path)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["head_matches"] is False
    assert _errors_starting(report, "head_not_object")


def test_v2_baseline_nonnull_module_fields_detected(tmp_path):
    payloads = _default_payloads()
    payloads[1]["module_g"] = 0.25
    payloads[1]["score_h"] = 1.0
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["v2_baseline_nonnull_fields"]["module_g"] == 1
    assert report["v2_baseline_nonnull_fields"]["score_h"] == 1
    assert report["v2_baseline_nonnull_fields"]["module_f"] == 0
    assert _errors_starting(report, "v2_baseline_nonnull_field: line 2: field module_g")
    assert _errors_starting(report, "v2_baseline_nonnull_field: line 2: field score_h")


def test_v2_baseline_composite_score_must_be_numeric(tmp_path):
    payloads = _default_payloads()
    payloads[0]["composite_score"] = None
    payloads[1]["composite_score"] = True
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["v2_baseline_composite_score_invalid_count"] == 2
    assert report["v2_baseline_missed_composite_score_nonnull_count"] == 0
    assert _errors_starting(report, "v2_baseline_composite_score_invalid: line 1")
    assert _errors_starting(report, "v2_baseline_composite_score_invalid: line 2")
    assert not _errors_starting(report, "v2_baseline_missed_composite_score_nonnull")


@pytest.mark.parametrize("value", [None, True, False, "0.512345", [0.5], {"v": 0.5}])
def test_v2_baseline_decision_composite_score_non_numeric_rejected(tmp_path, value):
    payloads = [_make_payload(record_type="decision", composite_score=value)]
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries)

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["v2_baseline_composite_score_invalid_count"] == 1
    assert report["v2_baseline_missed_composite_score_nonnull_count"] == 0
    errors = _errors_starting(report, "v2_baseline_composite_score_invalid: line 1")
    assert errors
    assert f"got {value!r}" in errors[0]
    assert not _errors_starting(report, "v2_baseline_missed_composite_score_nonnull")


@pytest.mark.parametrize("recorded_at", ["2026-12-22T09:00:00+08:00", "2026-12-22T09:30:00+08:00"])
def test_decision_recorded_at_at_or_after_0900_detected(tmp_path, recorded_at):
    payloads = _default_payloads()
    payloads[0]["recorded_at"] = recorded_at
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["recorded_at_violation_count"] == 1
    assert report["time_cutoff_violation_count"] == 1
    assert _errors_starting(report, "recorded_at_not_before_0900: line 1")


@pytest.mark.parametrize(
    "recorded_at",
    [
        "2026-12-22T08:04:58",          # naive (no timezone)
        "2026-12-22T08:04:58+00:00",    # UTC, not +08:00
        "2026-12-22T08:04:58+09:00",    # wrong offset
    ],
)
def test_decision_recorded_at_wrong_timezone_detected(tmp_path, recorded_at):
    payloads = _default_payloads()
    payloads[0]["recorded_at"] = recorded_at
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["recorded_at_violation_count"] == 1
    assert _errors_starting(report, "recorded_at_tz_invalid: line 1")


def test_decision_cutoff_violations_detected(tmp_path):
    payloads = _default_payloads()
    payloads[0]["tw_data_cutoff"] = "2026-12-22"  # equal to as_of_date -> violation
    payloads[1]["us_data_cutoff"] = "2026-12-23"  # after as_of_date -> violation
    payloads[2]["tw_data_cutoff"] = None          # missing -> violation
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["cutoff_violation_count"] == 3
    assert _errors_starting(report, "tw_data_cutoff_violation: line 1")
    assert _errors_starting(report, "us_data_cutoff_violation: line 2")
    assert _errors_starting(report, "tw_data_cutoff_violation: line 3")


def test_invalid_record_type_detected(tmp_path):
    payloads = _default_payloads()
    payloads[0]["record_type"] = "outcome"
    entries = _build_entries(payloads)
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert _errors_starting(report, "invalid_record_type: line 1")


def test_invalid_entry_structure_extra_outer_key(tmp_path):
    entries = _build_entries(_default_payloads())
    entries[0]["extra"] = "unexpected"
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert _errors_starting(report, "invalid_entry_structure: line 1")


def test_blank_line_and_missing_trailing_newline_detected(tmp_path):
    entries = _build_entries(_default_payloads())
    jsonl, head = _write_case(tmp_path, entries=entries, head=_make_head(entries))
    lines = jsonl.read_text(encoding="utf-8").splitlines()
    # Insert a blank line after line 2 and drop the trailing newline.
    mutated = lines[0] + "\n" + "\n" + lines[1] + "\n" + "\n".join(lines[2:])
    jsonl.write_text(mutated, encoding="utf-8")

    proc = _run_cli(jsonl, head)

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert _errors_starting(report, "blank_line: line 2")
    assert _errors_starting(report, "jsonl_missing_trailing_newline")
    assert report["line_count"] == 7  # 6 entries + 1 blank line


def test_missing_input_files_exit_nonzero(tmp_path):
    proc = _run_cli(tmp_path / "missing.jsonl", tmp_path / "missing_head.json")

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert _errors_starting(report, "jsonl_missing:")
    assert _errors_starting(report, "head_missing:")
