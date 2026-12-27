"""Tests for ``twgm-sync --no-universe-refresh`` (TASK-20261227-010, SPEC §3.1 / §3.2).

All tests are offline: TWSE/TPEx/yfinance/FinMind fetchers are replaced by fakes,
every database is a synthetic SQLite file under pytest ``tmp_path`` built from the
real ``src/tw_gm/db/schema.sql``. Tests never read ``.env``, the canonical
``data/`` directory, the legacy workspace or the network.

Covered behaviour:
- ``DataPipeline.sync_all(refresh_universe=False, backfill_finmind=False)`` leaves
  every ``universe_stocks`` row untouched (no core-pool rebuild, no config seed)
  while still writing the latest market snapshot (filtered by the existing core
  pool) into ``daily_prices``.
- Default ``refresh_universe=True`` still rebuilds ``universe_stocks.is_core_pool``
  (existing behaviour, no regression).
- ``cmd_sync`` passes ``refresh_universe=False`` when ``--no-universe-refresh`` is
  given and ``True`` otherwise.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

import tw_gm.cli as cli
import tw_gm.config as config_module
from tw_gm.data.pipeline import DataPipeline
from tw_gm.db.repository import MarketRepository

SNAPSHOT_DATE = "2026-12-23"


# ---------------------------------------------------------------------------
# Helpers / fakes
# ---------------------------------------------------------------------------


def _snapshot_row(
    ticker: str,
    *,
    name: str = "測試股",
    market: str = "TWSE",
    trade_date: str = SNAPSHOT_DATE,
    close: float = 100.0,
    turnover_twd: float = 1_000_000_000.0,
    pe_ratio: float | None = 15.0,
    pb_ratio: float | None = 2.0,
    dividend_yield: float | None = 3.0,
) -> dict:
    volume = turnover_twd / close if close else 0.0
    return {
        "ticker": ticker,
        "name": name,
        "market": market,
        "trade_date": trade_date,
        "open": close * 0.99,
        "high": close * 1.01,
        "low": close * 0.98,
        "close": close,
        "volume": volume,
        "turnover_twd": turnover_twd,
        "pe_ratio": pe_ratio,
        "pb_ratio": pb_ratio,
        "dividend_yield": dividend_yield,
    }


def _snapshot_df(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def _universe_row(
    ticker: str,
    *,
    name: str = "測試股",
    market: str = "TWSE",
    sector_key: str = "other",
    is_core_pool: int = 1,
    is_watchlist: int = 0,
    is_attention: int = 0,
    updated_at: str = "2026-12-22T08:00:00",
) -> dict:
    return {
        "ticker": ticker,
        "name": name,
        "market": market,
        "sector_key": sector_key,
        "is_core_pool": is_core_pool,
        "is_watchlist": is_watchlist,
        "is_attention": is_attention,
        "updated_at": updated_at,
    }


def _universe_rows(db_path: Path) -> list[tuple]:
    """Every column of every universe_stocks row, ordered by ticker (raw SQL)."""
    with sqlite3.connect(db_path) as conn:
        return conn.execute(
            "SELECT ticker, name, market, sector_key, is_core_pool, is_watchlist, "
            "is_attention, updated_at FROM universe_stocks ORDER BY ticker"
        ).fetchall()


class FakeTwse:
    """Offline stand-in for TwseTpexClient (snapshots only, no chips/revenues)."""

    def __init__(self, twse_df: pd.DataFrame | None = None, tpex_df: pd.DataFrame | None = None):
        self.twse_df = twse_df if twse_df is not None else pd.DataFrame()
        self.tpex_df = tpex_df if tpex_df is not None else pd.DataFrame()

    def fetch_twse_daily_all(self) -> pd.DataFrame:
        return self.twse_df.copy()

    def fetch_tpex_daily_all(self) -> pd.DataFrame:
        return self.tpex_df.copy()

    def fetch_monthly_revenue_all(self) -> pd.DataFrame:
        return pd.DataFrame()

    def fetch_twse_institutional_date(self, trade_date: str) -> pd.DataFrame:
        return pd.DataFrame()

    def fetch_twse_margin_date(self, trade_date: str) -> pd.DataFrame:
        return pd.DataFrame()

    def fetch_twse_day_trade_date(self, trade_date: str) -> pd.DataFrame:
        return pd.DataFrame()


class FakeMacro:
    """Offline stand-in for UsMacroClient: records calls, returns no rows."""

    def __init__(self):
        self.calls: list[tuple] = []

    def fetch_yfinance_macro(self, start_date: str, end_date: str | None = None, symbols=None) -> pd.DataFrame:
        self.calls.append(("fetch_yfinance_macro", start_date, list(symbols or [])))
        return pd.DataFrame(columns=["series_id", "trade_date", "value"])

    def load_taiwan_macro_history(self, csv_path=None, max_date: str | None = None) -> pd.DataFrame:
        return pd.DataFrame(columns=["series_id", "trade_date", "value"])

    def fetch_taiwan_macro_snapshot(self, as_of_date: str | None = None) -> pd.DataFrame:
        return pd.DataFrame(columns=["series_id", "trade_date", "value"])

    def fetch_tw_stock_history_yf(self, ticker_market_pairs, start_date: str, **kwargs) -> pd.DataFrame:
        self.calls.append(("fetch_tw_stock_history_yf", list(ticker_market_pairs), start_date))
        return pd.DataFrame()


class _ForbiddenFinMind:
    """FinMind must never be called when ``backfill_finmind=False``."""

    def __getattr__(self, name: str):
        raise AssertionError(f"FinMindClient.{name} must not be called in these offline tests")


@pytest.fixture
def offline_cfg():
    """Real config yaml + sector mapping, with ``.env`` loading disabled."""
    original = config_module._load_dotenv_if_present
    config_module._load_dotenv_if_present = lambda *args, **kwargs: None
    try:
        cfg = config_module.load_config()
    finally:
        config_module._load_dotenv_if_present = original
    return cfg


def _make_pipeline(tmp_path: Path, cfg, twse: FakeTwse | None = None, db_name: str = "sync_guard.sqlite"):
    repo = MarketRepository(tmp_path / db_name)
    pipeline = DataPipeline(cfg, repo)
    pipeline.twse = twse or FakeTwse()
    pipeline.macro = FakeMacro()
    pipeline.finmind = _ForbiddenFinMind()
    return repo, pipeline


# ---------------------------------------------------------------------------
# DataPipeline.sync_all: refresh_universe=False
# ---------------------------------------------------------------------------


def test_no_universe_refresh_keeps_universe_and_writes_latest_snapshot(tmp_path, offline_cfg):
    db_path = tmp_path / "sync_guard.sqlite"
    repo = MarketRepository(db_path)
    repo.upsert_dataframe(
        "universe_stocks",
        pd.DataFrame(
            [
                _universe_row("2330", name="台積電", sector_key="semiconductor", is_core_pool=1, is_watchlist=1),
                _universe_row("2454", name="聯發科", sector_key="semiconductor", is_core_pool=1, is_watchlist=1),
                # Core-pool member with tiny turnover: a rebuild would drop it to is_core_pool=0.
                _universe_row("9999", name="低流動核心", is_core_pool=1, updated_at="2026-12-01T00:00:00"),
                # Neither core pool nor watchlist: must not be pulled into daily_prices.
                _universe_row("1111", name="非核心", is_core_pool=0, is_attention=1, updated_at="2026-12-01T00:00:00"),
            ]
        ),
        ["ticker"],
    )
    universe_before = _universe_rows(db_path)

    twse_df = _snapshot_df(
        [
            _snapshot_row("2330", close=1000.0, turnover_twd=5_000_000_000.0, pe_ratio=22.5),
            _snapshot_row("2454", close=1200.0, turnover_twd=1_000_000_000.0),
            # Low turnover + not mapped/watchlisted: a rebuild would drop this ticker from the pool.
            _snapshot_row("9999", close=10.0, turnover_twd=1_000_000.0),
            # Huge turnover but not in universe_stocks: a rebuild would add it to the pool.
            _snapshot_row("8888", close=50.0, turnover_twd=9_000_000_000.0),
        ]
    )
    # TPEx snapshot ticker that is not in the existing universe.
    tpex_df = _snapshot_df([_snapshot_row("6488", name="上櫃測試", market="TPEX", close=50.0, turnover_twd=9_000_000_000.0)])

    pipeline = DataPipeline(offline_cfg, repo)
    pipeline.twse = FakeTwse(twse_df=twse_df, tpex_df=tpex_df)
    pipeline.macro = FakeMacro()
    pipeline.finmind = _ForbiddenFinMind()

    build_calls: list[int] = []
    original_build = pipeline._build_universe

    def _spy_build(mkt_df: pd.DataFrame) -> None:
        build_calls.append(len(mkt_df))
        original_build(mkt_df)

    pipeline._build_universe = _spy_build

    stats = pipeline.sync_all(refresh_universe=False, backfill_finmind=False)

    # No rebuild at all; universe_stocks identical row-by-row (all columns, incl. updated_at).
    assert build_calls == []
    assert _universe_rows(db_path) == universe_before

    # Latest snapshot filtered by the EXISTING core pool (core_only=True) is written to daily_prices.
    prices = repo.load_prices(start_date=SNAPSHOT_DATE, end_date=SNAPSHOT_DATE)
    assert set(prices["ticker"]) == {"2330", "2454", "9999"}
    assert "8888" not in set(prices["ticker"])
    by_ticker = prices.set_index("ticker")
    assert by_ticker.loc["2330", "close"] == pytest.approx(1000.0)
    assert by_ticker.loc["2330", "pe_ratio"] == pytest.approx(22.5)
    assert by_ticker.loc["2454", "close"] == pytest.approx(1200.0)
    assert by_ticker.loc["9999", "close"] == pytest.approx(10.0)

    assert stats["market_snapshot_rows"] == 5
    assert stats["core_pool_size"] == 3
    assert stats["twse_chips_rows"] == 0
    assert stats["hist_price_rows"] == 0


def test_no_universe_refresh_skips_config_seed_when_snapshot_empty(tmp_path, offline_cfg):
    db_path = tmp_path / "sync_guard.sqlite"
    repo = MarketRepository(db_path)
    repo.upsert_dataframe(
        "universe_stocks",
        pd.DataFrame([_universe_row("2330", is_core_pool=0, is_watchlist=0, updated_at="2026-12-01T00:00:00")]),
        ["ticker"],
    )
    universe_before = _universe_rows(db_path)

    pipeline = DataPipeline(offline_cfg, repo)
    pipeline.twse = FakeTwse()  # empty TWSE + TPEx snapshots
    pipeline.macro = FakeMacro()
    pipeline.finmind = _ForbiddenFinMind()

    seed_calls: list[int] = []
    pipeline._seed_universe_from_config = lambda: seed_calls.append(1)  # type: ignore[method-assign]

    stats = pipeline.sync_all(refresh_universe=False, backfill_finmind=False)

    assert seed_calls == []
    assert _universe_rows(db_path) == universe_before
    assert stats["core_pool_size"] == 0
    assert "market_snapshot_rows" not in stats
    assert repo.load_prices().empty


# ---------------------------------------------------------------------------
# DataPipeline.sync_all: default refresh_universe=True (existing behaviour)
# ---------------------------------------------------------------------------


def test_default_refresh_universe_rebuilds_core_pool(tmp_path, offline_cfg):
    cfg = offline_cfg.model_copy(
        update={
            "universe": offline_cfg.universe.model_copy(
                update={
                    "max_core_pool": 3,
                    "watchlist": ["2330"],
                    "min_avg_turnover_twd": 30_000_000.0,
                    "min_price_twd": 5.0,
                }
            )
        }
    )
    # Guard the test's assumptions about the real config mappings.
    mapped_or_watchlisted = set(cfg.ticker_to_sector()) | set(cfg.universe.watchlist)
    assert "2330" in mapped_or_watchlisted
    for ticker in ("9001", "9002", "9003", "9004", "9005", "9999", "7777"):
        assert ticker not in mapped_or_watchlisted

    db_path = tmp_path / "sync_guard.sqlite"
    repo = MarketRepository(db_path)
    repo.upsert_dataframe(
        "universe_stocks",
        pd.DataFrame(
            [
                _universe_row("2330", name="台積電", sector_key="semiconductor", is_core_pool=1, is_watchlist=1),
                _universe_row("9999", name="舊核心A", is_core_pool=1, updated_at="2026-12-01T00:00:00"),
                _universe_row("7777", name="舊核心B", is_core_pool=1, updated_at="2026-12-01T00:00:00"),
            ]
        ),
        ["ticker"],
    )

    twse_df = _snapshot_df(
        [
            # Priority (watchlist/mapped) even with tiny turnover.
            _snapshot_row("2330", name="台積電", close=1000.0, turnover_twd=1_000_000.0),
            # "Others" ranked by turnover_twd desc: only the top 2 fit (max_core_pool=3 - 1 priority).
            _snapshot_row("9001", name="高流動1", close=100.0, turnover_twd=5_000_000_000.0),
            _snapshot_row("9002", name="高流動2", close=100.0, turnover_twd=4_000_000_000.0),
            _snapshot_row("9003", name="高流動3", close=100.0, turnover_twd=1_000_000_000.0),
            # Below min turnover -> ineligible.
            _snapshot_row("9004", name="低流動", close=100.0, turnover_twd=5_000_000.0),
            # Below min price -> ineligible.
            _snapshot_row("9005", name="雞蛋水餃", close=3.0, turnover_twd=9_000_000_000.0),
        ]
    )

    pipeline = DataPipeline(cfg, repo)
    pipeline.twse = FakeTwse(twse_df=twse_df)
    pipeline.macro = FakeMacro()
    pipeline.finmind = _ForbiddenFinMind()

    # Default call (no refresh_universe argument) must keep the old rebuild behaviour.
    stats = pipeline.sync_all(backfill_finmind=False)

    rows = _universe_rows(db_path)
    assert [(r[0], r[4]) for r in rows] == [
        ("2330", 1),
        ("7777", 0),
        ("9001", 1),
        ("9002", 1),
        ("9999", 0),
    ]
    by_ticker = {r[0]: r for r in rows}
    assert by_ticker["2330"][1:4] == ("台積電", "TWSE", "semiconductor")
    assert by_ticker["9001"][3] == "other"
    assert by_ticker["9001"][5] == 0  # is_watchlist

    # Snapshot prices are filtered by the freshly rebuilt core pool.
    prices = repo.load_prices(start_date=SNAPSHOT_DATE, end_date=SNAPSHOT_DATE)
    assert set(prices["ticker"]) == {"2330", "9001", "9002"}
    assert stats["core_pool_size"] == 3
    assert stats["market_snapshot_rows"] == 6


def test_default_refresh_universe_seeds_from_config_when_snapshot_empty(tmp_path, offline_cfg):
    db_path = tmp_path / "sync_guard.sqlite"
    repo = MarketRepository(db_path)
    pipeline = DataPipeline(offline_cfg, repo)
    pipeline.twse = FakeTwse()  # empty snapshots
    pipeline.macro = FakeMacro()
    pipeline.finmind = _ForbiddenFinMind()

    stats = pipeline.sync_all(backfill_finmind=False)

    expected = sorted(set(offline_cfg.ticker_to_sector()) | set(offline_cfg.universe.watchlist))
    rows = _universe_rows(db_path)
    assert [r[0] for r in rows] == expected
    assert all(r[4] == 1 for r in rows)  # is_core_pool = 1
    assert stats["core_pool_size"] == len(expected)


# ---------------------------------------------------------------------------
# CLI: cmd_sync --no-universe-refresh
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("argv", "expected_refresh_universe", "expected_backfill_finmind"),
    [
        (["twgm-sync", "--no-universe-refresh"], False, True),
        (["twgm-sync"], True, True),
        (["twgm-sync", "--no-universe-refresh", "--no-finmind"], False, False),
        (["twgm-sync", "--full-refresh"], True, True),
    ],
)
def test_cmd_sync_passes_refresh_universe_flag(
    monkeypatch,
    argv,
    expected_refresh_universe,
    expected_backfill_finmind,
):
    calls: list[dict] = []

    class RecordingPipeline:
        def __init__(self, cfg, repo):
            self.cfg = cfg
            self.repo = repo

        def sync_all(self, **kwargs):
            calls.append(kwargs)
            return {"market_snapshot_rows": 0}

    fake_cfg = SimpleNamespace(
        database=SimpleNamespace(resolve_path=lambda: Path("/nonexistent/never_used.sqlite"))
    )

    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(cli, "load_config", lambda: fake_cfg)
    monkeypatch.setattr(cli, "MarketRepository", lambda db_path: ("fake-repo", db_path))
    monkeypatch.setattr(cli, "DataPipeline", RecordingPipeline)
    monkeypatch.setattr(cli, "evaluate_pending_predictions", lambda repo: 0)

    cli.cmd_sync()

    assert len(calls) == 1
    kwargs = calls[0]
    assert kwargs["refresh_universe"] is expected_refresh_universe
    assert kwargs["backfill_finmind"] is expected_backfill_finmind
    assert kwargs["max_finmind_tickers"] == 60
    assert kwargs["full_refresh"] is (argv == ["twgm-sync", "--full-refresh"])
