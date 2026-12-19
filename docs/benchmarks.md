# Public Validation Benchmark & Known Limitations

SpotLift includes a reproducible 10-scenario validation benchmark (`spotlift.run_validation_benchmark()`) designed to test **false-positive rates, noise sensitivity, truncation robustness, parameter sensitivity, and honest failure modes** against known synthetic ground truth.

Every number in the table below is directly measured by running:

```python
import spotlift as sl

results = sl.run_validation_benchmark(seed=42)
df = sl.benchmark_results_to_dataframe(results)
print(df.to_string(index=False))
```

---

## 1. Benchmark Results (10 Scenarios, `seed=42`)

All scenarios compare three estimators on identical minute-level telemetry and airings:
- **SpotLift Open-Core (`clip_negative=False`)**: 7-day trailing diurnal baseline + pre-spot $\alpha$ calibration, preserving signed residuals.
- **Zero-Clipped Reference (`clip_negative=True`)**: Same baseline, but clamping negative minute residuals to `0.0` (standard commercial SaaS behavior).
- **Simple Mean Baseline (`simple_mean_baseline`)**: Lightweight 120-minute trailing rolling mean + $\alpha$ calibration.

| Scenario | What It Tests | Ground Truth | SpotLift Open-Core | 95% Bootstrap CI | Evidence | Zero-Clipped (`clip=True`) | Simple Mean Baseline | Rel. Error | Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1. Zero-lift placebo** | False-positive rate & rectification bias | `0.0` | `-124.6` | `[-549, +240]` | Inconclusive | **`+764.4`** | `-125.9` | — | **PASS** |
| **2. Shifted-timestamp placebo** | Spurious attribution under +30–55m shift | `0.0` | `+34.5` | `[-333, +373]` | Inconclusive | **`+824.2`** | `+95.1` | — | **PASS** |
| **3. Low-traffic website** | Poisson noise at ~5 sessions/min | `192.0` | `+202.3` | `[+109, +288]` | Strong | **`+312.4`** | `+179.0` | `+5.3%` | **PASS** |
| **4. Simultaneous spots** | 2 spots at exact same minute (180 vs 60) | `240.0` | `+279.8` | `N/A` | Insufficient Data | `+286.5` | `+264.0` | `+16.6%` | **LIMITATION** |
| **5. Curve misspecification** | Flat 6-min boxcar (non-Gamma) | `3,600.0` | `+3,994.3` | `[+3,689, +4,310]` | Strong | `+4,118.2` | `+3,944.4` | `+11.0%` | **PASS** |
| **6. Concurrent email confounding** | Unflagged +150/min email blast during 5 spots | `3,600.0` | **`+9,397.5`** | `[+5,089, +14,403]` | Strong | `+9,564.7` | `+9,485.4` | **`+161.0%`** | **FAILURE MODE** |
| **7. Truncated telemetry** | Export ends after 20 of 30 spots | `2,400.0` | `+2,454.2` | `[+2,210, +2,676]` | Strong | `+2,521.9` | `+2,352.7` | `+2.3%` | **PASS** |
| **8. Sudden +40% baseline shift** | Mid-flight organic traffic jump | `4,512.0` | `+4,236.8` | `[+3,892, +4,603]` | Strong | `+4,491.6` | `+4,099.1` | `-6.1%` | **PASS** |
| **9. Window sensitivity (5/8/12m)** | Bias-variance tradeoff across `W_post` | `3,600.0` | `+3,606.0` | `[+3,287, +3,914]` | Strong | `+3,775.0` | `+3,549.4` | `+0.2%` | **PASS** |
| **10. Regional holdout control** | Exposed state vs zero-spend control state | `0.0` | `+48.7` | `[-278, +400]` | Inconclusive | **`+856.0`** | `-107.8` | — | **PASS** |

*Window sensitivity breakdown (Scenario 9):* `W=5m` recovers `+3,252` (tail truncated), `W=8m` recovers `+3,606`, `W=12m` recovers `+3,503` (wider noise variance).  
*Regional holdout breakdown (Scenario 10):* Exposed state recovers `+3,738` (`Strong`), while the unexposed control state measures `+48.7` (`Inconclusive`, 95% CI spans 0).

---

## 2. Key Scientific Takeaways

### A. Why Signed Lift Matters (Scenarios 1, 2, 3, and 10)
In every null/placebo scenario (`Zero-lift placebo`, `Shifted-timestamp placebo`, and `Regional holdout control`), preserving signed residuals keeps SpotLift centered near zero with 95% confidence intervals spanning zero (`Inconclusive`).

By contrast, clamping negative residuals to zero (`clip_negative=True`) **fabricates +764 to +856 phantom visits out of pure noise** on zero-lift campaigns and inflates low-traffic estimates by **+63%** (`312.4` vs `192.0`).

### B. Where SpotLift Performs Poorly (Honest Failure Modes)

We explicitly document scenarios where minute-level observational attribution is **not sufficient on its own**:

1. **Unflagged Concurrent Confounding (Scenario 6 — `FAILURE MODE`):**
   - When an unflagged email blast, push notification, or flash sale coincides with a TV spot window, **no single-series baseline model can separate the email spike from the TV spike**.
   - In Scenario 6, an unflagged email blast during 5 spots inflated estimated TV lift by `+161%` (`+9,398` vs true `+3,600`).
   - **Mitigation:** Flag known promotions (`promo_active=True`), exclude paid digital channels from telemetry, and cross-check campaign ROI with geo-holdout tests or MMM.

2. **Simultaneous Identical-Minute Airings (Scenario 4 — `LIMITATION`):**
   - When two spots air in the exact same minute (`SIM_RTL` and `SIM_VOX`) with identical assumed response curves, aggregate web traffic alone is mathematically collinear: it identifies the **combined lift** (`+279.8` vs true `240.0`), but cannot separate `RTL` (`180`) from `VOX` (`60`) without external weighting priors (GRP/cost) or independent reach data.
   - SpotLift emits an explicit `IdentifiabilityWarning` (via `detect_identifiability_warnings()` and in Markdown campaign reports) whenever simultaneous airings occur.

3. **Low-Traffic Websites (Scenario 3):**
   - At ~5 sessions/min, Poisson noise creates wide confidence intervals (`[+109, +288]`). Individual spot CPIVs are noisy; analysts should aggregate at the station or campaign level and inspect the 95% CI via `summarize_with_uncertainty()`.

---

## 3. Uncertainty Quantification in Campaign Reports

Every campaign can be summarized with **cluster-aware bootstrap 95% confidence intervals** (resampling collision clusters as intact blocks so correlated overlap residuals do not understate uncertainty):

```python
import spotlift as sl

summary = sl.summarize_with_uncertainty(results_df, group_col="channel")
print(summary[["group", "spots", "estimated_lift", "ci_low", "ci_high", "cpiv", "evidence"]])

warnings = sl.detect_identifiability_warnings(results_df)
for w in warnings:
    print(w.message)
```

Evidence labels follow transparent statistical thresholds:
- **Strong:** Entire 95% bootstrap CI is strictly above `0`.
- **Moderate:** 80% CI lower bound is above `0`, but 95% CI spans `0`.
- **Inconclusive:** 80% CI spans `0` (cannot distinguish from background noise).
- **Negative:** Entire 95% CI is strictly below `0`.
- **Insufficient Data:** Fewer than 3 independent resampling blocks in the group.
