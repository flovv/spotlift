"""Uncertainty quantification and overlap identifiability diagnostics.

Provides:
1. Cluster-aware bootstrap confidence intervals (95% CI) and evidence strength
   labels (`Strong`, `Moderate`, `Inconclusive`, `Negative`, `Insufficient Data`)
   for station-level and campaign-level estimated lift.
2. Explicit non-identifiability diagnostics when two or more overlapping spots
   air simultaneously in the same minute bucket, where aggregate traffic alone
   cannot separate individual spot contributions without external priors.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class IdentifiabilityWarning:
    """Warning emitted when simultaneous spots cannot be separated from aggregate traffic alone."""

    cluster_id: int
    timestamp_minute: str
    spot_ids: tuple[str, ...]
    channels: tuple[str, ...]
    message: str


def detect_identifiability_warnings(results_df: pd.DataFrame) -> list[IdentifiabilityWarning]:
    """Identify collision clusters containing simultaneous spots (identical start minute).

    Two or more spots starting at the exact same floored minute with identical
    assumed response curves are mathematically collinear in aggregate minute-level
    traffic. Separating their contributions requires external priors (such as GRP
    or spend weights) or independent reach/exposure data.
    """
    if results_df.empty:
        return []
    if "is_overlapping" not in results_df.columns or "timestamp" not in results_df.columns:
        return []

    overlapping = results_df[results_df["is_overlapping"].fillna(False)].copy()
    if overlapping.empty:
        return []

    overlapping["_ts_min"] = pd.to_datetime(overlapping["timestamp"]).dt.floor("min")
    warnings: list[IdentifiabilityWarning] = []

    if "collision_cluster_id" in overlapping.columns:
        group_cols = ["collision_cluster_id", "_ts_min"]
    else:
        group_cols = ["_ts_min"]

    for keys, grp in overlapping.groupby(group_cols, dropna=False):
        if len(grp) < 2:
            continue
        if isinstance(keys, tuple):
            cid_raw, ts_min = keys
            cid = int(cid_raw) if pd.notna(cid_raw) else -1
        else:
            cid = -1
            ts_min = keys

        spot_ids = tuple(str(s) for s in grp["spot_id"].tolist())
        channels = tuple(str(c) for c in grp["channel"].tolist()) if "channel" in grp.columns else ()
        ts_str = str(ts_min)[:16]
        msg = (
            f"Simultaneous airings at {ts_str} (cluster {cid}: {', '.join(spot_ids)} across "
            f"{', '.join(channels)}): aggregate traffic alone cannot separate simultaneous spots "
            "with identical response curves without external weighting priors."
        )
        warnings.append(
            IdentifiabilityWarning(
                cluster_id=cid,
                timestamp_minute=ts_str,
                spot_ids=spot_ids,
                channels=channels,
                message=msg,
            )
        )

    return warnings


def _bootstrap_lift_ci(
    df: pd.DataFrame,
    lift_col: str = "incremental_lift",
    n_bootstrap: int = 1000,
    confidence: float = 0.95,
    seed: int = 42,
) -> tuple[float | None, float | None, str]:
    """Cluster-aware percentile bootstrap CI for aggregate lift.

    Spots sharing a `collision_cluster_id` are grouped into a single resampling
    block so correlated residuals inside an overlapping cluster are resampled
    together.
    """
    valid = df[df[lift_col].notna()].copy()
    if valid.empty:
        return None, None, "Insufficient Data"

    # Build resampling blocks: cluster_id for overlapping spots, unique row id for isolated
    block_sums: list[float] = []
    if "collision_cluster_id" in valid.columns:
        has_cid = valid["collision_cluster_id"].notna()
        for _, grp in valid[has_cid].groupby("collision_cluster_id"):
            block_sums.append(float(grp[lift_col].sum()))
        for val in valid.loc[~has_cid, lift_col].to_numpy(dtype=np.float64):
            block_sums.append(float(val))
    else:
        block_sums = [float(v) for v in valid[lift_col].to_numpy(dtype=np.float64)]

    n_blocks = len(block_sums)
    if n_blocks < 3:
        return None, None, "Insufficient Data"

    arr = np.asarray(block_sums, dtype=np.float64)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n_blocks, size=(n_bootstrap, n_blocks))
    boot_totals = arr[idx].sum(axis=1)

    alpha = (1.0 - confidence) / 2.0
    ci_low = float(np.quantile(boot_totals, alpha))
    ci_high = float(np.quantile(boot_totals, 1.0 - alpha))
    p10 = float(np.quantile(boot_totals, 0.10))

    if ci_low > 0.0:
        evidence = "Strong"
    elif ci_high < 0.0:
        evidence = "Negative"
    elif p10 > 0.0:
        evidence = "Moderate"
    else:
        evidence = "Inconclusive"

    return round(ci_low, 1), round(ci_high, 1), evidence


def summarize_with_uncertainty(
    results_df: pd.DataFrame,
    group_col: str | None = "channel",
    lift_col: str = "incremental_lift",
    n_bootstrap: int = 1000,
    confidence: float = 0.95,
    seed: int = 42,
) -> pd.DataFrame:
    """Compute group-level (e.g. station) and campaign-level lift with 95% bootstrap CIs.

    Excludes spots with missing/insufficient coverage (`incremental_lift` is NaN)
    from eligible spend and CPIV calculations.

    Args:
        results_df: Spot-level DataFrame from ``analyze_spots()``.
        group_col: Column to group by (default: ``"channel"``). If ``None``,
            returns a single campaign-level summary row.
        lift_col: Lift column to aggregate (default: ``"incremental_lift"``).
        n_bootstrap: Number of cluster-block bootstrap resamples (default: 1000).
        confidence: Confidence level in (0, 1) (default: 0.95).
        seed: Random seed for reproducible intervals.

    Returns:
        DataFrame with columns: ``group``, ``spots``, ``excluded_spots``,
        ``spend``, ``estimated_lift``, ``ci_low``, ``ci_high``, ``cpiv``,
        and ``evidence``.
    """
    if results_df.empty:
        return pd.DataFrame(
            columns=[
                "group",
                "spots",
                "excluded_spots",
                "spend",
                "estimated_lift",
                "ci_low",
                "ci_high",
                "cpiv",
                "evidence",
            ]
        )

    rows = []
    if group_col is not None and group_col in results_df.columns:
        for i, (g_val, grp) in enumerate(results_df.groupby(group_col, sort=True)):
            valid = grp[grp[lift_col].notna()]
            excluded = len(grp) - len(valid)
            spend = float(valid["cost"].sum()) if "cost" in valid.columns else 0.0
            lift = float(valid[lift_col].sum()) if not valid.empty else 0.0
            cpiv = round(spend / lift, 2) if lift > 0.0 else None
            ci_low, ci_high, evidence = _bootstrap_lift_ci(
                valid,
                lift_col=lift_col,
                n_bootstrap=n_bootstrap,
                confidence=confidence,
                seed=seed + i + 1,
            )
            rows.append({
                "group": str(g_val),
                "spots": len(valid),
                "excluded_spots": excluded,
                "spend": round(spend, 2),
                "estimated_lift": round(lift, 1),
                "ci_low": ci_low,
                "ci_high": ci_high,
                "cpiv": cpiv,
                "evidence": evidence,
            })

    # Always append overall Campaign row
    valid_all = results_df[results_df[lift_col].notna()]
    excluded_all = len(results_df) - len(valid_all)
    spend_all = float(valid_all["cost"].sum()) if "cost" in valid_all.columns else 0.0
    lift_all = float(valid_all[lift_col].sum()) if not valid_all.empty else 0.0
    cpiv_all = round(spend_all / lift_all, 2) if lift_all > 0.0 else None
    ci_low_all, ci_high_all, evidence_all = _bootstrap_lift_ci(
        valid_all,
        lift_col=lift_col,
        n_bootstrap=n_bootstrap,
        confidence=confidence,
        seed=seed,
    )
    rows.append({
        "group": "Campaign Total",
        "spots": len(valid_all),
        "excluded_spots": excluded_all,
        "spend": round(spend_all, 2),
        "estimated_lift": round(lift_all, 1),
        "ci_low": ci_low_all,
        "ci_high": ci_high_all,
        "cpiv": cpiv_all,
        "evidence": evidence_all,
    })

    return pd.DataFrame(rows)
