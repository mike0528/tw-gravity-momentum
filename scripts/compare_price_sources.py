#!/usr/bin/env python3
"""Read-only price-source comparison CLI (TASK-20261230-001, P2-C-2 stage 1).

Compares legacy ``daily_prices`` against ``price_observations`` (raw and
adjusted) and the official ``benchmark_series`` calendar, then writes:

- ``comparison_summary.json`` (structured, reproducible summary)
- ``PRICE_COMPARISON_REPORT.md`` (Markdown report, <= ~100 KB)
- small sample CSVs (each <= ``--sample-limit`` rows)

The SQLite database is opened read-only via ``file:...?mode=ro&immutable=1``;
this tool never writes the DB, the ledger or any product table. It does not
change any reader or fix ``daily_prices``; the model and strategy remain NOT
VERIFIED.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from tw_gm.validation.price_comparison import (  # noqa: E402
    CSV_CALENDAR_DIFF,
    CSV_MISMATCH_ADJUSTED,
    CSV_MISMATCH_RAW,
    CSV_NULL_RAW,
    DEFAULT_DATA_VERSION,
    DEFAULT_OUT_DIR,
    DEFAULT_SAMPLE_LIMIT,
    DEFAULT_SERIES_ID,
    REPORT_FILE,
    SUMMARY_FILE,
    run_comparison,
)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only comparison of daily_prices vs price_observations raw/adjusted "
            "(writes comparison_summary.json, PRICE_COMPARISON_REPORT.md and sample CSVs)."
        )
    )
    parser.add_argument("--db", required=True, help="path to the SQLite database (opened read-only)")
    parser.add_argument(
        "--data-version",
        default=DEFAULT_DATA_VERSION,
        help=f"price_observations.data_version to compare (default: {DEFAULT_DATA_VERSION})",
    )
    parser.add_argument(
        "--series-id",
        default=DEFAULT_SERIES_ID,
        help=f"benchmark_series series_id used as official calendar (default: {DEFAULT_SERIES_ID})",
    )
    parser.add_argument(
        "--out-dir",
        default=DEFAULT_OUT_DIR,
        help=f"output directory for report artefacts (default: {DEFAULT_OUT_DIR})",
    )
    parser.add_argument(
        "--sample-limit",
        type=int,
        default=DEFAULT_SAMPLE_LIMIT,
        help=f"maximum rows per sample CSV (default: {DEFAULT_SAMPLE_LIMIT})",
    )
    args = parser.parse_args(argv)
    if not args.data_version or not args.data_version.strip():
        parser.error("--data-version must be a non-empty string")
    if not args.series_id or not args.series_id.strip():
        parser.error("--series-id must be a non-empty string")
    if args.sample_limit < 1:
        parser.error("--sample-limit must be a positive integer")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        summary = run_comparison(
            Path(args.db),
            data_version=args.data_version,
            series_id=args.series_id,
            sample_limit=args.sample_limit,
            out_dir=Path(args.out_dir),
        )
    except (FileNotFoundError, ValueError, sqlite3.Error, OSError) as exc:
        sys.stderr.write(f"compare_price_sources failed: {exc}\n")
        return 1

    out = Path(args.out_dir).expanduser()
    meta = summary["meta"]
    lines = [
        f"db: {meta['db_path']} ({meta['db_size_bytes']} bytes, read-only)",
        f"data_version: {meta['data_version']}  series_id: {meta['series_id']}  sample_limit: {meta['sample_limit']}",
        f"outputs: {out / SUMMARY_FILE}, {out / REPORT_FILE}, "
        f"{out / CSV_MISMATCH_RAW}, {out / CSV_MISMATCH_ADJUSTED}, {out / CSV_CALENDAR_DIFF}, {out / CSV_NULL_RAW}",
        f"report_bytes: {meta['report_bytes']}  elapsed_seconds: {meta['elapsed_seconds']}",
    ]
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except Exception:
        pass
    sys.stdout.write("\n".join(lines) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
