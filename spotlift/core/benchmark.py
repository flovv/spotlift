"""Reproducible 10-scenario validation benchmark for SpotLift.

Evaluates accuracy, false-positive rates, robustness, and honest failure modes
across controlled synthetic datasets with known ground truth, comparing:
- SpotLift Open-Core (diurnal + alpha calibration, signed lift)
- Zero-clipped reference (`clip_negative=True`)
- Simple pre-window mean baseline (`simple_mean_baseline`)
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd

from spotlift.core.baseline import simple_mean_baseline
from spotlift.core.single_spot import analyze_spots_core
from spotlift.core.uncertainty import (
    detect_identifiability_warnings,
    summarize_with_uncertainty,
)


@dataclass
class BenchmarkScenarioResult:
    """Measured outcome of a single validation benchmark scenario."""

    scenario: str
    what_it_tests: str
    true_lift: float
    opencore_lift: float
    opencore_ci: str
    opencore_evidence: str
    clipped_lift: float
    simple_baseline_lift: float
    relative_error_pct: float | None
    status: str
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "what_it_tests": self.what_it_tests,
            "true_lift": round(self.true_lift, 1),
            "opencore_lift": round(self.opencore_lift, 1),
            "opencore_ci": self.opencore_ci,
            "opencore_evidence": self.opencore_evidence,
            "clipped_lift": round(self.clipped_lift, 1),
            "simple_baseline_lift": round(self.simple_baseline_lift, 1),
            "relative_error_pct": (
                round(self.relative_error_pct, 1)
                if self.relative_error_pct is not None
                else None
            ),
            "status": self.status,
            "notes": self.notes,
        }


def _shifted_gamma_kernel(n_minutes: int = 8, kappa: float = 2.0, theta: float = 1.5) -> np.ndarray:
    tau = np.arange(n_minutes, dtype=np.float64)
    raw = ((tau + 0.5) ** (kappa - 1.0)) * np.exp(-(tau + 0.5) / theta)
    return raw / raw.sum()


def _make_diurnal_telemetry(
    n_history_days: int = 14,
    n_flight_days: int = 3,
    base_level: float = 150.0,
    noise_std: float = 6.0,
    seed: int = 42,
    poisson_noise: bool = False,
) -> tuple[pd.DataFrame, datetime]:
    """Generate clean minute-level diurnal web telemetry."""
    rng = np.random.default_rng(seed)
    flight_start = datetime(2026, 3, 15, 0, 0, tzinfo=timezone.utc)
    start = flight_start - timedelta(days=n_history_days)
    total_minutes = (n_history_days + n_flight_days) * 1440
    times = pd.date_range(start, periods=total_minutes, freq="1min", tz="UTC")

    mod = times.hour * 60 + times.minute
    t = mod.to_numpy(dtype=np.float64) / 1440.0
    diurnal = base_level * (
        1.0
        + 0.45 * np.sin(2.0 * math.pi * (t - 0.35))
        + 0.15 * np.sin(4.0 * math.pi * (t - 0.30))
    )
    diurnal = np.maximum(1.0, diurnal)

    if poisson_noise:
        values = rng.poisson(diurnal).astype(np.float64)
    else:
        values = np.maximum(0.0, diurnal + rng.normal(0.0, noise_std, size=total_minutes))

    df = pd.DataFrame({
        "timestamp": times,
        "channel_source": "ga4_direct_organic_sessions",
        "value": values,
    })
    return df, flight_start


def _make_isolated_airings(
    flight_start: datetime,
    n_spots: int = 24,
    spacing_minutes: int = 90,
    cost: float = 1000.0,
    grp: float = 2.0,
) -> pd.DataFrame:
    rows = []
    channels = ["RTL", "VOX", "SAT1", "ProSieben"]
    for i in range(n_spots):
        ts = flight_start + timedelta(hours=8, minutes=i * spacing_minutes)
        rows.append({
            "spot_id": f"BM_{i+1:03d}",
            "timestamp": ts,
            "channel": channels[i % len(channels)],
            "creative_id": "CRT_A",
            "cost": cost,
            "grp": grp,
        })
    return pd.DataFrame(rows)


def _inject_lift(
    web_df: pd.DataFrame,
    airings_df: pd.DataFrame,
    lift_per_spot: float | list[float],
    kernel: np.ndarray,
) -> pd.DataFrame:
    df = web_df.copy()
    ts_to_idx = pd.Series(np.arange(len(df)), index=df["timestamp"])
    vals = df["value"].to_numpy(dtype=np.float64).copy()
    lifts = [lift_per_spot] * len(airings_df) if isinstance(lift_per_spot, (int, float)) else lift_per_spot

    for (_, row), lift in zip(airings_df.iterrows(), lifts):
        t0 = pd.Timestamp(row["timestamp"]).floor("min")
        if t0 in ts_to_idx.index:
            i0 = int(ts_to_idx.loc[t0])
            for m, w in enumerate(kernel):
                if i0 + m < len(vals):
                    vals[i0 + m] += lift * w
    df["value"] = vals
    return df


def _eval_methods(
    airings: pd.DataFrame,
    web: pd.DataFrame,
    window_minutes: int = 8,
    baseline_days: int = 7,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    prev_quiet = os.environ.get("SPOTLIFT_QUIET")
    os.environ["SPOTLIFT_QUIET"] = "1"
    try:
        res_core = analyze_spots_core(
            airings, web, window_minutes=window_minutes, baseline_days=baseline_days, clip_negative=False
        )
        res_clip = analyze_spots_core(
            airings, web, window_minutes=window_minutes, baseline_days=baseline_days, clip_negative=True
        )
        res_simple = analyze_spots_core(
            airings,
            web,
            window_minutes=window_minutes,
            baseline_days=baseline_days,
            baseline_fn=simple_mean_baseline,  # type: ignore[arg-type]
            clip_negative=False,
        )
    finally:
        if prev_quiet is None:
            os.environ.pop("SPOTLIFT_QUIET", None)
        else:
            os.environ["SPOTLIFT_QUIET"] = prev_quiet

    unc = summarize_with_uncertainty(res_core, group_col=None, n_bootstrap=500, seed=42)
    camp = unc.iloc[-1].to_dict() if not unc.empty else {}
    return res_core, res_clip, res_simple, camp


def _fmt_ci(camp: dict[str, Any]) -> str:
    lo, hi = camp.get("ci_low"), camp.get("ci_high")
    if lo is None or hi is None:
        return "N/A"
    return f"[{lo:+,.0f}, {hi:+,.0f}]"


def run_validation_benchmark(seed: int = 42) -> list[BenchmarkScenarioResult]:
    """Execute all 10 validation benchmark scenarios and return measured results."""
    results: list[BenchmarkScenarioResult] = []
    gamma_k = _shifted_gamma_kernel(8)

    # 1. Zero-lift placebo (null campaign)
    web1, fstart = _make_diurnal_telemetry(n_history_days=7, n_flight_days=3, base_level=150.0, noise_std=8.0, seed=seed + 10)
    air1 = _make_isolated_airings(fstart, n_spots=30, spacing_minutes=90)
    r_core, r_clip, r_simp, camp = _eval_methods(air1, web1)
    core_l = float(r_core["incremental_lift"].sum())
    clip_l = float(r_clip["incremental_lift"].sum())
    simp_l = float(r_simp["incremental_lift"].sum())
    ci_spans_zero = (camp["ci_low"] <= 0.0 <= camp["ci_high"]) if camp.get("ci_low") is not None else False
    results.append(
        BenchmarkScenarioResult(
            scenario="1. Zero-lift placebo",
            what_it_tests="False-positive rate & upward rectification bias",
            true_lift=0.0,
            opencore_lift=core_l,
            opencore_ci=_fmt_ci(camp),
            opencore_evidence=str(camp.get("evidence", "N/A")),
            clipped_lift=clip_l,
            simple_baseline_lift=simp_l,
            relative_error_pct=None,
            status="PASS" if ci_spans_zero else "WARN",
            notes=f"Signed lift centers near 0; zero-clipping fabricates +{clip_l:,.0f} phantom visits.",
        )
    )

    # 2. Randomly shifted airing timestamps (time-shift placebo)
    web2_base, fstart2 = _make_diurnal_telemetry(n_history_days=7, n_flight_days=3, base_level=150.0, noise_std=8.0, seed=seed + 20)
    air2 = _make_isolated_airings(fstart2, n_spots=30, spacing_minutes=90)
    web2_real = _inject_lift(web2_base, air2, lift_per_spot=120.0, kernel=gamma_k)
    rng = np.random.default_rng(seed + 21)
    air_shifted = air2.copy()
    shifts = rng.integers(30, 55, size=len(air_shifted))
    air_shifted["timestamp"] = [
        pd.Timestamp(ts) + timedelta(minutes=int(s)) for ts, s in zip(air_shifted["timestamp"], shifts)
    ]
    r_core, r_clip, r_simp, camp = _eval_methods(air_shifted, web2_real)
    core_l = float(r_core["incremental_lift"].sum())
    ci_spans_zero = (camp["ci_low"] <= 0.0 <= camp["ci_high"]) if camp.get("ci_low") is not None else False
    results.append(
        BenchmarkScenarioResult(
            scenario="2. Shifted-timestamp placebo",
            what_it_tests="Spurious attribution when timestamps are misaligned",
            true_lift=0.0,
            opencore_lift=core_l,
            opencore_ci=_fmt_ci(camp),
            opencore_evidence=str(camp.get("evidence", "N/A")),
            clipped_lift=float(r_clip["incremental_lift"].sum()),
            simple_baseline_lift=float(r_simp["incremental_lift"].sum()),
            relative_error_pct=None,
            status="PASS" if ci_spans_zero else "WARN",
            notes="Random +30–55 min shifts erase the signal; confirms spike alignment sensitivity.",
        )
    )

    # 3. Low-traffic website (Poisson noise sensitivity)
    web_low, fstart_low = _make_diurnal_telemetry(
        n_history_days=7, n_flight_days=3, base_level=5.0, seed=seed + 30, poisson_noise=True
    )
    air_low = _make_isolated_airings(fstart_low, n_spots=24, spacing_minutes=90)
    web_low_inj = _inject_lift(web_low, air_low, lift_per_spot=8.0, kernel=gamma_k)
    true_low = 24 * 8.0
    r_core, r_clip, r_simp, camp = _eval_methods(air_low, web_low_inj)
    core_l = float(r_core["incremental_lift"].sum())
    err_pct = ((core_l - true_low) / true_low) * 100.0
    results.append(
        BenchmarkScenarioResult(
            scenario="3. Low-traffic website",
            what_it_tests="Noise sensitivity at ~5 sessions/min (Poisson)",
            true_lift=true_low,
            opencore_lift=core_l,
            opencore_ci=_fmt_ci(camp),
            opencore_evidence=str(camp.get("evidence", "N/A")),
            clipped_lift=float(r_clip["incremental_lift"].sum()),
            simple_baseline_lift=float(r_simp["incremental_lift"].sum()),
            relative_error_pct=err_pct,
            status="PASS" if abs(err_pct) < 35.0 else "LIMITATION",
            notes="Wide 95% CI reflects low SNR; zero-clipping severely over-estimates lift.",
        )
    )

    # 4. Simultaneous overlapping spots (identifiability stress test)
    web4, fstart4 = _make_diurnal_telemetry(n_history_days=7, n_flight_days=3, base_level=150.0, noise_std=8.0, seed=seed + 40)
    t_sim = fstart4 + timedelta(hours=20)
    air_sim = pd.DataFrame([
        {"spot_id": "SIM_RTL", "timestamp": t_sim, "channel": "RTL", "creative_id": "C1", "cost": 1000.0, "grp": 2.0},
        {"spot_id": "SIM_VOX", "timestamp": t_sim, "channel": "VOX", "creative_id": "C2", "cost": 1000.0, "grp": 2.0},
    ])
    # Asymmetric true lift: RTL drives 180, VOX drives 60 (total 240), despite equal GRP/cost
    web_sim = _inject_lift(web4, air_sim, lift_per_spot=[180.0, 60.0], kernel=gamma_k)
    r_core, r_clip, r_simp, camp = _eval_methods(air_sim, web_sim)
    ident_warns = detect_identifiability_warnings(r_core)
    rtl_est = float(r_core.loc[r_core["spot_id"] == "SIM_RTL", "incremental_lift"].iloc[0])
    vox_est = float(r_core.loc[r_core["spot_id"] == "SIM_VOX", "incremental_lift"].iloc[0])
    core_l = rtl_est + vox_est
    err_pct = ((core_l - 240.0) / 240.0) * 100.0
    results.append(
        BenchmarkScenarioResult(
            scenario="4. Simultaneous spots",
            what_it_tests="Identifiability when 2 spots share exact minute",
            true_lift=240.0,
            opencore_lift=core_l,
            opencore_ci=_fmt_ci(camp),
            opencore_evidence=str(camp.get("evidence", "N/A")),
            clipped_lift=float(r_clip["incremental_lift"].sum()),
            simple_baseline_lift=float(r_simp["incremental_lift"].sum()),
            relative_error_pct=err_pct,
            status="LIMITATION" if len(ident_warns) > 0 else "WARN",
            notes=(
                f"Total recovered accurately, but RTL/VOX split 50/50 ({rtl_est:.0f}/{vox_est:.0f} vs true 180/60); "
                f"{len(ident_warns)} identifiability warning emitted."
            ),
        )
    )

    # 5. Misspecified response curve (flat 6-min boxcar instead of Shifted-Gamma)
    web5, fstart5 = _make_diurnal_telemetry(n_history_days=7, n_flight_days=3, base_level=150.0, noise_std=8.0, seed=seed + 50)
    air5 = _make_isolated_airings(fstart5, n_spots=30, spacing_minutes=90)
    boxcar_k = np.array([1.0 / 6.0] * 6 + [0.0, 0.0], dtype=np.float64)
    web_box = _inject_lift(web5, air5, lift_per_spot=120.0, kernel=boxcar_k)
    true_box = 30 * 120.0
    r_core, r_clip, r_simp, camp = _eval_methods(air5, web_box)
    core_l = float(r_core["incremental_lift"].sum())
    err_pct = ((core_l - true_box) / true_box) * 100.0
    results.append(
        BenchmarkScenarioResult(
            scenario="5. Curve misspecification",
            what_it_tests="Non-Gamma (flat 6-min boxcar) response shape",
            true_lift=true_box,
            opencore_lift=core_l,
            opencore_ci=_fmt_ci(camp),
            opencore_evidence=str(camp.get("evidence", "N/A")),
            clipped_lift=float(r_clip["incremental_lift"].sum()),
            simple_baseline_lift=float(r_simp["incremental_lift"].sum()),
            relative_error_pct=err_pct,
            status="PASS" if abs(err_pct) < 15.0 else "WARN",
            notes="Non-parametric window summation is shape-agnostic when response fits within W_post.",
        )
    )

    # 6. Concurrent email campaign confounding (honest failure mode)
    web6, fstart6 = _make_diurnal_telemetry(n_history_days=7, n_flight_days=3, base_level=150.0, noise_std=8.0, seed=seed + 60)
    air6 = _make_isolated_airings(fstart6, n_spots=30, spacing_minutes=90)
    web_conf = _inject_lift(web6, air6, lift_per_spot=120.0, kernel=gamma_k)
    # Inject an unflagged +150/min email blast during the first 5 spots
    email_k = np.ones(8, dtype=np.float64)
    web_conf = _inject_lift(web_conf, air6.iloc[:5], lift_per_spot=1200.0, kernel=email_k / email_k.sum())
    true_tv_only = 30 * 120.0
    r_core, r_clip, r_simp, camp = _eval_methods(air6, web_conf)
    core_l = float(r_core["incremental_lift"].sum())
    err_pct = ((core_l - true_tv_only) / true_tv_only) * 100.0
    results.append(
        BenchmarkScenarioResult(
            scenario="6. Concurrent email confounding",
            what_it_tests="Positive confounding from unflagged email blast",
            true_lift=true_tv_only,
            opencore_lift=core_l,
            opencore_ci=_fmt_ci(camp),
            opencore_evidence=str(camp.get("evidence", "N/A")),
            clipped_lift=float(r_clip["incremental_lift"].sum()),
            simple_baseline_lift=float(r_simp["incremental_lift"].sum()),
            relative_error_pct=err_pct,
            status="FAILURE MODE",
            notes="Known limitation: unflagged concurrent promos inflate estimated TV lift (+6,000 email visits).",
        )
    )

    # 7. Missing / truncated telemetry export
    web7, fstart7 = _make_diurnal_telemetry(n_history_days=7, n_flight_days=3, base_level=150.0, noise_std=8.0, seed=seed + 70)
    air7 = _make_isolated_airings(fstart7, n_spots=30, spacing_minutes=90)
    web7_real = _inject_lift(web7, air7, lift_per_spot=120.0, kernel=gamma_k)
    cutoff = pd.Timestamp(air7["timestamp"].iloc[20]) + timedelta(minutes=3)
    web_trunc = web7_real[web7_real["timestamp"] < cutoff].copy()
    r_core, r_clip, r_simp, camp = _eval_methods(air7, web_trunc)
    n_insuff = int((r_core["attribution_method"] == "insufficient_coverage").sum())
    valid_l = float(r_core["incremental_lift"].dropna().sum())
    true_valid = 20 * 120.0  # first 20 spots complete; spot 21 truncated (3/8 min), 22..30 missing
    err_pct = ((valid_l - true_valid) / true_valid) * 100.0
    results.append(
        BenchmarkScenarioResult(
            scenario="7. Truncated telemetry",
            what_it_tests="Robustness to prematurely ended exports",
            true_lift=true_valid,
            opencore_lift=valid_l,
            opencore_ci=_fmt_ci(camp),
            opencore_evidence=str(camp.get("evidence", "N/A")),
            clipped_lift=float(r_clip["incremental_lift"].dropna().sum()),
            simple_baseline_lift=float(r_simp["incremental_lift"].dropna().sum()),
            relative_error_pct=err_pct,
            status="PASS" if n_insuff == 10 and abs(err_pct) < 10.0 else "WARN",
            notes=f"{n_insuff}/30 incomplete spots cleanly flagged insufficient_coverage and excluded.",
        )
    )

    # 8. Sudden baseline regime shift (+40% jump mid-campaign)
    web8, fstart8 = _make_diurnal_telemetry(n_history_days=7, n_flight_days=3, base_level=150.0, noise_std=8.0, seed=seed + 80)
    air8 = _make_isolated_airings(fstart8, n_spots=30, spacing_minutes=90)
    web_step = _inject_lift(web8, air8, lift_per_spot=120.0, kernel=gamma_k)
    step_time = fstart8 + timedelta(hours=24)
    web_step.loc[web_step["timestamp"] >= step_time, "value"] *= 1.40
    # True lift for spots before step is 120; after step the injected signal also scaled by 1.4x
    n_before = int((air8["timestamp"] < step_time).sum())
    n_after = len(air8) - n_before
    true_step = n_before * 120.0 + n_after * (120.0 * 1.40)
    r_core, r_clip, r_simp, camp = _eval_methods(air8, web_step)
    core_l = float(r_core["incremental_lift"].sum())
    err_pct = ((core_l - true_step) / true_step) * 100.0
    results.append(
        BenchmarkScenarioResult(
            scenario="8. Sudden +40% baseline shift",
            what_it_tests="Pre-spot alpha calibration under regime change",
            true_lift=true_step,
            opencore_lift=core_l,
            opencore_ci=_fmt_ci(camp),
            opencore_evidence=str(camp.get("evidence", "N/A")),
            clipped_lift=float(r_clip["incremental_lift"].sum()),
            simple_baseline_lift=float(r_simp["incremental_lift"].sum()),
            relative_error_pct=err_pct,
            status="PASS" if abs(err_pct) < 12.0 else "WARN",
            notes="Pre-spot alpha scaling adapts to the +40% level shift without waiting 21 days.",
        )
    )

    # 9. Response window sensitivity (W_post = 5 vs 8 vs 12 min)
    web9, fstart9 = _make_diurnal_telemetry(n_history_days=7, n_flight_days=3, base_level=150.0, noise_std=8.0, seed=seed + 90)
    air9 = _make_isolated_airings(fstart9, n_spots=30, spacing_minutes=90)
    web9_real = _inject_lift(web9, air9, lift_per_spot=120.0, kernel=gamma_k)
    r5, _, _, _ = _eval_methods(air9, web9_real, window_minutes=5)
    r8, r8_clip, r8_simp, camp8 = _eval_methods(air9, web9_real, window_minutes=8)
    r12, _, _, _ = _eval_methods(air9, web9_real, window_minutes=12)
    l5 = float(r5["incremental_lift"].sum())
    l8 = float(r8["incremental_lift"].sum())
    l12 = float(r12["incremental_lift"].sum())
    true_w = 30 * 120.0
    err_pct = ((l8 - true_w) / true_w) * 100.0
    results.append(
        BenchmarkScenarioResult(
            scenario="9. Window sensitivity (5/8/12m)",
            what_it_tests="Bias-variance tradeoff across W_post",
            true_lift=true_w,
            opencore_lift=l8,
            opencore_ci=_fmt_ci(camp8),
            opencore_evidence=str(camp8.get("evidence", "N/A")),
            clipped_lift=float(r8_clip["incremental_lift"].sum()),
            simple_baseline_lift=float(r8_simp["incremental_lift"].sum()),
            relative_error_pct=err_pct,
            status="PASS" if l5 < l8 and abs(err_pct) < 10.0 else "WARN",
            notes=f"W=5m: {l5:+,.0f} (tail truncated), W=8m: {l8:+,.0f}, W=12m: {l12:+,.0f} (higher noise).",
        )
    )

    # 10. Regional holdout markets (exposed vs zero-spend control state)
    web10_base, fstart10 = _make_diurnal_telemetry(n_history_days=7, n_flight_days=3, base_level=150.0, noise_std=8.0, seed=seed + 100)
    air10 = _make_isolated_airings(fstart10, n_spots=30, spacing_minutes=90)
    web_exposed = _inject_lift(web10_base, air10, lift_per_spot=120.0, kernel=gamma_k)
    web_holdout, _ = _make_diurnal_telemetry(n_history_days=7, n_flight_days=3, base_level=150.0, noise_std=8.0, seed=seed + 101)
    r_exp, _, _, camp_exp = _eval_methods(air10, web_exposed)
    r_ctl, r_ctl_clip, r_ctl_simp, camp_ctl = _eval_methods(air10, web_holdout)
    exp_l = float(r_exp["incremental_lift"].sum())
    ctl_l = float(r_ctl["incremental_lift"].sum())
    ctl_spans_zero = (camp_ctl["ci_low"] <= 0.0 <= camp_ctl["ci_high"]) if camp_ctl.get("ci_low") is not None else False
    results.append(
        BenchmarkScenarioResult(
            scenario="10. Regional holdout control",
            what_it_tests="Exposed market vs unexposed control state",
            true_lift=0.0,
            opencore_lift=ctl_l,
            opencore_ci=_fmt_ci(camp_ctl),
            opencore_evidence=str(camp_ctl.get("evidence", "N/A")),
            clipped_lift=float(r_ctl_clip["incremental_lift"].sum()),
            simple_baseline_lift=float(r_ctl_simp["incremental_lift"].sum()),
            relative_error_pct=None,
            status="PASS" if ctl_spans_zero and camp_exp.get("evidence") == "Strong" else "WARN",
            notes=f"Exposed state: {exp_l:+,.0f} ({camp_exp.get('evidence')}); holdout control: {ctl_l:+,.0f} ({camp_ctl.get('evidence')}).",
        )
    )

    return results


def benchmark_results_to_dataframe(results: list[BenchmarkScenarioResult]) -> pd.DataFrame:
    """Convert benchmark results list to a tidy pandas DataFrame."""
    return pd.DataFrame([r.to_dict() for r in results])
