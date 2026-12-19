"""Shared numerical and cross-sectional standardization utilities."""

from __future__ import annotations

import numpy as np
import pandas as pd


def winsorize_series(s: pd.Series, lower_q: float = 0.02, upper_q: float = 0.98) -> pd.Series:
    if s is None or s.empty or s.dropna().empty:
        return s
    lo = s.quantile(lower_q)
    hi = s.quantile(upper_q)
    return s.clip(lower=lo, upper=hi)


def cross_sectional_zscore(s: pd.Series, clip_std: float = 3.0) -> pd.Series:
    """Compute winsorized cross-sectional Z-score, returning 0.0 where NaN or zero std."""
    if s is None or s.empty:
        return pd.Series(dtype=float)
    valid = s.dropna()
    if len(valid) < 2:
        return pd.Series(0.0, index=s.index)
    w = winsorize_series(valid)
    mean = w.mean()
    std = w.std(ddof=0)
    if std < 1e-9:
        return pd.Series(0.0, index=s.index)
    z = (s - mean) / std
    return z.clip(-clip_std, clip_std).fillna(0.0)


def safe_slope(values: np.ndarray) -> float:
    """Linear trend slope over evenly spaced observations."""
    clean = np.asarray(values, dtype=float)
    clean = clean[~np.isnan(clean)]
    n = len(clean)
    if n < 2:
        return 0.0
    x = np.arange(n, dtype=float)
    x_centered = x - x.mean()
    denom = float(np.sum(x_centered ** 2))
    if denom < 1e-12:
        return 0.0
    return float(np.sum(x_centered * (clean - clean.mean())) / denom)


def rolling_ols_beta(asset_ret: pd.Series, factor_ret: pd.Series, min_obs: int = 20) -> float:
    """Compute OLS beta of asset_ret on factor_ret with aligned dates."""
    aligned = pd.concat([asset_ret, factor_ret], axis=1).dropna()
    if len(aligned) < min_obs:
        return 0.0
    y = aligned.iloc[:, 0].to_numpy(dtype=float)
    x = aligned.iloc[:, 1].to_numpy(dtype=float)
    var_x = float(np.var(x))
    if var_x < 1e-12:
        return 0.0
    cov = float(np.mean((x - x.mean()) * (y - y.mean())))
    return float(np.clip(cov / var_x, -3.0, 3.0))
