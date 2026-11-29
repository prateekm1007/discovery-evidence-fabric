#!/usr/bin/env python3
"""tests/test_r205s1_des_sim_art19.py — the Art. 19 metric unit tests
for the R205 drug-eluting-stent simulator score (the parallel lane's
instrument, discovery_fabric/engine/drug_eluting_stent_simulator.py),
supplied by the VERIFIER (builder-r205s1, claim c-0324 — the executor
lane shipped the simulator without these; Art. 19: "every metric ships
with" the four tests; this gap is typed in the verification record).

The four Art. 19 tests, mapped to score():
  1. baseline-clone: identical inputs -> identical score (no hidden
     state; the explicit-Euler grid is fixed).
  2. slot-swap invariance: irrelevant/unknown keys must not change the
     score; a REAL lever change must (non-vacuous).
  3. all-ties: equal physics -> equal score, never inflated; distinct
     failure modes stay distinct.
  4. independent tally recompute: the scalar recomputed from the RAW
     tissue_profile bytes must match score() exactly.

Plus Art. 3 typed-refusal probes (fail closed, never NaN) and the
controls-separation contract the executor's SUMMARY claims.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import pytest  # noqa: E402

from discovery_fabric.engine.drug_eluting_stent_simulator import (  # noqa: E402
    DEFAULTS, controls, cumulative_release, score, tissue_profile,
)

GOOD = {"M0_ug": 50.0, "F_burst": 0.10, "k_burst_per_day": 1.0,
        "k_diff_per_sqrtday": 0.15, "k_clear_per_day": 0.35}
BURST_BAD = {"M0_ug": 100.0, "F_burst": 0.95, "k_burst_per_day": 12.0,
             "k_diff_per_sqrtday": 0.05}
SLOW_BAD = {"M0_ug": 20.0, "F_burst": 0.02, "k_burst_per_day": 0.1,
            "k_diff_per_sqrtday": 0.04}


# ---- 1. baseline-clone ----
def test_baseline_clone_determinism():
    assert score(dict(GOOD))["score"] == score(dict(GOOD))["score"]
    # interleaved call history must not leak state
    seq = [GOOD, BURST_BAD, GOOD, SLOW_BAD, GOOD]
    out = [score(dict(c))["score"] for c in seq]
    assert out[0] == out[2] == out[4]


# ---- 2. slot-swap / irrelevant-field invariance ----
def test_slot_swap_invariance():
    base = score(dict(GOOD))["score"]
    extra = dict(GOOD)
    extra["strategy_arm"] = "departure"
    extra["zzz_unused"] = 12345
    assert score(extra)["score"] == base
    # a real lever move changes the score
    moved = dict(GOOD)
    moved["M0_ug"] = 55.0
    assert score(moved)["score"] != base


# ---- 3. all-ties stay ties; failure modes distinct ----
def test_all_ties_and_failure_modes():
    g = score(dict(GOOD))
    bb = score(dict(BURST_BAD))
    sb = score(dict(SLOW_BAD))
    assert g["status"] == bb["status"] == sb["status"] == "OK"
    assert g["score"] > bb["score"], "good must beat burst-bad"
    assert g["score"] > sb["score"], "good must beat slow-bad"
    # the two failure modes are DIFFERENT physics: burst-bad is toxic,
    # slow-bad is sub-therapeutic — never conflated
    assert bb["toxic_fraction"] > sb["toxic_fraction"]
    assert sb["subtherapeutic_fraction"] > bb["subtherapeutic_fraction"]


# ---- 4. independent tally recompute from raw bytes ----
def test_independent_recompute():
    api = score(dict(GOOD))
    p = dict(DEFAULTS)
    p.update(GOOD)
    prof = tissue_profile(p)
    n_x = len(prof[0])
    n_t = len(prof)
    x_idx = min(n_x - 1, int(round(p["target_depth_mm"]
                                   / p["wall_depth_mm"] * (n_x - 1))))
    series = [row[x_idx] for row in prof]
    in_w = sum(1 for v in series if p["C_low"] <= v <= p["C_high"])
    tox = sum(1 for v in series if v > p["C_high"])
    gap = sum(1 for v in series if v < p["C_low"])
    rel = cumulative_release(30.0, p)
    raw = (in_w - 0.5 * tox - 0.5 * gap) / n_t * min(1.0, rel / 0.70)
    raw = max(0.0, min(1.0, raw))
    assert abs(raw - api["score"]) < 1e-6, \
        f"raw recompute {raw} != API {api['score']}"


# ---- Art. 3 typed refusals ----
def test_typed_refusals_never_nan():
    for bad in ({"M0_ug": float("nan")},
                {"M0_ug": float("inf")},
                {"M0_ug": -1.0},
                {"C_low": 2.0, "C_high": 1.0},
                {"k_clear_per_day": "not-a-number"}):
        r = score(bad)
        assert r["status"] == "REFUSED", bad
        assert r["score"] is None, bad


# ---- the controls contract the executor's SUMMARY claims ----
def test_controls_separation_from_bytes():
    c = controls()
    assert c["separation"] is True
    assert c["good"]["score"] > c["burst_bad"]["score"]
    assert c["good"]["score"] > c["slow_bad"]["score"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
