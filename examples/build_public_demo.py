"""Deterministic builder for the standalone SpotLift public interactive demo.

Generates ``docs/public/demo/index.html`` from the fixed synthetic DACH
benchmark fixture using only SpotLift Open-Core. Supports ``--check`` to verify
the committed file matches fresh generation without modifying disk.
"""

from __future__ import annotations

import argparse
import html
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

import spotlift as sl
from spotlift.io.fixtures import generate_dach_benchmark_dataset

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
TEMPLATE_PATH = SCRIPT_DIR / "public_demo.html"
OUTPUT_PATH = REPO_ROOT / "docs" / "public" / "demo" / "index.html"

EXPECTED_STATIONS = ("RTL", "ProSieben", "VOX", "Joyn")
FIXTURE_N_DAYS = 14
FIXTURE_N_SPOTS = 600
FIXTURE_SEED = 42
FIXTURE_HISTORY_DAYS = 21


@dataclass(frozen=True)
class StationMetrics:
    station: str
    eligible_airings: int
    total_airings: int
    eligible_spend: float
    estimated_visits: float | None
    cpiv: float | None


@dataclass(frozen=True)
class DemoMetrics:
    engine_version: str
    total_spots: int
    eligible_spots: int
    excluded_spots: int
    eligible_spend: float
    excluded_spend: float
    estimated_visits: float
    ci_low: float | None
    ci_high: float | None
    campaign_cpiv: float | None
    overlapping_spots: int
    overlapping_pct: float
    stations: list[StationMetrics]


def _finite_or_none(val: Any) -> float | None:
    if val is None or pd.isna(val):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def _fmt_eur_whole(val: float) -> str:
    return f"€{round(val):,.0f}"


def _fmt_eur_cpiv(val: float | None) -> str:
    if val is None or not math.isfinite(val):
        return "N/A"
    return f"€{val:,.2f}"


def _fmt_visits_whole(val: float | None) -> str:
    if val is None or not math.isfinite(val):
        return "No estimate"
    return f"{round(val):,.0f}"


def _fmt_interval(ci_low: float | None, ci_high: float | None) -> str:
    if ci_low is None or ci_high is None:
        return "Interval unavailable"
    return f"95% CI: {round(ci_low):+,.0f} to {round(ci_high):+,.0f}"


def compute_demo_metrics(
    spots: pd.DataFrame,
    summary: pd.DataFrame | None = None,
    *,
    engine_version: str | None = None,
) -> DemoMetrics:
    """Aggregate spot-level attribution output into display-ready demo metrics."""
    if spots.empty:
        raise ValueError("Spots DataFrame is empty.")
    if "spot_id" not in spots.columns or spots["spot_id"].nunique() != len(spots):
        raise ValueError("Results must contain one unique row per spot_id.")

    total_spots = len(spots)
    valid_mask = spots["incremental_lift"].notna()
    eligible_df = spots[valid_mask]
    excluded_df = spots[~valid_mask]

    eligible_spots = len(eligible_df)
    if eligible_spots == 0:
        raise ValueError("No eligible spots with non-null incremental_lift.")

    excluded_spots = len(excluded_df)
    eligible_spend = float(eligible_df["cost"].sum())
    excluded_spend = float(excluded_df["cost"].sum()) if excluded_spots > 0 else 0.0
    estimated_visits = float(eligible_df["incremental_lift"].sum())
    campaign_cpiv = (eligible_spend / estimated_visits) if estimated_visits > 0 else None

    if "is_overlapping" in spots.columns:
        overlapping_spots = int(spots["is_overlapping"].fillna(False).sum())
    else:
        overlapping_spots = 0
    overlapping_pct = (overlapping_spots / total_spots * 100.0) if total_spots > 0 else 0.0

    # Extract campaign interval from summary's "Campaign Total" row if present
    ci_low: float | None = None
    ci_high: float | None = None
    if summary is not None and not summary.empty and "group" in summary.columns:
        camp_rows = summary[summary["group"] == "Campaign Total"]
        if not camp_rows.empty:
            ci_low = _finite_or_none(camp_rows.iloc[0].get("ci_low"))
            ci_high = _finite_or_none(camp_rows.iloc[0].get("ci_high"))

    # Aggregate station rows (never include "Campaign Total")
    stations: list[StationMetrics] = []
    for ch_val, grp in spots.groupby("channel", sort=True):
        ch_name = str(ch_val)
        ch_valid = grp[grp["incremental_lift"].notna()]
        ch_elig = len(ch_valid)
        ch_spend = float(ch_valid["cost"].sum()) if ch_elig > 0 else 0.0
        ch_visits = float(ch_valid["incremental_lift"].sum()) if ch_elig > 0 else None
        ch_cpiv = (
            (ch_spend / ch_visits)
            if (ch_elig > 0 and ch_visits is not None and ch_visits > 0)
            else None
        )
        stations.append(
            StationMetrics(
                station=ch_name,
                eligible_airings=ch_elig,
                total_airings=len(grp),
                eligible_spend=ch_spend,
                estimated_visits=ch_visits,
                cpiv=ch_cpiv,
            )
        )

    # Default sort: lowest unrounded CPIV, alphabetical tie-break, unavailable last
    stations.sort(
        key=lambda s: (
            s.cpiv is None,
            s.cpiv if s.cpiv is not None else float("inf"),
            s.station,
        )
    )

    return DemoMetrics(
        engine_version=engine_version or sl.__version__,
        total_spots=total_spots,
        eligible_spots=eligible_spots,
        excluded_spots=excluded_spots,
        eligible_spend=eligible_spend,
        excluded_spend=excluded_spend,
        estimated_visits=estimated_visits,
        ci_low=ci_low,
        ci_high=ci_high,
        campaign_cpiv=campaign_cpiv,
        overlapping_spots=overlapping_spots,
        overlapping_pct=overlapping_pct,
        stations=stations,
    )


def _render_station_rows(stations: list[StationMetrics]) -> str:
    row_lines: list[str] = []
    for s in stations:
        escaped_station = html.escape(s.station, quote=True)
        cpiv_attr = f"{s.cpiv:.10f}" if s.cpiv is not None else ""
        visits_attr = f"{s.estimated_visits:.10f}" if s.estimated_visits is not None else ""
        spend_display = _fmt_eur_whole(s.eligible_spend) if s.eligible_airings > 0 else "€0"
        visits_display = _fmt_visits_whole(s.estimated_visits)
        cpiv_display = _fmt_eur_cpiv(s.cpiv)
        row_lines.append(
            f'            <tr data-station="{escaped_station}" '
            f'data-cpiv="{cpiv_attr}" data-visits="{visits_attr}">\n'
            f'              <td class="station">{escaped_station}</td>\n'
            f'              <td class="num">{s.eligible_airings:,}</td>\n'
            f'              <td class="num">{spend_display}</td>\n'
            f'              <td class="num">{visits_display}</td>\n'
            f'              <td class="num">{cpiv_display}</td>\n'
            f'            </tr>'
        )
    return "\n".join(row_lines)


def render_demo_html(metrics: DemoMetrics, template_text: str | None = None) -> str:
    """Render the standalone demo HTML string from aggregated metrics."""
    tmpl = template_text if template_text is not None else TEMPLATE_PATH.read_text(encoding="utf-8")
    replacements = {
        "{{ENGINE_VERSION}}": html.escape(metrics.engine_version, quote=True),
        "{{FIXTURE_SEED}}": str(FIXTURE_SEED),
        "{{TOTAL_SPOTS}}": f"{metrics.total_spots:,}",
        "{{ELIGIBLE_SPEND}}": _fmt_eur_whole(metrics.eligible_spend),
        "{{ESTIMATED_VISITS}}": _fmt_visits_whole(metrics.estimated_visits),
        "{{VISITS_INTERVAL}}": html.escape(_fmt_interval(metrics.ci_low, metrics.ci_high), quote=True),
        "{{CAMPAIGN_CPIV}}": _fmt_eur_cpiv(metrics.campaign_cpiv),
        "{{AIRINGS_ANALYZED}}": f"{metrics.eligible_spots:,} of {metrics.total_spots:,}",
        "{{EXCLUDED_COUNT}}": f"{metrics.excluded_spots:,}",
        "{{EXCLUDED_SPEND}}": _fmt_eur_whole(metrics.excluded_spend),
        "{{OVERLAP_SUMMARY}}": (
            f"{metrics.overlapping_spots:,} of {metrics.total_spots:,} "
            f"({metrics.overlapping_pct:.1f}%)"
        ),
        "{{STATION_ROWS}}": _render_station_rows(metrics.stations),
    }
    rendered = tmpl
    for token, value in replacements.items():
        rendered = rendered.replace(token, value)
    return rendered


def run_demo_generation() -> DemoMetrics:
    """Run the fixed synthetic DACH Open-Core attribution pass."""
    airings, web, _ = generate_dach_benchmark_dataset(
        n_days=FIXTURE_N_DAYS,
        n_spots=FIXTURE_N_SPOTS,
        seed=FIXTURE_SEED,
        include_baseline_history_days=FIXTURE_HISTORY_DAYS,
    )
    prev_quiet = os.environ.get("SPOTLIFT_QUIET")
    os.environ["SPOTLIFT_QUIET"] = "1"
    try:
        spots = sl.analyze_spots(
            airings,
            web,
            window_minutes=8,
            baseline_days=21,
            clip_negative=False,
            apply_cr_model=False,
            collision_attribution="weighted_share",
        )
    finally:
        if prev_quiet is None:
            os.environ.pop("SPOTLIFT_QUIET", None)
        else:
            os.environ["SPOTLIFT_QUIET"] = prev_quiet

    summary = sl.summarize_with_uncertainty(
        spots,
        group_col="channel",
        n_bootstrap=1000,
        confidence=0.95,
        seed=FIXTURE_SEED,
    )

    # Validation checks required before writing output
    if len(spots) != len(airings) or spots["spot_id"].nunique() != len(airings):
        raise RuntimeError("Expected exactly one unique result row per airing.")
    if summary.empty or "Campaign Total" not in set(summary["group"]):
        raise RuntimeError("Summary is missing required 'Campaign Total' row.")

    metrics = compute_demo_metrics(spots, summary, engine_version=sl.__version__)
    present_stations = {s.station for s in metrics.stations}
    missing = set(EXPECTED_STATIONS) - present_stations
    if missing:
        raise RuntimeError(f"Expected stations missing from generated results: {sorted(missing)}")

    # Reconciliation invariant: station totals match campaign totals within €0.01 / 0.01 visits
    sum_spend = sum(s.eligible_spend for s in metrics.stations)
    sum_visits = sum(s.estimated_visits or 0.0 for s in metrics.stations)
    if abs(sum_spend - metrics.eligible_spend) > 0.01:
        raise RuntimeError(f"Station spend mismatch: {sum_spend} vs {metrics.eligible_spend}")
    if abs(sum_visits - metrics.estimated_visits) > 0.01:
        raise RuntimeError(f"Station visits mismatch: {sum_visits} vs {metrics.estimated_visits}")

    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the standalone public interactive SpotLift demo HTML."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify docs/public/demo/index.html is up-to-date without writing files.",
    )
    args = parser.parse_args(argv)

    metrics = run_demo_generation()
    html_text = render_demo_html(metrics)
    encoded = html_text.encode("utf-8")

    if len(encoded) > 100 * 1024:
        raise RuntimeError(f"Generated demo exceeds 100 KiB limit ({len(encoded)} bytes).")

    if args.check:
        if not OUTPUT_PATH.exists():
            print(f"ERROR: Missing generated demo at {OUTPUT_PATH}", file=sys.stderr)
            return 1
        existing = OUTPUT_PATH.read_bytes()
        if existing != encoded:
            print(
                f"ERROR: Generated demo at {OUTPUT_PATH} is stale. "
                "Re-run python examples/build_public_demo.py to update.",
                file=sys.stderr,
            )
            return 1
        display_path = (
            OUTPUT_PATH.relative_to(REPO_ROOT)
            if OUTPUT_PATH.is_relative_to(REPO_ROOT)
            else OUTPUT_PATH
        )
        print(f"OK: {display_path} is up to date ({len(encoded)} bytes).")
        return 0

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_PATH.open("wb") as f:
        f.write(encoded)

    display_path = (
        OUTPUT_PATH.relative_to(REPO_ROOT)
        if OUTPUT_PATH.is_relative_to(REPO_ROOT)
        else OUTPUT_PATH
    )
    print(
        f"Generated {display_path} "
        f"({len(encoded):,} bytes) | SpotLift v{metrics.engine_version} | "
        f"Eligible: {metrics.eligible_spots}/{metrics.total_spots} | "
        f"Spend: {_fmt_eur_whole(metrics.eligible_spend)} | "
        f"Visits: {_fmt_visits_whole(metrics.estimated_visits)} | "
        f"Campaign CPIV: {_fmt_eur_cpiv(metrics.campaign_cpiv)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
