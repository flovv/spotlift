from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from spotlift.core.uncertainty import (
    detect_identifiability_warnings,
    summarize_with_uncertainty,
)


def generate_markdown_summary(
    results_df: pd.DataFrame,
    airings_df: pd.DataFrame | None = None,
    web_df: pd.DataFrame | None = None,
    campaign_name: str = "Linear TV Campaign",
    currency: str = "€",
) -> str:
    """Generates an executive-ready GitHub-flavored Markdown post-buy audit report.

    Args:
        results_df: Spot-level attributed DataFrame from analyze_spots().
        airings_df: Optional raw airings DataFrame for metadata.
        web_df: Optional telemetry DataFrame.
        campaign_name: Human-readable campaign label.
        currency: Currency symbol (€, $, £).

    Returns:
        Formatted Markdown text string.
    """
    from spotlift import __version__

    total_spots = len(results_df)
    valid_df = results_df[results_df["incremental_lift"].notna()] if "incremental_lift" in results_df.columns else results_df
    insufficient_df = results_df[results_df["incremental_lift"].isna()] if "incremental_lift" in results_df.columns else results_df.iloc[0:0]
    n_insufficient = len(insufficient_df)

    total_spend = float(results_df["cost"].sum()) if "cost" in results_df.columns else 0.0
    eligible_spend = float(valid_df["cost"].sum()) if "cost" in valid_df.columns else 0.0
    insufficient_spend = float(insufficient_df["cost"].sum()) if "cost" in insufficient_df.columns else 0.0

    neg_lift_df = valid_df[valid_df["incremental_lift"] <= 0] if "incremental_lift" in valid_df.columns else valid_df.iloc[0:0]
    n_negative_lift = len(neg_lift_df)
    negative_lift_spend = float(neg_lift_df["cost"].sum()) if "cost" in neg_lift_df.columns else 0.0

    total_grp = float(valid_df["grp"].sum()) if "grp" in valid_df.columns else 0.0
    total_lift = float(valid_df["incremental_lift"].sum()) if "incremental_lift" in valid_df.columns else 0.0
    total_baseline = float(valid_df["baseline_volume"].sum()) if "baseline_volume" in valid_df.columns else 0.0
    total_observed = float(valid_df["observed_volume"].sum()) if "observed_volume" in valid_df.columns else 0.0

    blended_cpiv = (eligible_spend / total_lift) if total_lift > 0 else None
    blended_cpiv_str = f"{currency}{blended_cpiv:.2f}" if blended_cpiv is not None else "Undefined (Non-positive lift)"

    valid_cpivs = valid_df["cpiv"].dropna() if "cpiv" in valid_df.columns else pd.Series(dtype=float)
    median_spot_cpiv = float(valid_cpivs.median()) if len(valid_cpivs) > 0 else None
    mean_spot_cpiv = float(valid_cpivs.mean()) if len(valid_cpivs) > 0 else None
    median_cpiv_str = f"{currency}{median_spot_cpiv:.2f}" if median_spot_cpiv is not None else "N/A"
    mean_cpiv_str = f"{currency}{mean_spot_cpiv:.2f}" if mean_spot_cpiv is not None else "N/A"

    # Collision statistics (over attributed spots)
    n_attributed = len(valid_df)
    colliding_spots = int(valid_df["is_overlapping"].sum()) if "is_overlapping" in valid_df.columns else 0
    isolated_spots = n_attributed - colliding_spots
    coll_pct = (colliding_spots / n_attributed * 100.0) if n_attributed > 0 else 0.0

    # Conversions tracking check
    has_conversions = "key_event_response" in valid_df.columns and valid_df["key_event_response"].dropna().sum() > 0
    total_conversions = float(valid_df["key_event_response"].sum()) if has_conversions else 0.0
    blended_cpa = (eligible_spend / total_conversions) if has_conversions and total_conversions > 0 else None
    blended_cpa_str = f"{currency}{blended_cpa:.2f}" if blended_cpa is not None else "N/A"

    # Date range
    ts_min = results_df["timestamp"].min() if "timestamp" in results_df.columns else None
    ts_max = results_df["timestamp"].max() if "timestamp" in results_df.columns else None
    date_range_str = f"{str(ts_min)[:10]} to {str(ts_max)[:10]}" if ts_min is not None and ts_max is not None else "N/A"

    # Channel aggregation (exclude insufficient spots from spend/lift KPIs)
    unc_df = summarize_with_uncertainty(results_df, group_col="channel")
    unc_map = {row["group"]: row for _, row in unc_df.iterrows()} if not unc_df.empty else {}

    channel_rows = []
    if "channel" in valid_df.columns:
        for ch, group in valid_df.groupby("channel"):
            ch_spots = len(group)
            ch_spend = float(group["cost"].sum())
            ch_grp = float(group["grp"].sum()) if "grp" in group.columns else 0.0
            ch_lift = float(group["incremental_lift"].sum())
            ch_coll = int(group["is_overlapping"].sum()) if "is_overlapping" in group.columns else 0
            ch_cpiv = (ch_spend / ch_lift) if ch_lift > 0 else None
            ch_conv = float(group["key_event_response"].sum()) if has_conversions and "key_event_response" in group.columns else 0.0
            u = unc_map.get(str(ch), {})
            ci_low = u.get("ci_low")
            ci_high = u.get("ci_high")
            ci_str = f"[{ci_low:+,.0f}, {ci_high:+,.0f}]" if ci_low is not None and ci_high is not None else "N/A"
            evidence = u.get("evidence", "Insufficient Data")

            channel_rows.append({
                "channel": ch,
                "spots": ch_spots,
                "spend": ch_spend,
                "grp": ch_grp,
                "lift": ch_lift,
                "ci_str": ci_str,
                "evidence": evidence,
                "cpiv": ch_cpiv,
                "collision_pct": (ch_coll / ch_spots * 100.0) if ch_spots > 0 else 0.0,
                "conversions": ch_conv,
            })

    # Sort channels by spend descending
    channel_rows.sort(key=lambda x: x["spend"], reverse=True)

    # Build Markdown document
    lines = [
        f"# SpotLift Post-Buy Attribution Summary: {campaign_name}",
        "",
        f"> **Flight Date Range:** `{date_range_str}` | **Generated:** `{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}` | **Engine:** `SpotLift Open-Core v{__version__}`",
        "",
        "---",
        "",
        "## 1. Executive Performance Dashboard",
        "",
        "| Metric | Value | Econometric Definition |",
        "| :--- | :---: | :--- |",
        f"| **Eligible Media Spend** | **{currency}{eligible_spend:,.2f}** | Net broadcast spend across {n_attributed:,} spots with valid telemetry coverage (total schedule: {currency}{total_spend:,.2f}). |",
        f"| **Total Spots Analyzed** | **{n_attributed:,} / {total_spots:,}** | Spots with complete response-window coverage ({n_insufficient:,} excluded for insufficient coverage/history; {currency}{insufficient_spend:,.2f} spend). |",
        f"| **Total Gross Rating Points (GRP)** | **{total_grp:.1f}** | Cumulative audience rating points across attributed airings. |",
        f"| **Total Observed Traffic** | **{total_observed:,.0f}** | Cumulative visits measured in the half-open response windows. |",
        f"| **Counterfactual Baseline** | **{total_baseline:,.0f}** | 21-day diurnal rolling median pre-calibrated baseline traffic. |",
        f"| **Attributed Net Visitor Lift** | **{total_lift:+,.1f}** | Unbiased signed lift ($\\sum [Y_t - \\hat{{Y}}_t]$) preserving noise balance. |",
        f"| **Campaign CPIV (Blended)** | **{blended_cpiv_str}** | Eligible Media Spend / Total Signed Incremental Visitors (undefined if aggregate lift ≤ 0). |",
        f"| **Median Spot CPIV** | **{median_cpiv_str}** | Median CPIV across positive-lift spots (typical positive-performing spot). |",
        f"| **Mean Spot CPIV** | **{mean_cpiv_str}** | Arithmetic average of defined individual spot CPIVs. |",
        f"| **Non-Positive Lift Spend** | **{currency}{negative_lift_spend:,.2f}** ({n_negative_lift:,} spots) | Spend on valid spots with lift ≤ 0 (included in Campaign CPIV denominator). |",
    ]

    if has_conversions:
        lines.extend([
            f"| **Attributed Key Event Conversions** | **{total_conversions:+,.1f}** | Modeled conversion volume via session-weighted conversion rate bridge. |",
            f"| **Blended CPA (Key Events)** | **{blended_cpa_str}** | Net Media Spend / Attributed Conversion Events. |",
        ])

    lines.extend([
        f"| **Isolated vs. Colliding Spots** | **{isolated_spots:,} ({100 - coll_pct:.1f}%) / {colliding_spots:,} ({coll_pct:.1f}%)** | Isolated spots receive exact trapezoidal integration; overlapping spots use weighted share. |",
        "",
        "---",
        "",
        "## 2. Station & Channel Performance Ranking",
        "",
    ])

    if has_conversions:
        lines.append(f"| Station / Channel | Airings | Media Spend | Net Visitor Lift | 95% CI | CPIV ({currency}) | Conv. Lift | Evidence |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |")
    else:
        lines.append(f"| Station / Channel | Airings | Media Spend | Net Visitor Lift | 95% CI | CPIV ({currency}) | Collision Rate | Evidence |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |")

    for row in channel_rows:
        cpiv_val = row["cpiv"]
        cpiv_disp = f"{currency}{cpiv_val:.2f}" if cpiv_val is not None else "-"
        coll_disp = f"{row['collision_pct']:.1f}%"

        if has_conversions:
            lines.append(
                f"| **{row['channel']}** | {row['spots']} | {currency}{row['spend']:,.0f} | "
                f"**{row['lift']:+,.1f}** | {row['ci_str']} | **{cpiv_disp}** | {row['conversions']:+,.1f} | {row['evidence']} |"
            )
        else:
            lines.append(
                f"| **{row['channel']}** | {row['spots']} | {currency}{row['spend']:,.0f} | "
                f"**{row['lift']:+,.1f}** | {row['ci_str']} | **{cpiv_disp}** | {coll_disp} | {row['evidence']} |"
            )

    lines.extend([
        "",
        "---",
        "",
        "## 3. Prime-Time Collision Diagnostic & Identification",
        "",
        f"- **Isolated Clean Spots ({isolated_spots:,} airings / {100 - coll_pct:.1f}%):** Airings with zero competing broadcast activity in the 8-minute post-spot response window. Evaluated via exact trapezoidal baseline integration (`single_spot_diurnal_exact`).",
        f"- **Overlapping Prime-Time Collisions ({colliding_spots:,} airings / {coll_pct:.1f}%):** Multiple stations airing spots within the same 8-minute window. Evaluated via continuous weighted-share proportional fallback.",
        "",
    ])

    ident_warnings = detect_identifiability_warnings(results_df)
    if ident_warnings:
        lines.extend([
            "> [!WARNING]",
            f"> **Simultaneous-Spot Identifiability Limitation ({len(ident_warnings)} timestamp(s)):**",
            "> Two or more spots aired in the exact same minute bucket. Aggregate website traffic alone cannot mathematically separate simultaneous spots with identical response curves without external weighting priors (GRP/cost) or independent reach data.",
            "",
        ])

    if coll_pct > 20.0:
        lines.extend([
            "> [!WARNING]",
            f"> **Elevated Prime-Time Collision Density ({coll_pct:.1f}%):**",
            "> Over 20% of spots in this flight overlap with competing broadcast airings. While weighted share distributes credit proportionally, exact station identifiability in prime-time requires **SpotLift Pro's Shifted-Gamma Expectation-Maximization (EM) deconvolution**.",
            "",
        ])

    lines.extend([
        "---",
        "",
        "## 4. Next Step: Constrained Portfolio Budget Reallocation",
        "",
        "Moving budget simply to the station with the lowest historical average CPIV is flawed due to audience exhaustion and contractual agency commitments.",
        "To model diminishing returns response curves ($R(s) = \\alpha s^\\beta$) and equalize marginal CPIVs across channels:",
        "",
        "```bash",
        f"spotlift optimize --spots results.csv --budget {total_spend:.0f} --max-shift 0.35 --scenarios",
        "```",
        "",
        "---",
        "",
        "## 5. Methodological Transparency & Causal Safeguards",
        "",
        "1. **Unbiased Signed Lift Accounting:** SpotLift enforces `clip_negative=False` by default. Legacy commercial platforms non-linearly clip negative minute noise to zero ($\\max(0, Y_t - \\hat{Y}_t)$), inflating campaign performance with phantom noise lift. SpotLift preserves signed residuals so random unexposed noise cancels symmetrically to zero.",
        "2. **Direct Response vs. Total TV ROI:** Immediate 5–15 minute response reflects immediate, high-intent visitor acquisition. It does not capture multi-day word-of-mouth, baseline brand equity, or delayed retail purchases. For full marketing ROI, combine SpotLift tactical post-buy audits with aggregate Marketing Mix Modeling (MMM).",
        "3. **Amazon Retail Halo:** If your products sell on Amazon, website sessions capture only 40–60% of total response. Use SpotLift Pro or the AMC SQL Clean Room templates to capture delayed retail conversion halo and audit Sponsored Brands PPC cannibalization.",
        "",
        "---",
        "*Report compiled locally via SpotLift. Zero customer PII or raw telemetry was transmitted to external servers.*  ",
        "*Have feedback or need assistance mapping your agency's data? Share with the team at https://github.com/flovv/spotlift/issues*",
    ])

    return "\n".join(lines)
