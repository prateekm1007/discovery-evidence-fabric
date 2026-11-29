#!/usr/bin/env python3
"""tests/test_r208s1_controller_art19.py — Art. 19 battery for the R208
controller-space evaluator extensions (claim c-0327, owner R208 D2):
the SIGN-FIXED CGM-feedback control law, the ph_min prediction horizon,
and the candidate-set parser (the matched-budget arms' input).

Art. 19 tests:
  1. baseline-clone: identical (policy, episode) -> identical scalar
     (also with feedback engaged).
  2. slot-swap invariance: key order / irrelevant fields change
     nothing; a real lever change must move the scalar.
  3. all-ties: identical policies are always identical scalars.
  4. independent recompute: the control law's outputs recomputed by
     hand from the formula must match feedback_basal exactly.

Plus the SIGN-correctness contract (the R208 disclosed defect fix):
hyper RAISES basal, hypo CUTS it, rising glucose with a prediction
horizon raises it further; and parse_policy_set typed refusals (no
fallback, no padding).
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import pytest  # noqa: E402

from discovery_fabric.engine.simglucose_evaluator import (  # noqa: E402
    PolicyRefused, feedback_basal, parse_policy, parse_policy_set,
    run_episode,
)

EP = {"patient": "adolescent#001",
      "meals": [[2, 45], [8, 70], [13, 80]],
      "seed": 1000, "horizon_hours": 24}
CTRL = {"basal_u_h": 0.8, "bolus_u_per_10g": 0.4, "kp": 0.01,
        "target_cgm": 120}


# ---- 1. baseline-clone (feedback engaged) ----
def test_baseline_clone_with_feedback():
    p = parse_policy(dict(CTRL, ph_min=15))
    a = run_episode(dict(p), dict(EP))["objective"]
    b = run_episode(dict(p), dict(EP))["objective"]
    assert a == b


# ---- 2. slot-swap / irrelevant-field invariance ----
def test_slot_swap_invariance():
    p = parse_policy(dict(CTRL))
    base = run_episode(dict(p), dict(EP))["objective"]
    swapped = parse_policy({"target_cgm": 120, "kp": 0.01,
                            "bolus_u_per_10g": 0.4, "basal_u_h": 0.8})
    assert run_episode(dict(swapped), dict(EP))["objective"] == base
    extra = dict(p)
    extra["zzz"] = 1
    assert run_episode(extra, dict(EP))["objective"] == base
    moved = dict(p)
    moved["kp"] = 0.02      # a real lever change MUST move the scalar
    assert run_episode(moved, dict(EP))["objective"] != base


# ---- 3. all-ties ----
def test_all_ties():
    p = parse_policy(dict(CTRL))
    assert run_episode(dict(p), dict(EP))["objective"] == \
        run_episode(dict(p), dict(EP))["objective"]


# ---- 4. independent recompute of the control law (by hand) ----
def test_control_law_independent_recompute():
    p = parse_policy(dict(CTRL, ki=0.0005, kd=0.1, ph_min=30))
    cgm, prev, i_err = 200.0, 190.0, 100.0
    got_b, got_i = feedback_basal(p, cgm, prev, i_err)
    # hand recompute from the documented formula
    e = cgm - p["target_cgm"]
    i2 = i_err + e * 3.0
    i_term = min(max(p["ki"] * i2, -0.5), 0.5)
    slope = (cgm - prev) / 3.0
    pred = cgm + slope * p["ph_min"]
    e_p = pred - p["target_cgm"]
    exp_b = min(max(p["basal_u_h"] + p["kp"] * e_p + i_term
                    + p["kd"] * slope, 0.0), 3.0)
    assert abs(got_b - exp_b) < 1e-12
    assert abs(got_i - i2) < 1e-12


# ---- the SIGN contract (the disclosed R208 defect fix) ----
def test_sign_contract_hyper_raises_hypo_cuts():
    p = parse_policy(dict(CTRL))
    b_hyper, _ = feedback_basal(p, 200.0, 190.0, 0.0)
    b_hypo, _ = feedback_basal(p, 60.0, 70.0, 0.0)
    assert b_hyper > p["basal_u_h"], "hyperglycemia must RAISE basal"
    assert b_hypo < p["basal_u_h"], "hypoglycemia must CUT basal"


def test_prediction_horizon_extends_rising_response():
    p0 = parse_policy(dict(CTRL, ph_min=0))
    p30 = parse_policy(dict(CTRL, ph_min=30))
    b0, _ = feedback_basal(p0, 160.0, 150.0, 0.0)
    b30, _ = feedback_basal(p30, 160.0, 150.0, 0.0)
    assert b30 > b0, "a rising trajectory with a prediction horizon \
must respond earlier (more basal)"


def test_feedback_episode_beats_blind_on_hyper_failure():
    """The corrected law must be USABLE, not just sign-correct: with a
    deliberately under-dosed base policy (hyper failure), engaging
    modest feedback must improve the objective."""
    blind = parse_policy({"basal_u_h": 0.4, "bolus_u_per_10g": 0.2})
    fb = parse_policy({"basal_u_h": 0.4, "bolus_u_per_10g": 0.2,
                       "kp": 0.008, "ph_min": 20, "target_cgm": 130})
    o_blind = run_episode(dict(blind), dict(EP))["objective"]
    o_fb = run_episode(dict(fb), dict(EP))["objective"]
    assert o_fb > o_blind


# ---- parse_policy_set: typed refusals, NO fallback padding ----
def test_parse_policy_set_no_fallback():
    s = parse_policy_set({"policies": [
        {"basal_u_h": 0.5, "bolus_u_per_10g": 0.4}] * 6
        + [{"basal_u_h": "bad"}]
        + [{"basal_u_h": 0.9, "bolus_u_per_10g": 0.5}]})
    assert len(s) == 7, "6 dup + 1 valid survive; invalid skipped"
    with pytest.raises(PolicyRefused, match="REFUSED_SET_NOT_A_LIST"):
        parse_policy_set({"no_policies_here": 1})
    with pytest.raises(PolicyRefused, match="REFUSED_SET_NOT_JSON"):
        parse_policy_set("not json at all")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
