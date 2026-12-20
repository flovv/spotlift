<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/public/brand/spotlift-wordmark-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/public/brand/spotlift-wordmark-light.svg">
    <img alt="SpotLift" src="docs/public/brand/spotlift-wordmark-light.svg" width="310">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/flovv/spotlift/actions/workflows/ci_tests.yml"><img src="https://github.com/flovv/spotlift/actions/workflows/ci_tests.yml/badge.svg" alt="CI"></a>
  <a href="https://pypi.org/project/spotlift/"><img src="https://img.shields.io/pypi/v/spotlift.svg?color=1B5E3F" alt="PyPI"></a>
  <a href="https://pypi.org/project/spotlift/"><img src="https://img.shields.io/pypi/pyversions/spotlift.svg?color=0C1F17" alt="Python versions"></a>
  <a href="https://pypi.org/project/spotlift/"><img src="https://img.shields.io/pypi/dm/spotlift.svg?color=1B5E3F" alt="Downloads"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-0C1F17.svg" alt="License: MIT"></a>
  <a href="https://flovv.github.io/spotlift/"><img src="https://img.shields.io/badge/docs-GitHub%20Pages-1B5E3F" alt="Docs"></a>
  <a href="https://skills.sh/flovv/spotlift/tv-to-web-measurement"><img src="https://img.shields.io/badge/skills.sh-tv--to--web--measurement-0C1F17" alt="skills.sh"></a>
</p>

## Which TV spots actually drove visitors to your website—and which ones didn't?

When a television commercial airs, people pick up their phones within minutes. Most attribution vendors tell you to install their tracking pixel on your website, send them your traffic, and pay €3,000–€6,000 a month to look at a number you cannot audit.

**SpotLift runs on your own machine, in Python, on data you already own.** Give it your TV airing log and minute-level Google Analytics 4 traffic. In seconds, it estimates the immediate website response associated with each spot, flags overlapping commercial breaks, shows where the evidence is inconclusive, and produces a plain-language post-buy report.

No tracking pixels. No third-party data transfer. No annual lock-in.

<p align="center">
  <a href="https://flovv.github.io/spotlift/spotlift-cinema.mp4">
    <img src="docs/public/spotlift-cinema-poster.jpg" alt="Watch the 30-second SpotLift film" width="100%">
  </a>
</p>

<p align="center">
  <a href="https://flovv.github.io/spotlift/spotlift-cinema.mp4"><strong>Watch the 30s film</strong></a> &nbsp;&middot;&nbsp;
  <a href="https://flovv.github.io/spotlift/demo/"><strong>View interactive demo</strong></a> &nbsp;&middot;&nbsp;
  <a href="https://flovv.github.io/spotlift/"><strong>Read the docs</strong></a>
</p>

---

## First, one uncomfortable fact about TV attribution

In a synthetic campaign where **zero** TV spots drove a single extra visitor, a standard zero-clipped model (`lift = max(0, observed - baseline)`) still reported **+764 incremental visits**.

```text
Actual incremental visits             0

SpotLift (signed attribution)      -125   95% CI: [-549, +240]  Inconclusive
Zero-clipped attribution           +764   (fabricated from random noise)
```

When you hide negative fluctuations, random traffic noise looks like campaign success. SpotLift keeps signed residuals by default (`clip_negative=False`) so bad spots cancel out random lucky ones—and you see what actually happened.

You can reproduce all 10 validation scenarios—including the ones where SpotLift performs poorly—in one line of Python:

```python
import spotlift as sl

results = sl.run_validation_benchmark(seed=42)
print(sl.benchmark_results_to_dataframe(results).to_string(index=False))
```

Read the full measured results and failure modes: **[Validation Benchmark & Known Limitations](https://flovv.github.io/spotlift/benchmarks)**.

---

## See it work in 30 seconds (no credentials required)

```bash
pip install spotlift
spotlift demo
```

SpotLift generates a synthetic 600-spot TV flight (RTL, ProSieben, VOX, Joyn), runs the attribution engine, and saves the raw inputs and attributed results to `./demo_data`:

```text
====================================================================================
 SPOTLIFT OPEN-CORE v0.3.4 — CAMPAIGN DIAGNOSTIC SUMMARY
====================================================================================
 Broadcast Schedule:        600 spots across 4 stations
 Isolated Single Spots:     502 spots (83.7%) ──► Exact Diurnal Integration
 Overlapping Collisions:    98 spots (16.3%) collide within 8-min window
 Web (GA4) Observed:        1,284,520 | Baseline: 1,142,300 | Signed Lift: +142,220
 Campaign CPIV (Blended):   € 10.45 (⚠️ Overlap allocation assumptions apply)
 Spot CPIV (Median / Mean): € 10.12 / € 11.34 (positive-lift spots)
------------------------------------------------------------------------------------
```

*(Other scenarios: `spotlift demo --scenario amc` for Amazon Marketing Cloud clean-room funnels, or `--scenario us-state` for regional Spot TV with holdout control states.)*

---

## How to analyze your own campaign

Three steps, all on your own computer or inside your cloud VPC:

### 1. Check your data before trusting a single number

Most attribution errors come from a 1-hour timezone mismatch (CET broadcast logs vs. UTC GA4 exports) or missing minute rows. Run the pre-flight check first:

```bash
spotlift validate --spots my_schaltplan.csv --web my_ga4_sessions.csv --tz Europe/Berlin
```

Need to pull minute-level GA4 data from BigQuery first?

```bash
spotlift sql --source ga4 --project your-gcp-project --dataset analytics_123456789 --out ga4_extract.sql
```

### 2. Run the attribution and export a report

```bash
spotlift run \
  --spots my_schaltplan.csv \
  --web my_ga4_sessions.csv \
  --tz Europe/Berlin \
  --format all \
  --out results.csv
```

Or in Python:

```python
import spotlift as sl

airings = sl.load_airings("my_schaltplan.csv", tz="Europe/Berlin")
ga4 = sl.load_telemetry("my_ga4_sessions.csv", zero_fill_gaps=True)

results = sl.analyze_spots(airings, web_telemetry=ga4, window_minutes=8)

# Station-level estimates with cluster-block 95% confidence intervals
summary = sl.summarize_with_uncertainty(results, group_col="channel")
print(summary[["group", "spots", "estimated_lift", "ci_low", "ci_high", "cpiv", "evidence"]])

# Export an executive post-buy summary
md = sl.generate_markdown_summary(results, airings_df=airings, web_df=ga4)
open("campaign_summary.md", "w", encoding="utf-8").write(md)
```

### 3. Read the report honestly

SpotLift reports three separate CPIV figures so one outlier spot cannot distort the story:
- **Campaign CPIV (Blended):** Eligible media spend divided by total signed incremental visits (`None` if total lift ≤ 0).
- **Median Spot CPIV:** A typical positive-performing spot.
- **Mean Spot CPIV:** The arithmetic average across defined individual spot CPIVs.

Spots with truncated or missing response-window telemetry are marked `insufficient_coverage` with their exact `coverage_pct` and excluded from campaign KPIs—their spend is disclosed separately so nothing is silently swept under the rug.

---

## What SpotLift measures—and what it does not

A fair measurement tool tells you its limits before you make a budget decision.

**What SpotLift does well:**
- Estimates immediate (0–8 minute) website response associated with linear TV and CTV airings using trailing diurnal baselines and pre-spot calibration.
- Bridges session lift to GA4 key events using localized hourly conversion rates (`apply_cr_model=True`).
- Keeps every row of campaign spend, pricing, and traffic inside your own security perimeter.
- Flags overlapping prime-time breaks (`is_overlapping`, `collision_cluster_id`) and uses a single unit-consistent weight per cluster (`grp`, `cost`, `equal`, or `custom`—never mixing GRPs and euros).
- Preserves signed residuals, reports 95% cluster-bootstrap confidence intervals, and emits explicit `IdentifiabilityWarning` alerts when two spots air in the exact same minute.

**What SpotLift cannot do on its own:**
- **Separate unflagged concurrent promotions.** In our published benchmark, an unflagged email blast during 5 TV spots inflated estimated lift by **+161%**. Always flag known promotions and exclude paid digital channels from telemetry.
- **Separate simultaneous spots without assumptions.** When two commercials air at the exact same minute, aggregate website traffic identifies their combined lift—not who drove which visitor—unless you supply external priors (GRP, cost, or reach).
- **Measure total TV ROI.** Immediate 8-minute web traffic omits delayed brand search, word-of-mouth, and offline retail. For total campaign ROI, pair SpotLift with Marketing Mix Modeling (MMM) or geo-holdout experiments.

---

## Open-Core vs. SpotLift Pro

The MIT-licensed Open-Core package gives you genuine, reproducible TV-to-web attribution for free. **SpotLift Pro** adds the econometric modules and deliverables agencies need for complex prime-time flights and Amazon brands.

| Decision you need to make | Open-Core (`spotlift`, MIT) | SpotLift Pro (`spotlift-pro`) |
| :--- | :---: | :---: |
| Measure isolated TV spots on GA4 traffic & conversions | Included | Included |
| Check data quality, timezones & incomplete windows | Included | Included |
| Flag colliding prime-time spots & split by consistent weights | Included | Included |
| Compute 95% bootstrap CIs & campaign / median / mean CPIV | Included | Included |
| Generate BigQuery GA4 extraction SQL | Included | Included |
| Deconvolve overlapping prime-time response curves (Shifted-Gamma EM) | — | Included |
| Measure per-spot & 36h delayed Amazon demand via AMC clean rooms | — | Included |
| Audit Sponsored Brands PPC cannibalization of TV-driven searches | — | Included |
| Spot creative wear-out and fatigue half-life | — | Included |
| Export white-label client HTML dashboards & multi-tab Excel decks | — | Included |
| Turnkey Google Meridian & Meta Robyn calibration packages | Prior dicts | Full packages |

Need Pro for a single flight or an agency team? View pricing and unlock via [Polar.sh Checkout](https://buy.polar.sh/polar_cl_eHd0shvN1nvDYVV59IkhvvPDNw4Rxmu77INZ023fbF4), then activate with `spotlift auth --key <YOUR_KEY>`.

---

## Required input columns

**TV airing log (`schaltplan.csv` or `.parquet`):** `spot_id`, `timestamp` (ISO 8601, or pass `--tz`), `channel`, `creative_id`, `cost` (net spend), and optional `grp`, `duration_sec`, `pod_position`, `program_genre`.

**Web telemetry (`ga4_minutes.parquet` or `.csv`):** `timestamp` (1-minute buckets), `value` (Direct & Organic sessions, or conversions), and optional `channel_source` (`ga4_direct_organic_sessions`, `ga4_conversions`, or custom GA4 event names).

Full schema guide and troubleshooting: **[5-Minute Quickstart](https://flovv.github.io/spotlift/quickstart)**

---

## Going deeper

| Topic | Documentation |
| :--- | :--- |
| Full methodology & math | [Econometric Methodology](https://flovv.github.io/spotlift/methodology) |
| 10-scenario validation benchmark & failure modes | [Validation Benchmark & Limitations](https://flovv.github.io/spotlift/benchmarks) |
| Comparing SpotLift against legacy pixel vendors | [vs. TVSquared, Realytics, iSpot & MTA](https://flovv.github.io/spotlift/vs-tvsquared) |
| GA4 BigQuery extraction SQL | [GA4 & BigQuery Guide](https://flovv.github.io/spotlift/ga4-bigquery) |
| Amazon Marketing Cloud & retail halo (Pro) | [Amazon AMC Guide](https://flovv.github.io/spotlift/amazon-amc) |
| Two-way MMM integration (PyMC, Meridian, Robyn) | [MMM Integration](https://flovv.github.io/spotlift/mmm) |
| Constrained station budget optimizer | [Budget Optimizer](https://flovv.github.io/spotlift/optimizer) |
| Use-case playbooks (Agency, DTC, Amazon, Regional) | [Use Cases](https://flovv.github.io/spotlift/use-cases/) |
| CLI & Python API reference | [CLI](https://flovv.github.io/spotlift/cli) · [API Reference](https://flovv.github.io/spotlift/api-reference) |
| LLM & coding-agent indexes | [`llms.txt`](docs/public/llms.txt) · [`llms-full.txt`](docs/public/llms-full.txt) |

### Use SpotLift with your AI coding agent

Install the open `tv-to-web-measurement` skill (published on [skills.sh](https://skills.sh/flovv/spotlift/tv-to-web-measurement)) for Cursor, Claude Code, Copilot, and Antigravity:

```bash
npx skills add flovv/spotlift
```

---

## Questions, odd agency exports, or feedback

If your broadcaster sends a strange column layout or you hit a snag running SpotLift on a real campaign, [open an issue on GitHub](https://github.com/flovv/spotlift/issues/new) with an anonymized sample row. We read every one.

Released under the [MIT License](LICENSE).
