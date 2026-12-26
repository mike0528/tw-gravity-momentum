"""Tests for scripts/import_forward_ledger_export.py (controlled ledger import CLI).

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
from datetime import datetime, timedelta
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "import_forward_ledger_export.py"
BASELINE = REPO_ROOT / "ledger" / "formal_ledger_baseline.json"
GENESIS = "0" * 64


# ---------------------------------------------------------------------------
# Synthetic export helpers (same entry/hash rules as the verifier fixtures)
# ---------------------------------------------------------------------------


def _canonical_entry_hash(payload: dict, previous_sha256: str) -> str:
    blob = json.dumps(
        {"payload": payload, "previous_sha256": previous_sha256},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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
    directory: Path,
    *,
    payloads: list[dict] | None = None,
    entries: list[dict] | None = None,
    head: dict | None = None,
) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    if entries is None:
        entries = _build_entries(payloads if payloads is not None else _default_payloads())
    jsonl = directory / "forward_ledger.jsonl"
    head_path = directory / "daily_head.json"
    _write_jsonl(jsonl, entries)
    _write_head(head_path, head if head is not None else _make_head(entries))
    return jsonl, head_path


def _make_baseline(jsonl: Path, head: Path, entries: list[dict]) -> dict:
    jraw = jsonl.read_bytes()
    hraw = head.read_bytes()
    return {
        "schema_version": 1,
        "source": "synthetic_test_fixture",
        "jsonl": {
            "file": jsonl.name,
            "bytes": len(jraw),
            "sha256": _sha256(jraw),
            "lines": len(entries),
        },
        "head": {
            "file": head.name,
            "bytes": len(hraw),
            "sha256": _sha256(hraw),
        },
        "chain": {
            "head_sha256": entries[-1]["entry_sha256"],
            "unique_key_count": len(entries),
            "duplicate_key_count": 0,
        },
    }


def _write_baseline(path: Path, baseline: object) -> None:
    path.write_text(
        json.dumps(baseline, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _baseline_case(tmp_path: Path) -> tuple[list[dict], Path, Path]:
    entries = _build_entries(_default_payloads())
    jsonl, head = _write_case(tmp_path / "src", entries=entries)
    return entries, jsonl, head


def _run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPT), *args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", cwd=cwd)


def _report(proc: subprocess.CompletedProcess) -> dict:
    return json.loads(proc.stdout)


def _errors_starting(report: dict, prefix: str) -> list[str]:
    return [e for e in report["errors"] if e.startswith(prefix)]


def _tmp_leftovers(dest_dir: Path) -> list[Path]:
    if not dest_dir.is_dir():
        return []
    return sorted(p for p in dest_dir.iterdir() if ".tmp" in p.name)


def _load_script_module():
    spec = importlib.util.spec_from_file_location("import_forward_ledger_export", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Positive / contract tests
# ---------------------------------------------------------------------------


def test_import_without_baseline_copies_byte_identical_and_reports(tmp_path):
    entries = _build_entries(_default_payloads())
    jsonl, head = _write_case(tmp_path / "src", entries=entries)
    source_jsonl = jsonl.read_bytes()
    source_head = head.read_bytes()
    dest_dir = tmp_path / "dest"
    report_out = tmp_path / "reports" / "import_report.json"

    proc = _run_cli(
        "--jsonl", str(jsonl),
        "--head", str(head),
        "--dest-dir", str(dest_dir),
        "--report-out", str(report_out),
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["tool"] == "import_forward_ledger_export"
    assert report["ok"] is True
    assert report["errors"] == []
    assert report["baseline_matches"] is None
    assert report["baseline_path"] is None
    assert report["line_count"] == 6
    assert report["chain_head_sha256"] == entries[-1]["entry_sha256"]
    assert report["verification"]["ok"] is True
    assert report["verification"]["head_matches"] is True
    assert report["verification"]["unique_key_count"] == 6
    assert report["verification"]["duplicate_key_count"] == 0
    imported_at = datetime.fromisoformat(report["imported_at"])
    assert imported_at.utcoffset() == timedelta(hours=8)

    dest_jsonl = dest_dir / "forward_ledger.jsonl"
    dest_head = dest_dir / "daily_head.json"
    assert dest_jsonl.read_bytes() == source_jsonl
    assert dest_head.read_bytes() == source_head
    assert report["dest_dir"] == str(dest_dir)
    assert report["jsonl"]["source_path"] == str(jsonl)
    assert report["jsonl"]["dest_path"] == str(dest_jsonl)
    assert report["jsonl"]["source_bytes"] == len(source_jsonl)
    assert report["jsonl"]["source_sha256"] == _sha256(source_jsonl)
    assert report["jsonl"]["dest_bytes"] == len(source_jsonl)
    assert report["jsonl"]["dest_sha256"] == _sha256(source_jsonl)
    assert report["head"]["source_path"] == str(head)
    assert report["head"]["dest_path"] == str(dest_head)
    assert report["head"]["source_bytes"] == len(source_head)
    assert report["head"]["source_sha256"] == _sha256(source_head)
    assert report["head"]["dest_bytes"] == len(source_head)
    assert report["head"]["dest_sha256"] == _sha256(source_head)
    # Sources are never modified.
    assert jsonl.read_bytes() == source_jsonl
    assert head.read_bytes() == source_head
    # stdout and --report-out are identical.
    assert report_out.read_text(encoding="utf-8") == proc.stdout
    assert _tmp_leftovers(dest_dir) == []


def test_import_with_matching_baseline_succeeds(tmp_path):
    entries, jsonl, head = _baseline_case(tmp_path)
    baseline_path = tmp_path / "formal_ledger_baseline.json"
    _write_baseline(baseline_path, _make_baseline(jsonl, head, entries))
    dest_dir = tmp_path / "dest"

    proc = _run_cli(
        "--jsonl", str(jsonl),
        "--head", str(head),
        "--dest-dir", str(dest_dir),
        "--baseline", str(baseline_path),
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["ok"] is True
    assert report["baseline_matches"] is True
    assert report["baseline_path"] == str(baseline_path)
    assert (dest_dir / "forward_ledger.jsonl").read_bytes() == jsonl.read_bytes()
    assert (dest_dir / "daily_head.json").read_bytes() == head.read_bytes()
    assert _tmp_leftovers(dest_dir) == []


def test_default_dest_dir_is_ledger_under_cwd(tmp_path):
    entries = _build_entries(_default_payloads())
    jsonl, head = _write_case(tmp_path / "src", entries=entries)

    proc = _run_cli("--jsonl", str(jsonl), "--head", str(head), cwd=tmp_path)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = _report(proc)
    assert report["dest_dir"] == "ledger"
    assert (tmp_path / "ledger" / "forward_ledger.jsonl").read_bytes() == jsonl.read_bytes()
    assert (tmp_path / "ledger" / "daily_head.json").read_bytes() == head.read_bytes()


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


def test_script_reuses_existing_verifier_without_network_or_db_access():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "verify_forward_ledger_export.py" in source
    for forbidden in ("sqlite3", "urllib", "requests", "http.client", "socket", "dotenv"):
        assert f"import {forbidden}" not in source
        assert f"from {forbidden} " not in source


def test_formal_ledger_baseline_manifest_matches_task_002_evidence():
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert baseline == {
        "schema_version": 1,
        "source": "legacy_workspace_forward_ledger_export",
        "jsonl": {
            "file": "forward_ledger.jsonl",
            "bytes": 1401901,
            "sha256": "a9032eba512cb9c6515ebc5e27a1c70530cd1b52c45735f149e615d92ea817a5",
            "lines": 690,
        },
        "head": {
            "file": "daily_head.json",
            "bytes": 299,
            "sha256": "bf615ce06f055a71bb1998734e727ca77933332ba926d294b4b147538fb18a0e",
        },
        "chain": {
            "head_sha256": "8f91a002e4f3fad8b3c6bbfc1b29bbed5ba6c90ee7d03ab72401c3fc09688339",
            "unique_key_count": 690,
            "duplicate_key_count": 0,
        },
        "as_of_date": "2026-12-22",
        "model_version": "v2-baseline",
        "horizons": {"20": 230, "60": 230, "252": 230},
        "record_type_counts": {"decision": 690},
    }


def test_gitignore_excludes_formal_ledger_data_files_but_not_baseline():
    lines = [
        ln.strip()
        for ln in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    ]
    assert "ledger/forward_ledger.jsonl" in lines
    assert "ledger/daily_head.json" in lines
    assert "ledger/formal_ledger_baseline.json" not in lines


# ---------------------------------------------------------------------------
# Negative / boundary tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("existing", ["jsonl", "head", "both"])
def test_existing_destination_files_refused_and_untouched(tmp_path, existing):
    entries, jsonl, head = _baseline_case(tmp_path)
    dest_dir = tmp_path / "dest"
    dest_dir.mkdir()
    sentinels: dict[Path, bytes] = {}
    if existing in ("jsonl", "both"):
        p = dest_dir / "forward_ledger.jsonl"
        p.write_bytes(b"pre-existing jsonl sentinel\n")
        sentinels[p] = p.read_bytes()
    if existing in ("head", "both"):
        p = dest_dir / "daily_head.json"
        p.write_bytes(b"pre-existing head sentinel\n")
        sentinels[p] = p.read_bytes()

    proc = _run_cli(
        "--jsonl", str(jsonl), "--head", str(head), "--dest-dir", str(dest_dir)
    )

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["imported_at"] is None
    assert _errors_starting(report, "destination_exists:")
    assert report["jsonl"]["dest_sha256"] is None
    assert report["head"]["dest_sha256"] is None
    for path, content in sentinels.items():
        assert path.read_bytes() == content
    if existing == "jsonl":
        assert not (dest_dir / "daily_head.json").exists()
    if existing == "head":
        assert not (dest_dir / "forward_ledger.jsonl").exists()
    assert _tmp_leftovers(dest_dir) == []


@pytest.mark.parametrize(
    "mutate, expected_prefix",
    [
        (lambda b: b["jsonl"].__setitem__("sha256", "0" * 64), "baseline_mismatch: jsonl sha256"),
        (lambda b: b["jsonl"].__setitem__("bytes", b["jsonl"]["bytes"] + 1), "baseline_mismatch: jsonl bytes"),
        (lambda b: b["jsonl"].__setitem__("lines", b["jsonl"]["lines"] + 1), "baseline_mismatch: jsonl lines"),
        (lambda b: b["jsonl"].__setitem__("file", "other.jsonl"), "baseline_mismatch: jsonl.file"),
        (lambda b: b["head"].__setitem__("sha256", "f" * 64), "baseline_mismatch: head sha256"),
        (lambda b: b["head"].__setitem__("bytes", b["head"]["bytes"] + 1), "baseline_mismatch: head bytes"),
    ],
    ids=["jsonl_sha256", "jsonl_bytes", "jsonl_lines", "jsonl_file_name", "head_sha256", "head_bytes"],
)
def test_baseline_mismatch_rejected_without_writing(tmp_path, mutate, expected_prefix):
    entries, jsonl, head = _baseline_case(tmp_path)
    baseline = _make_baseline(jsonl, head, entries)
    mutate(baseline)
    baseline_path = tmp_path / "baseline.json"
    _write_baseline(baseline_path, baseline)
    dest_dir = tmp_path / "dest"

    proc = _run_cli(
        "--jsonl", str(jsonl),
        "--head", str(head),
        "--dest-dir", str(dest_dir),
        "--baseline", str(baseline_path),
    )

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["imported_at"] is None
    assert report["baseline_matches"] is False
    assert _errors_starting(report, expected_prefix), report["errors"]
    # Stopped before running the verifier or touching the destination.
    assert report["verification"] is None
    assert not dest_dir.exists()


def test_baseline_chain_head_mismatch_rejected_after_verification(tmp_path):
    entries, jsonl, head = _baseline_case(tmp_path)
    baseline = _make_baseline(jsonl, head, entries)
    baseline["chain"]["head_sha256"] = "1" * 64
    baseline_path = tmp_path / "baseline.json"
    _write_baseline(baseline_path, baseline)
    dest_dir = tmp_path / "dest"

    proc = _run_cli(
        "--jsonl", str(jsonl),
        "--head", str(head),
        "--dest-dir", str(dest_dir),
        "--baseline", str(baseline_path),
    )

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["baseline_matches"] is False
    assert report["verification"]["ok"] is True
    assert _errors_starting(report, "baseline_mismatch: chain.head_sha256")
    assert not dest_dir.exists()


def test_missing_baseline_file_rejected_without_writing(tmp_path):
    entries, jsonl, head = _baseline_case(tmp_path)
    dest_dir = tmp_path / "dest"

    proc = _run_cli(
        "--jsonl", str(jsonl),
        "--head", str(head),
        "--dest-dir", str(dest_dir),
        "--baseline", str(tmp_path / "no_such_baseline.json"),
    )

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["baseline_matches"] is False
    assert _errors_starting(report, "baseline_unreadable:")
    assert report["verification"] is None
    assert not dest_dir.exists()


def test_invalid_baseline_json_rejected_without_writing(tmp_path):
    entries, jsonl, head = _baseline_case(tmp_path)
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text("{not valid json", encoding="utf-8")
    dest_dir = tmp_path / "dest"

    proc = _run_cli(
        "--jsonl", str(jsonl),
        "--head", str(head),
        "--dest-dir", str(dest_dir),
        "--baseline", str(baseline_path),
    )

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["baseline_matches"] is False
    assert _errors_starting(report, "baseline_invalid_json:")
    assert not dest_dir.exists()


def test_source_chain_break_fails_verification_and_writes_nothing(tmp_path):
    entries = _build_entries(_default_payloads())
    wrong_prev = "f" * 64
    entries[2]["previous_sha256"] = wrong_prev
    entries[2]["entry_sha256"] = _canonical_entry_hash(entries[2]["payload"], wrong_prev)
    jsonl, head = _write_case(
        tmp_path / "src", entries=entries, head=_make_head(entries)
    )
    baseline_path = tmp_path / "baseline.json"
    _write_baseline(baseline_path, _make_baseline(jsonl, head, entries))
    dest_dir = tmp_path / "dest"

    proc = _run_cli(
        "--jsonl", str(jsonl),
        "--head", str(head),
        "--dest-dir", str(dest_dir),
        "--baseline", str(baseline_path),
    )

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["baseline_matches"] is True  # files match the manifest; the chain is broken
    assert report["verification"]["ok"] is False
    assert _errors_starting(
        report, "verification_failed: verify_forward_ledger_export.py reported ok=false"
    )
    assert any("chain_break: line 3" in e for e in report["errors"]), report["errors"]
    assert not dest_dir.exists()
    assert report["jsonl"]["dest_sha256"] is None


def test_source_head_mismatch_fails_verification_and_writes_nothing(tmp_path):
    entries = _build_entries(_default_payloads())
    jsonl, head = _write_case(
        tmp_path / "src",
        entries=entries,
        head=_make_head(entries, total_entries=len(entries) + 1),
    )
    dest_dir = tmp_path / "dest"

    proc = _run_cli(
        "--jsonl", str(jsonl), "--head", str(head), "--dest-dir", str(dest_dir)
    )

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert report["verification"]["ok"] is False
    assert report["verification"]["head_matches"] is False
    assert any("head_mismatch_total_entries" in e for e in report["errors"])
    assert not dest_dir.exists()


def test_missing_source_files_rejected_without_writing(tmp_path):
    dest_dir = tmp_path / "dest"

    proc = _run_cli(
        "--jsonl", str(tmp_path / "missing.jsonl"),
        "--head", str(tmp_path / "missing_head.json"),
        "--dest-dir", str(dest_dir),
    )

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert _errors_starting(report, "source_missing: jsonl")
    assert _errors_starting(report, "source_missing: head")
    assert report["verification"] is None
    assert not dest_dir.exists()


def test_dest_dir_that_is_a_file_rejected(tmp_path):
    entries, jsonl, head = _baseline_case(tmp_path)
    dest_dir = tmp_path / "dest"
    dest_dir.write_text("not a directory", encoding="utf-8")

    proc = _run_cli(
        "--jsonl", str(jsonl), "--head", str(head), "--dest-dir", str(dest_dir)
    )

    assert proc.returncode != 0
    report = _report(proc)
    assert report["ok"] is False
    assert _errors_starting(report, "destination_dir_invalid:")
    assert dest_dir.read_text(encoding="utf-8") == "not a directory"


def test_failure_after_first_placement_rolls_back_and_leaves_no_temp(tmp_path, monkeypatch):
    entries, jsonl, head = _baseline_case(tmp_path)
    source_jsonl = jsonl.read_bytes()
    source_head = head.read_bytes()
    dest_dir = tmp_path / "dest"
    module = _load_script_module()

    real_place = module._place_without_overwrite
    calls = {"n": 0}

    def flaky_place(tmp: Path, dest: Path) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("simulated disk failure")
        return real_place(tmp, dest)

    monkeypatch.setattr(module, "_place_without_overwrite", flaky_place)

    report = module.import_export(jsonl, head, dest_dir)

    assert report["ok"] is False
    assert report["imported_at"] is None
    assert any("import_failed: simulated disk failure" in e for e in report["errors"])
    assert report["jsonl"]["dest_sha256"] is None
    assert report["head"]["dest_sha256"] is None
    # The first placed file was rolled back: no half-product, no temp leftovers.
    assert not (dest_dir / "forward_ledger.jsonl").exists()
    assert not (dest_dir / "daily_head.json").exists()
    assert _tmp_leftovers(dest_dir) == []
    # Sources untouched.
    assert jsonl.read_bytes() == source_jsonl
    assert head.read_bytes() == source_head
