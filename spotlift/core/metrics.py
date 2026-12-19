"""Shared data-quality coverage validation and campaign KPI calculations.

Centralizing these functions in Open-Core guarantees that both ``spotlift``
and ``spotlift_pro`` enforce identical minute-level window eligibility checks,
half-open response-window boundaries ``[t0, t0 + window_minutes)``, and
campaign-level CPIV reporting.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pandas as pd


def evaluate_window_coverage(
    timestamp: pd.Timestamp | object,
    telemetry_index: pd.DatetimeIndex,
    raw_baseline_series: pd.Series,
    window_minutes: int,
) -> tuple[str, float, pd.DatetimeIndex]:
    """Validate response-window telemetry coverage and baseline history eligibility.

    Uses the standard half-open interval ``[t0, t0 + window_minutes)`` so an
    8-minute response window requires exactly 8 discrete 1-minute buckets.

    Returns:
        Tuple of ``(status, coverage_pct, window_index)`` where ``status`` is one of:
        - ``"ok"``: Complete minute coverage and non-NaN baseline values.
        - ``"insufficient_coverage"``: Fewer than ``window_minutes`` telemetry buckets present.
        - ``"insufficient_history"``: Complete coverage, but baseline contains NaN values.
    """
    t0 = pd.Timestamp(timestamp).floor("min")
    t_end = t0 + timedelta(minutes=window_minutes)
    window_idx = telemetry_index[(telemetry_index >= t0) & (telemetry_index < t_end)]
    n_present = len(window_idx)
    cov_pct = round((n_present / window_minutes) * 100.0, 2) if window_minutes > 0 else 0.0

    if n_present < window_minutes:
        return "insufficient_coverage", cov_pct, window_idx
    if raw_baseline_series.loc[window_idx].isna().any():
        return "insufficient_history", cov_pct, window_idx
    return "ok", cov_pct, window_idx


def compute_campaign_kpis(
    results_df: pd.DataFrame,
    *,
    lift_col: str = "incremental_lift",
    cost_col: str = "cost",
    cpiv_col: str = "cpiv",
) -> dict[str, Any]:
    """Compute standardized campaign-level KPIs and spend disclosures.

    Reports three distinct CPIV metrics:
    - ``campaign_cpiv``: ``eligible_spend / total_signed_lift`` (``None`` if lift <= 0).
    - ``median_cpiv``: Median of defined positive-lift individual spot CPIVs.
    - ``mean_cpiv``: Arithmetic mean of defined positive-lift individual spot CPIVs.

    Spots with missing ``incremental_lift`` (``insufficient_coverage`` or
    ``insufficient_history``) are excluded from eligible spend, lift totals, and
    campaign CPIV, and their spend is disclosed separately in ``insufficient_spend``.
    """
    total_spots = len(results_df)
    if total_spots == 0:
        return {
            "total_spots": 0,
            "attributed_spots": 0,
            "n_insufficient": 0,
            "n_negative_lift": 0,
            "n_channels": 0,
            "n_isolated": 0,
            "n_overlapping": 0,
            "total_cost": 0.0,
            "eligible_spend": 0.0,
            "insufficient_spend": 0.0,
            "negative_lift_spend": 0.0,
            "total_grp": 0.0,
            "web_observed": 0.0,
            "web_baseline": 0.0,
            "incremental_web_lift": 0.0,
            "campaign_cpiv": None,
            "median_cpiv": None,
            "mean_cpiv": None,
        }

    if lift_col in results_df.columns:
        valid_df = results_df[results_df[lift_col].notna()]
        insufficient_df = results_df[results_df[lift_col].isna()]
        neg_df = valid_df[valid_df[lift_col] <= 0]
    else:
        valid_df = results_df
        insufficient_df = results_df.iloc[0:0]
        neg_df = results_df.iloc[0:0]

    n_attributed = len(valid_df)
    n_insufficient = len(insufficient_df)
    n_negative_lift = len(neg_df)

    total_cost = float(results_df[cost_col].sum()) if cost_col in results_df.columns else 0.0
    eligible_spend = float(valid_df[cost_col].sum()) if cost_col in valid_df.columns else 0.0
    insufficient_spend = (
        float(insufficient_df[cost_col].sum())
        if n_insufficient > 0 and cost_col in insufficient_df.columns
        else 0.0
    )
    negative_lift_spend = (
        float(neg_df[cost_col].sum())
        if n_negative_lift > 0 and cost_col in neg_df.columns
        else 0.0
    )

    total_grp = float(valid_df["grp"].sum()) if "grp" in valid_df.columns and n_attributed > 0 else 0.0
    n_channels = int(valid_df["channel"].nunique()) if "channel" in valid_df.columns and n_attributed > 0 else 0
    if "is_overlapping" in valid_df.columns and n_attributed > 0:
        n_overlapping = int(valid_df["is_overlapping"].fillna(False).sum())
        n_isolated = n_attributed - n_overlapping
    else:
        n_overlapping = 0
        n_isolated = n_attributed

    web_observed = (
        float(valid_df["observed_volume"].sum())
        if "observed_volume" in valid_df.columns and n_attributed > 0
        else 0.0
    )
    web_baseline = (
        float(valid_df["baseline_volume"].sum())
        if "baseline_volume" in valid_df.columns and n_attributed > 0
        else 0.0
    )
    web_lift = (
        float(valid_df[lift_col].sum())
        if lift_col in valid_df.columns and n_attributed > 0
        else 0.0
    )

    campaign_cpiv = (eligible_spend / web_lift) if web_lift > 0 else None
    valid_cpivs = valid_df[cpiv_col].dropna() if cpiv_col in valid_df.columns else pd.Series(dtype=float)
    median_cpiv = float(valid_cpivs.median()) if len(valid_cpivs) > 0 else None
    mean_cpiv = float(valid_cpivs.mean()) if len(valid_cpivs) > 0 else None

    return {
        "total_spots": total_spots,
        "attributed_spots": n_attributed,
        "n_insufficient": n_insufficient,
        "n_negative_lift": n_negative_lift,
        "n_channels": n_channels,
        "n_isolated": n_isolated,
        "n_overlapping": n_overlapping,
        "total_cost": total_cost,
        "eligible_spend": eligible_spend,
        "insufficient_spend": insufficient_spend,
        "negative_lift_spend": negative_lift_spend,
        "total_grp": total_grp,
        "web_observed": web_observed,
        "web_baseline": web_baseline,
        "incremental_web_lift": web_lift,
        "campaign_cpiv": campaign_cpiv,
        "median_cpiv": median_cpiv,
        "mean_cpiv": mean_cpiv,
    }
