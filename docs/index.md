---
layout: home

hero:
  name: "SpotLift"
  text: "Measure the response. End expensive guesswork."
  tagline: "Because “probably” is an expensive metric. Local-first Python attribution for Linear TV, GA4, and Amazon."
  image:
    src: /brand/spotlift-ogilvy-ad.jpg
    alt: SpotLift — The Studio Signal
  actions:
    - theme: brand
      text: View Interactive Demo
      link: https://flovv.github.io/spotlift/demo/
    - theme: alt
      text: Watch 30s Film
      link: "#thirty-second-film"
    - theme: alt
      text: 5-Minute Quickstart
      link: /quickstart
    - theme: alt
      text: SpotLift Pro
      link: /pro

features:
  - title: Minute-Level GA4 Response
    details: Dynamic diurnal baselines, half-open [0, window) attribution, signed lift preservation, and blended, median, and mean CPIV.
  - title: Honest Zero-Lift Placebos
    details: In a simulated campaign with zero true lift, SpotLift reports −125 (inconclusive) while zero-clipping invents +764 phantom visits.
  - title: Validation & Known Limits
    details: Reproducible 10-scenario benchmark covering low traffic, truncated exports, baseline shifts, and unflagged promotion confounding.
  - title: 100% Local Execution
    details: Your negotiated TV rates, schedules, and customer telemetry never leave your machine or cloud VPC. Zero tracking pixels.
  - title: Prime-Time Overlap Handling
    details: Cluster-consistent weighting in Open-Core (GRP, cost, equal, or custom) and Shifted-Gamma EM deconvolution in SpotLift Pro.
  - title: Amazon Retail Halo (Pro)
    details: Estimate per-spot and 36-hour delayed Amazon demand alongside Sponsored Brands PPC cannibalization audits via AMC clean rooms.
  - title: Two-Way MMM Integration
    details: Connect immediate response estimates to PyMC-Marketing, Google Meridian, and Meta Robyn with explicit identification assumptions.
  - title: Automated Reports & Optimization
    details: Export Markdown summaries in Open-Core or white-label HTML dashboards, multi-tab Excel decks, and creative fatigue reports in Pro.
---

## Thirty-Second Film {#thirty-second-film}

<div class="sl-film-wrap">
  <video controls playsinline preload="metadata" poster="/spotlift-cinema-poster.jpg">
    <source src="/spotlift-cinema.mp4" type="video/mp4" />
    Your browser does not support embedded video. <a href="/spotlift-cinema.mp4">Download the 30s film (MP4, 5.4 MB)</a>.
  </video>
  <div class="sl-film-caption">
    <span>SPOTLIFT &middot; 30S MINIMALIST VALUE FILM &middot; 120 BPM</span>
    <span>TV &rarr; WEB (OPEN-CORE MIT) &middot; AMAZON (PRO)</span>
  </div>
</div>

---

## See It Work in 30 Seconds

No API keys, no cloud account, no data uploads:

```bash
pip install spotlift
spotlift demo
```

```python
import spotlift as sl

airings = sl.load_airings("my_schaltplan.csv", tz="Europe/Berlin")
ga4 = sl.load_telemetry("my_ga4_sessions.csv", zero_fill_gaps=True)

results = sl.analyze_spots(airings, web_telemetry=ga4, window_minutes=8)

# Station-level estimates with cluster-block 95% confidence intervals
summary = sl.summarize_with_uncertainty(results, group_col="channel")
print(summary[["group", "spots", "estimated_lift", "ci_low", "ci_high", "cpiv", "evidence"]])
```

---

## SpotLift vs. Legacy Pixel Vendors

| Dimension | Legacy SaaS (TVSquared / Innovid) | SpotLift (`spotlift` + `spotlift-pro`) |
| :--- | :--- | :--- |
| **Pricing & Contract** | €3,000–€6,000+ / month (annual lock-in) | **Free Open-Core (MIT)** / **€249** Single Flight / Pro |
| **Data Privacy** | Raw telemetry uploaded to vendor cloud | **100% local execution** — zero third-party pixels |
| **Methodology** | Black-box proprietary attribution | **Inspectable code & published 10-scenario benchmark** |
| **Amazon Demand** | Blind to marketplace response | **Per-spot & 36h delayed AMC halo (SpotLift Pro)** |
| **Overlapping Spots** | Heuristic proportionality | **Unit-consistent clusters (Core) · EM solver (Pro)** |
| **Time to First Result** | Months of procurement & integration | **30 seconds via `pip install spotlift`** |
