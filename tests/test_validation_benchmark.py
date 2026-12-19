"""Tests for uncertainty quantification, identifiability warnings, and the
10-scenario validation benchmark (placebo, confounding, sensitivity).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

import spotlift as sl
from spotlift.core.benchmark import (
    benchmark_results_to_dataframe,
    run_validation_benchmark,
)
from spotlift.core.uncertainty import (
    detect_identifiability_warnings,
    summarize_with_uncertainty,
)
from spotlift.io.markdown_report import generate_markdown_summary


def test_summarize_with_uncertainty_evidence_tiers():
    """Verify Strong, Inconclusive, and Insufficient Data evidence labels."""
    t0 = datetime(2026, 3, 15, 20, 0, 0, tzinfo=timezone.utc)
    rows = []
    # RTL: 10 spots with consistent strong positive lift (+100 each)
    for i in range(10):
        rows.append({
            "spot_id": f"RTL_{i}",
            "timestamp": t0 + timedelta(hours=i),
            "channel": "RTL",
            "creative_id": "C1",
            "cost": 500.0,
            "grp": 2.0,
            "baseline_volume": 1000.0,
            "observed_volume": 1100.0,
            "incremental_lift": 100.0 + (i % 3) * 5.0,
            "cpiv": 5.0,
            "is_overlapping": False,
            "collision_cluster_id": None,
            "attribution_method": "single_spot_diurnal_exact",
        })
    # SAT1: 10 spots with zero-mean noisy lift (+50 / -50 alternating)
    for i in range(10):
        lift = 50.0 if i % 2 == 0 else -50.0
        rows.append({
            "spot_id": f"SAT1_{i}",
            "timestamp": t0 + timedelta(hours=i),
            "channel": "SAT1",
            "creative_id": "C1",
            "cost": 500.0,
            "grp": 2.0,
            "baseline_volume": 1000.0,
            "observed_volume": 1000.0 + lift,
            "incremental_lift": lift,
            "cpiv": (500.0 / lift) if lift > 0 else None,
            "is_overlapping": False,
            "collision_cluster_id": None,
            "attribution_method": "single_spot_diurnal_exact",
        })
    # VOX: only 2 spots -> Insufficient Data for bootstrap CI
    for i in range(2):
        rows.append({
            "spot_id": f"VOX_{i}",
            "timestamp": t0 + timedelta(hours=i),
            "channel": "VOX",
            "creative_id": "C1",
            "cost": 500.0,
            "grp": 2.0,
            "baseline_volume": 1000.0,
            "observed_volume": 1050.0,
            "incremental_lift": 50.0,
            "cpiv": 10.0,
            "is_overlapping": False,
            "collision_cluster_id": None,
            "attribution_method": "single_spot_diurnal_exact",
        })

    df = pd.DataFrame(rows)
    unc = summarize_with_uncertainty(df, group_col="channel", n_bootstrap=500, seed=42)

    rtl = unc[unc["group"] == "RTL"].iloc[0]
    sat1 = unc[unc["group"] == "SAT1"].iloc[0]
    vox = unc[unc["group"] == "VOX"].iloc[0]

    assert rtl["evidence"] == "Strong"
    assert rtl["ci_low"] > 0.0
    assert sat1["evidence"] == "Inconclusive"
    assert sat1["ci_low"] <= 0.0 <= sat1["ci_high"]
    assert vox["evidence"] == "Insufficient Data"
    assert pd.isna(vox["ci_low"])


def test_detect_identifiability_warnings_simultaneous_spots():
    """Simultaneous overlapping spots must emit an IdentifiabilityWarning and
    appear in the Markdown campaign summary.
    """
    t0 = datetime(2026, 3, 15, 20, 15, 0, tzinfo=timezone.utc)
    df = pd.DataFrame([
        {
            "spot_id": "S1",
            "timestamp": t0,
            "channel": "RTL",
            "creative_id": "C1",
            "cost": 1000.0,
            "grp": 2.0,
            "baseline_volume": 500.0,
            "observed_volume": 600.0,
            "incremental_lift": 100.0,
            "cpiv": 10.0,
            "is_overlapping": True,
            "collision_cluster_id": 0,
            "attribution_method": "weighted_share_attribution",
        },
        {
            "spot_id": "S2",
            "timestamp": t0 + timedelta(seconds=30),  # same floored minute!
            "channel": "VOX",
            "creative_id": "C2",
            "cost": 1000.0,
            "grp": 2.0,
            "baseline_volume": 500.0,
            "observed_volume": 600.0,
            "incremental_lift": 100.0,
            "cpiv": 10.0,
            "is_overlapping": True,
            "collision_cluster_id": 0,
            "attribution_method": "weighted_share_attribution",
        },
    ])

    warnings = detect_identifiability_warnings(df)
    assert len(warnings) == 1
    assert warnings[0].cluster_id == 0
    assert warnings[0].spot_ids == ("S1", "S2")

    md = generate_markdown_summary(df)
    assert "Simultaneous-Spot Identifiability Limitation" in md
    assert "95% CI" in md
    assert "Evidence" in md


def test_run_validation_benchmark_all_10_scenarios():
    """Execute the full 10-scenario validation benchmark and verify core invariants."""
    results = run_validation_benchmark(seed=42)
    assert len(results) == 10

    df = benchmark_results_to_dataframe(results)
    assert list(df.columns) == [
        "scenario",
        "what_it_tests",
        "true_lift",
        "opencore_lift",
        "opencore_ci",
        "opencore_evidence",
        "clipped_lift",
        "simple_baseline_lift",
        "relative_error_pct",
        "status",
        "notes",
    ]

    by_name = {r.scenario: r for r in results}

    # 1. Zero-lift placebo: signed lift near 0, zero-clipped fabricates positive phantom lift
    s1 = by_name["1. Zero-lift placebo"]
    assert s1.status == "PASS"
    assert s1.clipped_lift > 100.0
    assert abs(s1.opencore_lift) < s1.clipped_lift

    # 2. Shifted-timestamp placebo: CI spans 0
    s2 = by_name["2. Shifted-timestamp placebo"]
    assert s2.status == "PASS"

    # 4. Simultaneous spots: limitation explicitly flagged
    s4 = by_name["4. Simultaneous spots"]
    assert s4.status == "LIMITATION"
    assert "identifiability warning" in s4.notes

    # 5. Curve misspecification: non-parametric integration still recovers within 10%
    s5 = by_name["5. Curve misspecification"]
    assert s5.status == "PASS"

    # 6. Concurrent email confounding: honestly reported as FAILURE MODE with large positive bias
    s6 = by_name["6. Concurrent email confounding"]
    assert s6.status == "FAILURE MODE"
    assert s6.opencore_lift > s6.true_lift + 4000.0

    # 7. Truncated telemetry: incomplete spots cleanly excluded
    s7 = by_name["7. Truncated telemetry"]
    assert s7.status == "PASS"

    # 8. Sudden +40% baseline shift: pre-spot alpha adapts
    s8 = by_name["8. Sudden +40% baseline shift"]
    assert s8.status == "PASS"

    # 9. Window sensitivity: 8m recovers ground truth accurately
    s9 = by_name["9. Window sensitivity (5/8/12m)"]
    assert s9.status == "PASS"

    # 10. Regional holdout control: exposed strong, holdout spans 0
    s10 = by_name["10. Regional holdout control"]
    assert s10.status == "PASS"
    assert hasattr(sl, "run_validation_benchmark")
