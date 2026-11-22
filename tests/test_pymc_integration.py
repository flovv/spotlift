"""End-to-end live PyMC integration tests for SpotLift's two-way MMM bridge.

Skipped automatically when optional ``pymc`` / ``pytensor`` dependencies are not
installed (install via ``pip install -e ".[dev,mmm]"``).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import spotlift as sl

pm = pytest.importorskip("pymc")
pt = pytest.importorskip("pytensor.tensor")


def _make_collinear_tv_campaign(
    *,
    n_weeks: int = 12,
    true_rho: float = 0.40,
    true_beta_tv: float = 18.0,
    seed: int = 42,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Builds a synthetic multi-week campaign with TV collinear with seasonal baseline.

    Returns ``(attributed_spots, weekly_mmm_df)`` where ``attributed_spots`` has
    spot-level 0-8 min direct lift equal to ``true_rho`` of true total TV lift.
    """
    rng = np.random.default_rng(seed)
    week_starts = pd.date_range("2026-01-05", periods=n_weeks, freq="W-MON", tz="UTC")
    t_idx = np.arange(n_weeks, dtype=float)

    # Seasonal wave collinear with TV flighting
    seasonality = 1.0 + 0.45 * np.sin(2.0 * np.pi * t_idx / n_weeks)
    tv_spend_weekly = 12_000.0 * seasonality + rng.normal(0.0, 450.0, size=n_weeks)
    tv_spend_weekly = np.clip(tv_spend_weekly, 4_000.0, None)

    # Concave true weekly total TV contribution (power law beta=0.70)
    true_tv_total = true_beta_tv * np.power(tv_spend_weekly, 0.70)
    true_direct_weekly = true_rho * true_tv_total

    # Observed weekly total outcome = baseline + seasonal + true TV + noise
    baseline_weekly = 8_000.0 + 2_200.0 * seasonality
    y_obs = baseline_weekly + true_tv_total + rng.normal(0.0, 120.0, size=n_weeks)

    weekly_df = pd.DataFrame({
        "date": week_starts.tz_localize(None),
        "spend": tv_spend_weekly,
        "seasonality": seasonality,
        "true_tv_total": true_tv_total,
        "true_direct_lift": true_direct_weekly,
        "y_obs": y_obs,
    })

    # Decompose weekly spend & direct lift across 3 stations x 2 creatives
    stations = [("RTL", 0.45, 1.15), ("VOX", 0.30, 1.00), ("ProSieben", 0.25, 0.80)]
    creatives = ["BRAND_30S", "PROMO_15S"]
    rows: list[dict[str, object]] = []
    spot_counter = 1

    for w_idx, w_start in enumerate(week_starts):
        w_spend = float(tv_spend_weekly[w_idx])
        w_direct = float(true_direct_weekly[w_idx])
        eff_weights = np.array([share * mult for _, share, mult in stations], dtype=float)
        eff_weights /= eff_weights.sum()

        for s_i, (ch_name, spend_share, _) in enumerate(stations):
            ch_spend = w_spend * spend_share
            ch_direct = w_direct * float(eff_weights[s_i])
            n_spots = 6
            for k in range(n_spots):
                ts = w_start + pd.Timedelta(days=int(k % 6), hours=19 + (k % 3), minutes=15)
                rows.append({
                    "spot_id": f"S{spot_counter:04d}",
                    "timestamp": ts,
                    "channel": ch_name,
                    "creative_id": creatives[k % len(creatives)],
                    "cost": ch_spend / n_spots,
                    "incremental_lift": (ch_direct / n_spots)
                    + float(rng.normal(0.0, max(1.0, 0.06 * ch_direct / n_spots))),
                })
                spot_counter += 1

    return pd.DataFrame(rows), weekly_df


def test_pymc_lower_bound_roundtrip_to_optimizer_and_disaggregation() -> None:
    """Runs real PyMC MCMC with attach_pymc_lower_bound() and feeds draws back to SpotLift."""
    spots_df, weekly_df = _make_collinear_tv_campaign(n_weeks=12, true_rho=0.40, seed=42)

    # Direction 1: Export causal lower bound from SpotLift
    evidence = sl.export_causal_lower_bound(
        spots_df,
        freq="W-MON",
        mmm_channel_name="tv_broadcast",
        overlap_with_mmm_outcome="shared_same_series",
        n_boot=100,
        random_state=42,
    )
    assert len(evidence.data) == len(weekly_df)
    assert evidence.estimand == "causal_lower_bound"
    assert evidence.carryover_mode == "none"

    x_tv_raw = np.power(weekly_df["spend"].to_numpy(dtype=float), 0.70)
    x_tv_scale = float(x_tv_raw.mean())
    x_tv_norm = x_tv_raw / x_tv_scale
    seas_centered = weekly_df["seasonality"].to_numpy(dtype=float) - float(
        weekly_df["seasonality"].mean()
    )
    y_obs = weekly_df["y_obs"].to_numpy(dtype=float)

    with pm.Model() as mmm_model:
        intercept = pm.Normal("intercept", mu=10_000.0, sigma=2_000.0)
        beta_seas = pm.Normal("beta_seas", mu=2_200.0, sigma=1_000.0)
        tv_scale_param = pm.HalfNormal("tv_scale_param", sigma=25_000.0)
        sigma_y = pm.HalfNormal("sigma_y", sigma=500.0)

        tv_contrib = pm.Deterministic("tv_contrib", tv_scale_param * pt.as_tensor_variable(x_tv_norm))
        mu_y = intercept + beta_seas * pt.as_tensor_variable(seas_centered) + tv_contrib
        pm.Normal("y", mu=mu_y, sigma=sigma_y, observed=y_obs)

        potential = sl.attach_pymc_lower_bound(
            mmm_model,
            evidence,
            tv_contribution_tensor=tv_contrib,
            mode="lower_bound",
        )
        assert potential.name == "spotlift_causal_lower_bound"

        idata = pm.sample(
            draws=120,
            tune=120,
            chains=2,
            cores=1,
            progressbar=False,
            random_seed=42,
        )

    # Posterior TV draws: shape (chains, draws, n_weeks) -> (n_draws, n_weeks)
    tv_draws = idata.posterior["tv_contrib"].values.reshape(-1, len(weekly_df))
    mean_tv_weekly = tv_draws.mean(axis=0)
    direct_floor_total = float(evidence.data["direct_lift_floor"].sum())
    posterior_tv_total = float(mean_tv_weekly.sum())

    # Causal lower bound prevents TV collapse while still permitting total TV > direct floor
    assert posterior_tv_total >= 0.90 * direct_floor_total
    assert posterior_tv_total > direct_floor_total

    # Direction 2: Feed PyMC posterior draws back into SpotLift optimizer & disaggregator
    mmm_draws_df = pd.DataFrame({
        "date": weekly_df["date"],
        "contribution": mean_tv_weekly,
        "lower": np.quantile(tv_draws, 0.05, axis=0),
        "upper": np.quantile(tv_draws, 0.95, axis=0),
        "spend": weekly_df["spend"],
    })
    for d_i in range(min(40, tv_draws.shape[0])):
        mmm_draws_df[f"draw_{d_i}"] = tv_draws[d_i]

    opt = sl.optimize_tv_with_mmm(
        spots_df=spots_df,
        mmm_results=mmm_draws_df,
        max_shift=0.35,
        risk_aversion=0.25,
        random_state=42,
    )
    assert opt.mmm_integrated is True
    assert opt.is_converged is True
    assert opt.implied_mmm_multiplier is not None
    assert opt.implied_mmm_multiplier > 1.0
    assert (opt.recommendations["projected_lift_p10"] <= opt.recommendations["projected_lift"] + 1e-6).all()
    assert (opt.recommendations["projected_lift"] <= opt.recommendations["projected_lift_p90"] + 1e-6).all()

    disagg = sl.disaggregate_mmm_contributions(
        spots_df=spots_df,
        mmm_contributions=mmm_draws_df,
        by=["channel", "creative_id"],
        freq="W-MON",
        random_state=42,
    )
    assert len(disagg) == 6
    assert abs(float(disagg["allocated_mmm_contribution"].sum()) - posterior_tv_total) < 1e-3
    assert np.allclose(
        disagg["reconciliation_residual"].to_numpy(dtype=float),
        (disagg["allocated_mmm_contribution"] - disagg["direct_lift_floor"]).to_numpy(dtype=float),
        atol=1e-4,
    )
    assert (disagg["reconciliation_residual"] > 0.0).all()


def test_pymc_latent_share_mode_learns_immediate_share() -> None:
    """Verifies attach_pymc_lower_bound(mode='latent_share') samples rho in (0, 1)."""
    spots_df, weekly_df = _make_collinear_tv_campaign(n_weeks=12, true_rho=0.40, seed=7)
    evidence = sl.export_causal_lower_bound(
        spots_df,
        freq="W-MON",
        mmm_channel_name="tv_broadcast",
        n_boot=100,
        random_state=7,
    )

    x_tv_raw = np.power(weekly_df["spend"].to_numpy(dtype=float), 0.70)
    x_tv_norm = x_tv_raw / float(x_tv_raw.mean())
    seas_centered = weekly_df["seasonality"].to_numpy(dtype=float) - float(
        weekly_df["seasonality"].mean()
    )
    y_obs = weekly_df["y_obs"].to_numpy(dtype=float)

    with pm.Model() as mmm_model:
        intercept = pm.Normal("intercept", mu=10_000.0, sigma=1_000.0)
        beta_seas = pm.Normal("beta_seas", mu=2_200.0, sigma=500.0)
        tv_scale_param = pm.HalfNormal("tv_scale_param", sigma=25_000.0)
        sigma_y = pm.HalfNormal("sigma_y", sigma=300.0)

        tv_contrib = pm.Deterministic("tv_contrib", tv_scale_param * pt.as_tensor_variable(x_tv_norm))
        pm.Normal(
            "y",
            mu=intercept + beta_seas * pt.as_tensor_variable(seas_centered) + tv_contrib,
            sigma=sigma_y,
            observed=y_obs,
        )

        potential = sl.attach_pymc_lower_bound(
            mmm_model,
            evidence,
            tv_contribution_tensor=tv_contrib,
            mode="latent_share",
            rho_prior=(2.0, 3.0),
        )
        assert potential.name == "spotlift_latent_share_likelihood"

        idata = pm.sample(
            draws=120,
            tune=120,
            chains=2,
            cores=1,
            progressbar=False,
            random_seed=7,
        )

    rho_draws = idata.posterior["spotlift_immediate_share"].values.ravel()
    assert np.all(np.isfinite(rho_draws))
    assert float(rho_draws.min()) > 0.0
    assert float(rho_draws.max()) < 1.0
    assert 0.15 < float(rho_draws.mean()) < 0.75
