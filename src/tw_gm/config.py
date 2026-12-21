"""Configuration loader and Pydantic schemas for tw_gm."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List

import yaml
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "default_config.yaml"
DEFAULT_SECTOR_PATH = PROJECT_ROOT / "config" / "sector_mapping.yaml"


class DatabaseConfig(BaseModel):
    path: str = "data/tw_gm.sqlite"

    def resolve_path(self, root: Path = PROJECT_ROOT) -> Path:
        p = Path(self.path)
        return p if p.is_absolute() else root / p


class UniverseConfig(BaseModel):
    min_avg_turnover_twd: float = 30_000_000.0
    min_price_twd: float = 5.0
    max_core_pool: int = 250
    watchlist: List[str] = Field(default_factory=list)


class DataConfig(BaseModel):
    history_years: int = 4
    finmind_token: str = ""
    request_timeout_sec: int = 15
    finmind_sleep_sec: float = 0.35
    twse_sleep_sec: float = 0.25


class MacroFallbackConfig(BaseModel):
    tw_ndc_score: float = 30.0
    tw_m1b_yoy: float = 4.8
    tw_m2_yoy: float = 5.4
    tw_policy_rate: float = 2.0


class RegimeWeightSet(BaseModel):
    fundamental: float
    momentum: float
    policy_guard: float
    recommended_cash_pct: float


class ModelConfig(BaseModel):
    erp_min: float = 0.025
    rim_horizon_years: int = 5
    rim_fade_rate: float = 0.18
    fair_value_band_pct: float = 0.15
    cyclical_roe_cap: float = 0.18
    cyclical_roe_shrink_to_re: float = 0.45
    cyclical_fade_rate: float = 0.35
    beta_window_days: int = 60
    sector_flux_window_days: int = 60
    retail_overheat_margin_z: float = 1.5
    retail_overheat_daytrade_pct: float = 45.0
    guard_drawdown_trigger: float = -0.06
    regime_weights: Dict[str, RegimeWeightSet]


class PortfolioConfig(BaseModel):
    mode: str = "core_satellite"
    top_n: int = 20
    core_weight_hot_money: float = 0.45
    core_weight_default: float = 0.30
    core_tickers: List[str] = Field(default_factory=lambda: ["2330", "2317", "2454", "2308", "2881", "2882"])
    max_single_weight: float = 0.12
    max_single_weight_leader: float = 0.25
    max_sector_weight: float = 0.35


class CostConfig(BaseModel):
    broker_fee_rate: float = 0.001425
    broker_discount: float = 0.60
    securities_tax_rate: float = 0.003

    @property
    def buy_cost(self) -> float:
        return self.broker_fee_rate * self.broker_discount

    @property
    def sell_cost(self) -> float:
        return self.broker_fee_rate * self.broker_discount + self.securities_tax_rate


class SectorSpec(BaseModel):
    label: str
    is_cyclical: bool = False
    us_anchors: List[str]
    fx_sensitivity: float
    policy_sensitivity: float
    state_guard_affinity: float
    tickers: List[str]


class AppConfig(BaseModel):
    database: DatabaseConfig
    universe: UniverseConfig
    data: DataConfig
    macro_fallback: MacroFallbackConfig
    model: ModelConfig
    portfolio: PortfolioConfig
    costs: CostConfig
    sectors: Dict[str, SectorSpec] = Field(default_factory=dict)

    def ticker_to_sector(self) -> Dict[str, str]:
        mapping: Dict[str, str] = {}
        for sector_key, spec in self.sectors.items():
            for t in spec.tickers:
                mapping[t] = sector_key
        return mapping


def _load_dotenv_if_present(dotenv_path: Path = PROJECT_ROOT / ".env") -> None:
    """Load simple KEY=VALUE pairs from .env without overriding existing environment variables."""
    if not dotenv_path.is_file():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_config(
    config_path: Path | None = None,
    sector_path: Path | None = None,
) -> AppConfig:
    """Load YAML config and sector mappings into a validated AppConfig."""
    _load_dotenv_if_present()
    cfg_file = config_path or DEFAULT_CONFIG_PATH
    sec_file = sector_path or DEFAULT_SECTOR_PATH

    try:
        with open(cfg_file, "r", encoding="utf-8") as f:
            raw_cfg = yaml.safe_load(f) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"設定檔 YAML 格式錯誤 ({cfg_file}): {exc}") from exc

    try:
        with open(sec_file, "r", encoding="utf-8") as f:
            raw_sec = yaml.safe_load(f) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"產業對照檔 YAML 格式錯誤 ({sec_file}): {exc}") from exc

    raw_cfg["sectors"] = raw_sec.get("sectors", {})
    cfg = AppConfig.model_validate(raw_cfg)

    env_token = os.environ.get("TWGM_FINMIND_TOKEN", "").strip()
    if env_token:
        cfg.data.finmind_token = env_token
    return cfg
