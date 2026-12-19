"""Regression tests for P0 calculation reliability fixes:
1. Incomplete telemetry coverage in overlapping collision clusters.
2. Consistent cluster-level weighting (preventing GRP/cost unit mixing).
3. Aggregate campaign CPIV, median/mean spot CPIV, and spend disclosures.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

import spotlift as sl
from spotlift.core.single_spot import analyze_spots_core
from spotlift.core.weighted_share import resolve_cluster_weights
from spotlift.io.markdown_report import generate_markdown_summary


def _make_constant_baseline_fn(base_val: float = 100.0):
    """Deterministic constant baseline for exact analytical checks."""

    def _baseline(
        telemetry_series: pd.Series,
        spot_timestamps: list,
        window_minutes: int = 8,
        pre_window_minutes: int = 15,
        baseline_days: int = 21,
    ):
        raw_base = pd.Series(base_val, index=telemetry_series.index, dtype=np.float64)
        alphas = {ts: 1.0 for ts in spot_timestamps}
        return raw_base, alphas

    return _baseline


# ---------------------------------------------------------------------------
# P0-1: Incomplete telemetry handling in overlapping clusters
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["weighted_share", "naive_proportional"])
def test_truncated_overlapping_telemetry_flagged_insufficient(method: str):
    """Reproduces the truncated overlapping export bug: 2 overlapping spots
    when only 4 minutes of telemetry are available must be marked
    `insufficient_coverage` with `coverage_pct == 50.0` and excluded from KPIs.
    """
    t0 = datetime(2026, 3, 15, 20, 0, 0, tzinfo=timezone.utc)
    airings = pd.DataFrame([
        {
            "spot_id": "S1",
            "timestamp": t0,
            "channel": "RTL",
            "creative_id": "C1",
            "cost": 100.0,
            "grp": 2.0,
        },
        {
            "spot_id": "S2",
            "timestamp": t0 + timedelta(minutes=2),
            "channel": "VOX",
            "creative_id": "C2",
            "cost": 100.0,
            "grp": 2.0,
        },
    ])

    # Complete telemetry: 10 minutes [20:00 .. 20:09], +10 visitors/min above 100 baseline
    full_times = [t0 + timedelta(minutes=i) for i in range(10)]
    full_web = pd.DataFrame({
        "timestamp": full_times,
        "channel_source": "ga4_direct_organic_sessions",
        "value": [110.0] * 10,
    })

    full_res = analyze_spots_core(
        airings=airings,
        web_telemetry=full_web,
        window_minutes=8,
        baseline_fn=_make_constant_baseline_fn(100.0),
        collision_attribution=method,
    )
    assert full_res["incremental_lift"].notna().all()
    assert full_res["incremental_lift"].sum() == pytest.approx(100.0)
    assert (full_res["coverage_pct"] == 100.0).all()

    # Truncated telemetry: only 4 minutes [20:00 .. 20:03]
    trunc_times = [t0 + timedelta(minutes=i) for i in range(4)]
    trunc_web = pd.DataFrame({
        "timestamp": trunc_times,
        "channel_source": "ga4_direct_organic_sessions",
        "value": [110.0] * 4,
    })

    trunc_res = analyze_spots_core(
        airings=airings,
        web_telemetry=trunc_web,
        window_minutes=8,
        baseline_fn=_make_constant_baseline_fn(100.0),
        collision_attribution=method,
    )
    assert (trunc_res["attribution_method"] == "insufficient_coverage").all()
    assert trunc_res["incremental_lift"].isna().all()
    assert trunc_res["cpiv"].isna().all()
    s1_cov = trunc_res.loc[trunc_res["spot_id"] == "S1", "coverage_pct"].iloc[0]
    s2_cov = trunc_res.loc[trunc_res["spot_id"] == "S2", "coverage_pct"].iloc[0]
    assert s1_cov == pytest.approx(50.0)  # 4 of 8 minutes
    assert s2_cov == pytest.approx(25.0)  # 2 of 8 minutes


@pytest.mark.parametrize("method", ["weighted_share", "naive_proportional"])
def test_partial_cluster_truncation_keeps_complete_spot_flags_incomplete(method: str):
    """When Spot 1 has 8/8 minutes and Spot 2 (starting 4 min later) has only 4/8 minutes,
    Spot 1 is attributed (coverage_pct=100.0) and Spot 2 is flagged insufficient_coverage (50.0).
    """
    t0 = datetime(2026, 3, 15, 20, 0, 0, tzinfo=timezone.utc)
    airings = pd.DataFrame([
        {
            "spot_id": "S1",
            "timestamp": t0,
            "channel": "RTL",
            "creative_id": "C1",
            "cost": 100.0,
            "grp": 2.0,
        },
        {
            "spot_id": "S2",
            "timestamp": t0 + timedelta(minutes=4),
            "channel": "VOX",
            "creative_id": "C2",
            "cost": 100.0,
            "grp": 2.0,
        },
    ])

    # Telemetry covers [20:00 .. 20:07] -> full 8 min for S1, only 4 min for S2
    times = [t0 + timedelta(minutes=i) for i in range(8)]
    web = pd.DataFrame({
        "timestamp": times,
        "channel_source": "ga4_direct_organic_sessions",
        "value": [110.0] * 8,
    })

    res = analyze_spots_core(
        airings=airings,
        web_telemetry=web,
        window_minutes=8,
        baseline_fn=_make_constant_baseline_fn(100.0),
        collision_attribution=method,
    )
    s1 = res[res["spot_id"] == "S1"].iloc[0]
    s2 = res[res["spot_id"] == "S2"].iloc[0]

    assert s1["coverage_pct"] == pytest.approx(100.0)
    assert pd.notna(s1["incremental_lift"])
    # S1 gets 4 solo minutes * 10 + 4 shared minutes * 5 = 60
    assert s1["incremental_lift"] == pytest.approx(60.0)

    assert s2["attribution_method"] == "insufficient_coverage"
    assert s2["coverage_pct"] == pytest.approx(50.0)
    assert pd.isna(s2["incremental_lift"])
    assert pd.isna(s2["cpiv"])


# ---------------------------------------------------------------------------
# P0-2: Prevent mixing GRPs and monetary values in collision clusters
# ---------------------------------------------------------------------------


def test_resolve_cluster_weights_never_mixes_grp_and_cost():
    """RTL has GRP=2.5, cost=3000; VOX has missing GRP, cost=1500.
    Must fall back to 'cost' for the entire cluster -> 2/3 vs 1/3, NOT 0.17% vs 99.83%.
    """
    df_mixed = pd.DataFrame([
        {"spot_id": "RTL_1", "grp": 2.5, "cost": 3000.0},
        {"spot_id": "VOX_1", "grp": np.nan, "cost": 1500.0},
    ])
    w, method = resolve_cluster_weights(df_mixed)
    assert method == "cost"
    assert w.tolist() == pytest.approx([3000.0, 1500.0])

    # All valid GRPs -> 'grp'
    df_grp = pd.DataFrame([
        {"spot_id": "RTL_1", "grp": 2.5, "cost": 3000.0},
        {"spot_id": "VOX_1", "grp": 5.0, "cost": 1500.0},
    ])
    w_grp, method_grp = resolve_cluster_weights(df_grp)
    assert method_grp == "grp"
    assert w_grp.tolist() == pytest.approx([2.5, 5.0])

    # Both incomplete -> 'equal'
    df_incomplete = pd.DataFrame([
        {"spot_id": "RTL_1", "grp": 2.5, "cost": 0.0},
        {"spot_id": "VOX_1", "grp": 0.0, "cost": 1500.0},
    ])
    w_eq, method_eq = resolve_cluster_weights(df_incomplete)
    assert method_eq == "equal"
    assert w_eq.tolist() == pytest.approx([1.0, 1.0])

    # Valid custom weights -> 'custom'
    w_cust, method_cust = resolve_cluster_weights(df_incomplete, custom_weights=[3.0, 1.0])
    assert method_cust == "custom"
    assert w_cust.tolist() == pytest.approx([3.0, 1.0])

    # Invalid custom weights raise ValueError
    with pytest.raises(ValueError, match="strictly positive"):
        resolve_cluster_weights(df_incomplete, custom_weights=[0.0, 1.0])
    with pytest.raises(ValueError, match="must match cluster size"):
        resolve_cluster_weights(df_incomplete, custom_weights=[1.0])


@pytest.mark.parametrize("method", ["weighted_share", "naive_proportional"])
def test_simultaneous_mixed_grp_cost_attribution_fair_split(method: str):
    """End-to-end check: RTL (GRP=2.5, €3000) and VOX (GRP=NaN, €1500) airing
    simultaneously with +120 total surplus must allocate 80 to RTL (66.7%)
    and 40 to VOX (33.3%) with weighting_method='cost'.
    """
    t0 = datetime(2026, 3, 15, 20, 15, 0, tzinfo=timezone.utc)
    airings = pd.DataFrame([
        {
            "spot_id": "RTL_1",
            "timestamp": t0,
            "channel": "RTL",
            "creative_id": "C1",
            "cost": 3000.0,
            "grp": 2.5,
        },
        {
            "spot_id": "VOX_1",
            "timestamp": t0,
            "channel": "VOX",
            "creative_id": "C2",
            "cost": 1500.0,
            "grp": np.nan,
        },
    ])

    times = [t0 + timedelta(minutes=i) for i in range(8)]
    web = pd.DataFrame({
        "timestamp": times,
        "channel_source": "ga4_direct_organic_sessions",
        "value": [115.0] * 8,  # +15/min * 8 min = +120 total lift
    })

    res = analyze_spots_core(
        airings=airings,
        web_telemetry=web,
        window_minutes=8,
        baseline_fn=_make_constant_baseline_fn(100.0),
        collision_attribution=method,
    )
    rtl = res[res["spot_id"] == "RTL_1"].iloc[0]
    vox = res[res["spot_id"] == "VOX_1"].iloc[0]

    assert rtl["weighting_method"] == "cost"
    assert vox["weighting_method"] == "cost"
    assert rtl["incremental_lift"] == pytest.approx(80.0)
    assert vox["incremental_lift"] == pytest.approx(40.0)


# ---------------------------------------------------------------------------
# P0-3: Aggregate campaign CPIV reporting & disclosures
# ---------------------------------------------------------------------------


def test_markdown_summary_reports_campaign_median_mean_cpiv_and_exclusions():
    """Campaign with Spot A (€1000, +1000 lift, CPIV €1), Spot B (€1000, +100 lift, CPIV €10),
    Spot C (€500, insufficient_coverage), and Spot D (€200, -100 lift):
    - Eligible spend = €2,200 (A + B + D), excluded spend = €500 (C)
    - Total signed lift = 1000 + 100 - 100 = 1000
    - Campaign CPIV = €2,200 / 1,000 = €2.20 (NOT arithmetic mean €5.50)
    - Median & Mean spot CPIV = €5.50
    """
    t0 = datetime(2026, 3, 15, 20, 0, 0, tzinfo=timezone.utc)
    results_df = pd.DataFrame([
        {
            "spot_id": "A",
            "timestamp": t0,
            "channel": "RTL",
            "creative_id": "C1",
            "cost": 1000.0,
            "grp": 2.0,
            "baseline_volume": 500.0,
            "observed_volume": 1500.0,
            "incremental_lift": 1000.0,
            "cpiv": 1.0,
            "is_overlapping": False,
            "attribution_method": "single_spot_diurnal_exact",
        },
        {
            "spot_id": "B",
            "timestamp": t0 + timedelta(hours=1),
            "channel": "VOX",
            "creative_id": "C1",
            "cost": 1000.0,
            "grp": 2.0,
            "baseline_volume": 500.0,
            "observed_volume": 600.0,
            "incremental_lift": 100.0,
            "cpiv": 10.0,
            "is_overlapping": False,
            "attribution_method": "single_spot_diurnal_exact",
        },
        {
            "spot_id": "C",
            "timestamp": t0 + timedelta(hours=2),
            "channel": "SAT1",
            "creative_id": "C1",
            "cost": 500.0,
            "grp": 1.0,
            "baseline_volume": None,
            "observed_volume": None,
            "incremental_lift": None,
            "cpiv": None,
            "is_overlapping": False,
            "attribution_method": "insufficient_coverage",
        },
        {
            "spot_id": "D",
            "timestamp": t0 + timedelta(hours=3),
            "channel": "RTL",
            "creative_id": "C1",
            "cost": 200.0,
            "grp": 0.5,
            "baseline_volume": 500.0,
            "observed_volume": 400.0,
            "incremental_lift": -100.0,
            "cpiv": None,
            "is_overlapping": False,
            "attribution_method": "single_spot_diurnal_exact",
        },
    ])

    md = generate_markdown_summary(results_df, currency="€")
    assert "€2,200.00" in md  # Eligible spend
    assert "€500.00" in md    # Excluded insufficient spend
    assert "€200.00" in md    # Non-positive lift spend
    assert "€2.20" in md      # Campaign CPIV (Blended)
    assert "€5.50" in md      # Median & Mean Spot CPIV
    assert f"v{sl.__version__}" in md


def test_markdown_summary_undefined_cpiv_when_aggregate_lift_nonpositive():
    t0 = datetime(2026, 3, 15, 20, 0, 0, tzinfo=timezone.utc)
    results_df = pd.DataFrame([
        {
            "spot_id": "A",
            "timestamp": t0,
            "channel": "RTL",
            "creative_id": "C1",
            "cost": 1000.0,
            "grp": 2.0,
            "baseline_volume": 500.0,
            "observed_volume": 450.0,
            "incremental_lift": -50.0,
            "cpiv": None,
            "is_overlapping": False,
            "attribution_method": "single_spot_diurnal_exact",
        },
    ])
    md = generate_markdown_summary(results_df, currency="€")
    assert "Undefined (Non-positive lift)" in md
