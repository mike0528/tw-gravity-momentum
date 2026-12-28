#!/usr/bin/env python3
"""P2 stage-B data backfill CLI: official TAIEX total-return index and pilot prices.

Task TASK-20261226-007 (SPEC §3.2 / §3.3). Two modes:

``benchmark``
    Fetch the official 臺灣證券交易所「發行量加權股價報酬指數」 (TWSE MFI94U,
    one request per calendar month, official history from 2003-01) and upsert it
    into ``benchmark_series`` as ``series_id = TAIEX_TOTAL_RETURN``
    (``source = twse_taiex_total_return``). ``^TWII`` / ``TWII`` (price index,
    ex-dividend) are rejected and never written.

``prices``
    Fetch raw prices from TWSE/TPEx (basis ``raw``, ``adjustment_method = none``)
    and Yahoo-adjusted prices via yfinance (basis ``adjusted``,
    ``adjustment_method = yahoo_adj_close_ratio``) for the requested tickers and
    date range, and upsert them into ``price_observations`` only. Missing values
    stay NULL (never 0); there is no fallback to ``daily_prices``.

Both modes support ``--dry-run`` (fetch/parse/validate only; nothing is written
and the database is not created) and ``--report-out`` (the JSON report on stdout
and in that file are identical). Exit codes: 0 = ``ok`` true; 1 = ``ok`` false
(source failure, missing DB, write failure, or report-out write failure);
2 = usage error (argparse).

``prices`` accepts either ``--tickers`` (comma-separated) or ``--tickers-file``
(one 4-digit ticker per line, ``#`` comments and blank lines ignored; mutually
exclusive with ``--tickers``) so that batch lists (e.g. the 10 batches of 25
tickers for the full backfill, TASK-20261227-012) can be kept as plain files
and replayed reproducibly. Both paths share ``price_backfill.parse_ticker_list``
validation and the same write semantics.

The CLI needs the project dependencies (pandas via the repository, requests,
yfinance for the adjusted source) and therefore runs inside the project venv:

    uv run --no-sync python scripts/backfill_p2_data.py benchmark --dry-run
    uv run --no-sync python scripts/backfill_p2_data.py prices \\
        --tickers 2330,2317,2881 --end 2026-12-22 --lookback-trading-days 60 \\
        --sources raw,adjusted --report-out reports/backfill_report.json

See ``docs/P2_DATA_SOURCES.md`` for the verified endpoints, fields, date ranges,
terms and time-point limits.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

try:  # project dependencies (pandas/requests/yfinance) come from the project venv
    from tw_gm.data import price_backfill, taiex_total_return
    from tw_gm.db.repository import TAIEX_TOTAL_RETURN_SERIES_ID, validate_iso_date
except ImportError as exc:  # pragma: no cover - exercised only outside the venv
    sys.stderr.write(
        "backfill_p2_data.py requires the project dependencies (pandas, requests, yfinance).\n"
        "Run it inside the project venv, e.g.:\n"
        "  uv run --no-sync python scripts/backfill_p2_data.py --help\n"
        f"import error: {exc}\n"
    )
    raise SystemExit(2)

TOOL = "backfill_p2_data"


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"must be an integer, got {value!r}") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {parsed}")
    return parsed


def _non_negative_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"must be a number, got {value!r}") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {parsed}")
    return parsed


def parse_tickers_file(path_text: str) -> list[str]:
    """Parse ``--tickers-file``: one 4-digit ticker per line.

    Blank lines are skipped; everything from ``#`` to end of line is a comment
    (so full-line and inline comments are ignored). Each remaining line is
    validated with ``price_backfill.validate_ticker`` (error message includes
    the line number), then de-duplicated in order through
    ``price_backfill.parse_ticker_list``.
    """
    path = Path(path_text)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"--tickers-file {path}: cannot read file: {exc}") from exc
    tickers: list[str] = []
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            tickers.append(price_backfill.validate_ticker(line))
        except ValueError as exc:
            raise ValueError(f"--tickers-file {path} line {lineno}: {exc}") from exc
    if not tickers:
        raise ValueError(f"--tickers-file {path}: no tickers found (file is empty or contains only comments)")
    return price_backfill.parse_ticker_list(",".join(tickers))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="backfill_p2_data.py",
        description=(
            "P2 stage-B backfill: official TAIEX total-return index (benchmark) and "
            "raw/adjusted price observations (prices). Writes only benchmark_series / "
            "price_observations; never touches daily_prices or forward_ledger."
        ),
    )
    sub = parser.add_subparsers(dest="mode", required=True)

    bench = sub.add_parser(
        "benchmark",
        help="Fetch TWSE 發行量加權股價報酬指數 (MFI94U) and upsert TAIEX_TOTAL_RETURN into benchmark_series",
        description=(
            "Fetch the official TWSE 發行量加權股價報酬指數 (MFI94U, monthly endpoint) and "
            "upsert it into benchmark_series as TAIEX_TOTAL_RETURN. Default range: "
            f"{taiex_total_return.EARLIEST_START_DATE} (earliest official month, ROC 92/01) "
            "to today (Taipei). One request per calendar month."
        ),
    )
    bench.add_argument("--db", default="data/tw_gm.sqlite", help="SQLite database path (default: data/tw_gm.sqlite)")
    bench.add_argument("--start", default=None, help="Start date YYYY-MM-DD (default: 2003-01-01)")
    bench.add_argument("--end", default=None, help="End date YYYY-MM-DD (default: today, Taipei)")
    bench.add_argument(
        "--series-id",
        default=TAIEX_TOTAL_RETURN_SERIES_ID,
        help="Benchmark series id; only TAIEX_TOTAL_RETURN is accepted (^TWII/TWII are rejected)",
    )
    bench.add_argument("--data-version", default=None, help="Data version (default: twse_mfi94u-YYYYMMDD)")
    bench.add_argument("--dry-run", action="store_true", help="Fetch/parse/validate only; write nothing to the DB")
    bench.add_argument("--report-out", default=None, help="Optional path for the JSON report (stdout gets the same text)")
    bench.add_argument(
        "--sleep-sec",
        type=_non_negative_float,
        default=taiex_total_return.DEFAULT_SLEEP_SEC,
        help=f"Polite delay between monthly requests in seconds (default: {taiex_total_return.DEFAULT_SLEEP_SEC})",
    )

    prices = sub.add_parser(
        "prices",
        help="Fetch raw (TWSE/TPEx) and adjusted (Yahoo) prices and upsert price_observations",
        description=(
            "Fetch raw prices from TWSE/TPEx and adjusted prices from Yahoo (yfinance) for the "
            "requested tickers/date range and upsert them into price_observations only. Missing "
            "values stay NULL (never 0); no fallback to daily_prices. A source failure for a "
            "ticker writes nothing for that ticker+source and is listed in the report errors."
        ),
    )
    prices.add_argument("--db", default="data/tw_gm.sqlite", help="SQLite database path (default: data/tw_gm.sqlite)")
    tickers_group = prices.add_mutually_exclusive_group(required=True)
    tickers_group.add_argument("--tickers", help="Comma-separated 4-digit tickers, e.g. 2330,2317,2881")
    tickers_group.add_argument(
        "--tickers-file",
        help=(
            "Text file with one 4-digit ticker per line ('#' starts a comment, blank lines ignored); "
            "mutually exclusive with --tickers"
        ),
    )
    prices.add_argument("--start", default=None, help="Start date YYYY-MM-DD (or use --lookback-trading-days)")
    prices.add_argument("--end", default=None, help="End date YYYY-MM-DD (default: latest daily_prices trade_date in the DB)")
    prices.add_argument(
        "--lookback-trading-days",
        type=_positive_int,
        default=None,
        help="Derive start from the N most recent distinct daily_prices trade dates <= end (inclusive of end)",
    )
    prices.add_argument(
        "--sources",
        default="raw,adjusted",
        help="Comma-separated: raw (TWSE/TPEx), adjusted (Yahoo) or all (default: raw,adjusted)",
    )
    prices.add_argument("--data-version", default=None, help="Data version (default: backfill-YYYYMMDD)")
    prices.add_argument("--dry-run", action="store_true", help="Fetch/parse/validate only; write nothing to the DB")
    prices.add_argument("--report-out", default=None, help="Optional path for the JSON report (stdout gets the same text)")
    prices.add_argument(
        "--sleep-sec",
        type=_non_negative_float,
        default=price_backfill.DEFAULT_SLEEP_SEC,
        help=f"Polite delay between requests in seconds (default: {price_backfill.DEFAULT_SLEEP_SEC})",
    )
    return parser


def _validate_date_arg(parser: argparse.ArgumentParser, value: str | None, name: str) -> None:
    if value is None:
        return
    try:
        validate_iso_date(value, what=name)
    except ValueError as exc:
        parser.error(str(exc))


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.mode == "benchmark":
        try:
            taiex_total_return.validate_benchmark_series_id(args.series_id)
        except ValueError as exc:
            parser.error(str(exc))
        _validate_date_arg(parser, args.start, "--start")
        _validate_date_arg(parser, args.end, "--end")
        if args.start and args.end and args.start > args.end:
            parser.error(f"--start {args.start} is after --end {args.end}")
        if args.start and args.start < taiex_total_return.EARLIEST_START_DATE:
            parser.error(
                f"--start {args.start} is before the earliest official MFI94U month "
                f"({taiex_total_return.EARLIEST_START_DATE}, ROC 92/01)"
            )
        report = taiex_total_return.backfill_benchmark(
            Path(args.db),
            start_date=args.start,
            end_date=args.end,
            dry_run=args.dry_run,
            data_version=args.data_version,
            series_id=args.series_id,
            sleep_sec=args.sleep_sec,
            report_out=args.report_out,
        )
    else:
        try:
            if args.tickers is not None:
                tickers = price_backfill.parse_ticker_list(args.tickers)
            else:
                tickers = parse_tickers_file(args.tickers_file)
            sources = price_backfill.parse_sources_arg(args.sources)
        except ValueError as exc:
            parser.error(str(exc))
        _validate_date_arg(parser, args.start, "--start")
        _validate_date_arg(parser, args.end, "--end")
        if args.start and args.lookback_trading_days is not None:
            parser.error("--start and --lookback-trading-days are mutually exclusive")
        if not args.start and args.lookback_trading_days is None:
            parser.error("prices mode requires --start or --lookback-trading-days")
        if args.start and args.end and args.start > args.end:
            parser.error(f"--start {args.start} is after --end {args.end}")
        report = price_backfill.backfill_prices(
            Path(args.db),
            tickers,
            start_date=args.start,
            end_date=args.end,
            lookback_trading_days=args.lookback_trading_days,
            sources=sources,
            dry_run=args.dry_run,
            data_version=args.data_version,
            sleep_sec=args.sleep_sec,
            report_out=args.report_out,
        )

    report["tool"] = TOOL
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"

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
    return 0 if report.get("ok") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
