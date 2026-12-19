"""Fast unit tests for the standalone public interactive demo builder."""

from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "examples" / "build_public_demo.py"


def _load_demo_module():
    spec = importlib.util.spec_from_file_location("build_public_demo", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules["build_public_demo"] = mod
    spec.loader.exec_module(mod)
    return mod


def _spot_row(
    spot_id: str,
    channel: str,
    cost: float,
    lift: float | None,
    minute_offset: int = 0,
    is_overlapping: bool = False,
) -> dict:
    ts = datetime(2026, 3, 15, 20, 0, tzinfo=timezone.utc) + timedelta(minutes=minute_offset)
    return {
        "spot_id": spot_id,
        "timestamp": ts,
        "channel": channel,
        "creative_id": "CRT_1",
        "cost": cost,
        "grp": 2.0,
        "incremental_lift": lift,
        "cpiv": (cost / lift) if (lift is not None and lift > 0) else None,
        "is_overlapping": is_overlapping,
    }


def test_campaign_cpiv_and_exclusions_exact_arithmetic():
    mod = _load_demo_module()

    # Base: two €1,000 spots yielding 1,000 and 100 visits -> €2,000 / 1,100 = €1.82
    base_df = pd.DataFrame([
        _spot_row("S1", "RTL", 1000.0, 1000.0, 0),
        _spot_row("S2", "VOX", 1000.0, 100.0, 10),
    ])
    m_base = mod.compute_demo_metrics(base_df)
    assert m_base.campaign_cpiv == pytest.approx(2000.0 / 1100.0)
    assert "€1.82" in mod.render_demo_html(m_base)
    assert m_base.excluded_spend == pytest.approx(0.0)

    # Add excluded €500 row -> changes excluded spend only, campaign CPIV stays €1.82
    excl_df = pd.concat([
        base_df,
        pd.DataFrame([_spot_row("S3", "Joyn", 500.0, None, 20)]),
    ], ignore_index=True)
    m_excl = mod.compute_demo_metrics(excl_df)
    assert m_excl.eligible_spend == pytest.approx(2000.0)
    assert m_excl.excluded_spots == 1
    assert m_excl.excluded_spend == pytest.approx(500.0)
    assert m_excl.campaign_cpiv == pytest.approx(2000.0 / 1100.0)

    # Add eligible €200 row at -100 visits -> €2,200 / 1,000 = €2.20
    neg_df = pd.concat([
        excl_df,
        pd.DataFrame([_spot_row("S4", "RTL", 200.0, -100.0, 30)]),
    ], ignore_index=True)
    m_neg = mod.compute_demo_metrics(neg_df)
    assert m_neg.eligible_spend == pytest.approx(2200.0)
    assert m_neg.estimated_visits == pytest.approx(1000.0)
    assert m_neg.campaign_cpiv == pytest.approx(2.20)
    assert "€2.20" in mod.render_demo_html(m_neg)

    # Campaign Total never appears as a ranked station row
    station_names = [s.station for s in m_neg.stations]
    assert "Campaign Total" not in station_names


def test_nonpositive_total_missing_interval_no_eligible_and_escaping():
    mod = _load_demo_module()

    df = pd.DataFrame([
        _spot_row("S1", "<script>alert(1)</script>", 1000.0, -50.0, 0),
        _spot_row("S2", "VOX & Co", 500.0, None, 10),
    ])
    metrics = mod.compute_demo_metrics(df, summary=None)

    assert metrics.campaign_cpiv is None
    # Station with zero eligible rows sorts last
    assert metrics.stations[-1].station == "VOX & Co"
    assert metrics.stations[-1].eligible_airings == 0
    assert metrics.stations[-1].cpiv is None

    rendered = mod.render_demo_html(metrics)
    assert "N/A" in rendered
    assert "Interval unavailable" in rendered
    assert "No estimate" in rendered
    assert "<script>alert(1)</script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "VOX &amp; Co" in rendered
    assert "NaN" not in rendered
    assert "Infinity" not in rendered


def test_reconciliation_and_check_mode_without_overwriting(tmp_path, monkeypatch):
    mod = _load_demo_module()

    df = pd.DataFrame([
        _spot_row("S1", "RTL", 1200.50, 300.25, 0, is_overlapping=True),
        _spot_row("S2", "ProSieben", 800.25, 199.75, 2, is_overlapping=True),
        _spot_row("S3", "VOX", 500.00, 50.00, 30),
        _spot_row("S4", "Joyn", 400.00, 80.00, 60),
    ])
    fake_metrics = mod.compute_demo_metrics(df)

    # Reconciliation invariant
    assert sum(s.eligible_spend for s in fake_metrics.stations) == pytest.approx(fake_metrics.eligible_spend, abs=0.01)
    assert sum(s.estimated_visits or 0.0 for s in fake_metrics.stations) == pytest.approx(fake_metrics.estimated_visits, abs=0.01)

    target = tmp_path / "index.html"
    monkeypatch.setattr(mod, "OUTPUT_PATH", target)
    monkeypatch.setattr(mod, "run_demo_generation", lambda: fake_metrics)

    # Missing file -> --check exits nonzero and does not create file
    assert mod.main(["--check"]) == 1
    assert not target.exists()

    # Stale file -> --check exits nonzero and leaves original content untouched
    target.write_text("stale content", encoding="utf-8")
    assert mod.main(["--check"]) == 1
    assert target.read_text(encoding="utf-8") == "stale content"

    # Generate writes file; subsequent --check succeeds
    assert mod.main([]) == 0
    first_bytes = target.read_bytes()
    assert mod.main(["--check"]) == 0
    assert target.read_bytes() == first_bytes
