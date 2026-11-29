"""discovery_fabric/engine/simglucose_evaluator.py — the APPROVED
medical-device domain evaluator (owner R206; auditor-approved
pre-registration eval/r204_medical_device_preregistration.json).

Domain: closed-loop insulin dosing (artificial-pancreas controller
tuning) for type-1 diabetes on simglucose 0.2.11 (UVA/Padova T1D
models, BSD-3-Clause, CPU-only, deterministic).

Role in the engine: the PHYSICS VERIFIER for candidate dosing
policies (Art. 10/11 — the simulator judges; no LLM scores its own
family's output; the two-family panel requirement does not apply to
this scalar, per the preregistration's art26_note).

POLICY SCHEMA (what an LLM proposal is mapped onto, with clamps):
  basal_u_h          basal insulin infusion, U/h       [0.0, 3.0]
  bolus_u_per_10g    meal bolus, U per 10 g carbs     [0.0, 2.0]
  bolus_lead_min     bolus lead time before the meal   [-30, 30]
  kp, ki, kd         optional CGM-feedback gains on the
                     basal channel (proportional /
                     integral / derivative), clamped   [0, 0.05],
                     [0, 0.001], [0, 0.5]
  target_cgm         CGM setpoint for the feedback
                     controller, mg/dL                [100, 140]
  Missing optional levers default to OFF (no feedback, no lead);
  a missing REQUIRED lever is a typed refusal (Art. 3) — never a
  silent default.

EPISODE (the DEV-set schema, eval/r204_medical_device_dev_set.json):
  patient (adolescent#001-008 / adult#001-008), meals [[h, g]...],
  seed, horizon 24 h, 3-min CGM cadence (Dexcom), Insulet pump.

OBJECTIVE (pre-registered, Art. 9 labelled ASSUMPTION):
  TIR(70-180) - 0.5*hypo(<70) - 0.25*hyper(>180) - 2.0*severe(<54)
computed over all CGM samples of the episode; one scalar, higher is
better; NaN/Inf states are typed REFUSED, never a score.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

EVALUATOR_VERSION = "simglucose_evaluator/1.0.0"

# ---- safety clamps (typed LABELLED ASSUMPTIONS, Art. 9) ----
# ranges bound what an LLM proposal may do physically; values follow
# clinical dosing practice for adolescent T1D (basal 0.3-1.5 U/h
# typical; bolus 0.4-1.0 U/10g typical; clamps are wide envelopes,
# not tuned to any patient).
CLAMPS = {
    "basal_u_h": (0.0, 3.0),
    "bolus_u_per_10g": (0.0, 2.0),
    "bolus_lead_min": (-30.0, 30.0),
    "kp": (0.0, 0.05),        # U/h per mg/dL error
    "ki": (0.0, 0.001),       # U/h per (mg/dL * min)
    "kd": (0.0, 0.5),         # U/h per (mg/dL/min)
    "ph_min": (0.0, 45.0),    # CGM prediction horizon, minutes
    "target_cgm": (100.0, 140.0),
}
REQUIRED = ("basal_u_h", "bolus_u_per_10g")

START = datetime(2026, 1, 1, 7, 0, 0)   # episode clock origin (fixed)
STEP_MIN = 3                            # Dexcom cadence

_objective_class = (
    "labelled ASSUMPTION (Art. 9 owner exception; the approved "
    "preregistration): penalty weights follow clinical-risk ordering "
    "(severe hypo worst); calibration path = recompute with 2x/0.5x "
    "weights, control ordering invariant (failure modes are disjoint)")


class PolicyRefused(ValueError):
    """A typed refusal for an invalid dosing policy (Art. 3)."""


def _clamp(name: str, value: float) -> float:
    lo, hi = CLAMPS[name]
    if math.isnan(value) or math.isinf(value):
        raise PolicyRefused(
            f"REFUSED_NAN_LEVER: {name}={value}")
    if value < lo or value > hi:
        raise PolicyRefused(
            f"REFUSED_LEVER_OUT_OF_CLAMP: {name}={value} outside "
            f"[{lo}, {hi}] (fail closed; clamped ranges are wide "
            "clinical envelopes, not tunable)")
    return value


def parse_policy(raw: Dict[str, Any]) -> Dict[str, float]:
    """Validate + clamp an LLM dosing proposal. Required levers must
    be present and numeric; optional levers default to OFF."""
    if not isinstance(raw, dict):
        raise PolicyRefused("REFUSED_NOT_A_MAPPING")
    out: Dict[str, float] = {}
    for name in REQUIRED:
        if name not in raw:
            raise PolicyRefused(
                f"REFUSED_MISSING_LEVER: {name} is required")
        try:
            v = float(raw[name])
        except (TypeError, ValueError) as e:
            raise PolicyRefused(
                f"REFUSED_NON_NUMERIC_LEVER: {name}={raw[name]!r}"
            ) from e
        out[name] = _clamp(name, v)
    out["bolus_lead_min"] = _clamp(
        "bolus_lead_min", float(raw.get("bolus_lead_min", 0.0)))
    out["kp"] = _clamp("kp", float(raw.get("kp", 0.0)))
    out["ki"] = _clamp("ki", float(raw.get("ki", 0.0)))
    out["kd"] = _clamp("kd", float(raw.get("kd", 0.0)))
    out["ph_min"] = _clamp("ph_min", float(raw.get("ph_min", 0.0)))
    out["target_cgm"] = _clamp(
        "target_cgm", float(raw.get("target_cgm", 120.0)))
    return out


def parse_policy_set(raw_draw: Any, limit: int = 8) \
        -> List[Dict[str, float]]:
    """Parse a candidate SET from one generation (the matched-budget
    arms of the R208 gate): accepts {"policies": [...]} or a bare
    list; every entry is validated by parse_policy (per-candidate
    typed skip); NO fallback — the LLM generates every candidate
    (owner clause c); a shortfall is the caller's to type, never
    padded by the harness."""
    if isinstance(raw_draw, str):
        try:
            raw_draw = json.loads(raw_draw)
        except json.JSONDecodeError as e:
            raise PolicyRefused(f"REFUSED_SET_NOT_JSON: {e}")
    seq = raw_draw.get("policies") if isinstance(raw_draw, dict) \
        else raw_draw
    if not isinstance(seq, list):
        raise PolicyRefused("REFUSED_SET_NOT_A_LIST")
    out: List[Dict[str, float]] = []
    for p in seq[:limit]:
        if not isinstance(p, dict):
            continue                # per-candidate typed skip
        try:
            out.append(parse_policy(p))
        except PolicyRefused:
            continue
    return out[:limit]


def _make_env(patient: str, meals: List[List[float]], seed: int):
    from simglucose.simulation.env import T1DSimEnv
    from simglucose.patient.t1dpatient import T1DPatient
    from simglucose.sensor.cgm import CGMSensor
    from simglucose.actuator.pump import InsulinPump
    from simglucose.simulation.scenario import CustomScenario
    p = T1DPatient.withName(patient)
    sensor = CGMSensor.withName("Dexcom", seed=seed)
    pump = InsulinPump.withName("Insulet")
    scenario = CustomScenario(
        start_time=START,
        scenario=[(float(h), float(g)) for h, g in meals])
    return T1DSimEnv(p, sensor, pump, scenario)


def feedback_basal(pol: Dict[str, float], cgm: float,
                    prev_cgm: Optional[float],
                    i_err_min: float) -> Tuple[float, float]:
    """The CGM-feedback control law (pure function — battery-tested).

    R208 SIGN FIX (disclosed defect, Art. 5): the R206 block computed
    err = target - cgm and applied kp*err to basal — ANTI-CONTROL
    (basal ROSE on hypo, FELL on hyper). The corrected law: e = cgm -
    target (RAISE basal on hyper, CUT on hypo); the P term acts on
    the ph_min-PREDICTED glucose; the I term accumulates the raw
    error with anti-windup; the D term adds insulin when glucose
    RISES. The R206 D2 records stand as measured bytes, but their
    feedback-lever results are invalid controller evidence.

    Returns (basal_u_h, updated_i_err_min)."""
    target = pol["target_cgm"]
    e = cgm - target
    i_err_min += e * STEP_MIN
    i_term = min(max(pol["ki"] * i_err_min, -0.5), 0.5)  # anti-windup
    slope = 0.0 if prev_cgm is None else (cgm - prev_cgm) / STEP_MIN
    predicted = cgm + slope * pol["ph_min"]
    e_p = predicted - target
    basal = pol["basal_u_h"] + pol["kp"] * e_p + i_term \
        + pol["kd"] * slope
    basal = min(max(basal, CLAMPS["basal_u_h"][0]),
                CLAMPS["basal_u_h"][1])
    return basal, i_err_min


def run_episode(policy: Dict[str, float], episode: Dict[str, Any]) \
        -> Dict[str, Any]:
    """One deterministic 24 h episode. Returns the objective scalar
    plus diagnostics. The basal channel carries optional PID feedback
    on CGM (kp/ki/kd; all-zero = open-loop basal-bolus)."""
    from simglucose.controller.base import Action

    pol = parse_policy(policy)   # typed refusal propagates (Art. 3)
    patient = episode["patient"]
    meals = episode["meals"]
    seed = int(episode["seed"])
    horizon_min = int(episode.get("horizon_hours", 24) * 60)

    env = _make_env(patient, meals, seed)
    # meal times in sim minutes (episode clock starts at START);
    # bolus fire-times snap to the 3-min CGM grid (the episode is
    # stepped on t=0,3,6,...; an unsnapped lead like 10 min against a
    # 120-min meal would NEVER fire — caught in the dev-gate smoke
    # run, fixed here with grid snap + typed disclosure)
    meal_min = {int(round(h * 60)): float(g) for h, g in meals}
    lead_steps = int(round(pol["bolus_lead_min"] / STEP_MIN)) \
        if pol.get("bolus_lead_min") else 0

    obs, _, done, _ = env.reset()
    cgm_readings: List[float] = []
    insulin_total = 0.0
    i_err = 0.0          # integral of CGM error (mg/dL * min)
    prev_cgm: Optional[float] = None
    t = 0
    while t < horizon_min and not done:
        cgm = float(obs.CGM)
        # --- basal with optional PID feedback ---
        basal = pol["basal_u_h"]
        if pol["kp"] or pol["ki"] or pol["kd"] or pol["ph_min"]:
            basal, i_err = feedback_basal(pol, cgm, prev_cgm, i_err)
        # --- meal bolus (optionally led; fire-time snapped to the
        # 3-min grid so every bolus actually delivers) ---
        bolus = 0.0
        for mt, grams in meal_min.items():
            if mt - lead_steps * STEP_MIN == t:
                bolus += grams / 10.0 * pol["bolus_u_per_10g"]
        action = Action(basal=basal / 60.0, bolus=bolus)
        obs, _, done, _ = env.step(action)
        cgm_readings.append(cgm)
        insulin_total += basal / 60.0 * STEP_MIN + bolus
        prev_cgm = cgm
        t += STEP_MIN

    if not cgm_readings:
        raise PolicyRefused("REFUSED_EMPTY_EPISODE")
    n = len(cgm_readings)
    tir = sum(1 for c in cgm_readings if 70.0 <= c <= 180.0) / n
    hypo = sum(1 for c in cgm_readings if c < 70.0) / n
    hyper = sum(1 for c in cgm_readings if c > 180.0) / n
    severe = sum(1 for c in cgm_readings if c < 54.0) / n
    objective = tir - 0.5 * hypo - 0.25 * hyper - 2.0 * severe
    if math.isnan(objective) or math.isinf(objective):
        raise PolicyRefused("REFUSED_NAN_OBJECTIVE")
    return {
        "objective": round(objective, 4),
        "tir": round(tir, 4), "hypo": round(hypo, 4),
        "hyper": round(hyper, 4), "severe_hypo": round(severe, 4),
        "insulin_total_U": round(insulin_total, 2),
        "n_cgm_samples": n,
        "cgm_final": round(cgm_readings[-1], 1),
    }


def score_candidate(policy: Dict[str, Any],
                    episode: Dict[str, Any]) -> float:
    """The gate-4 scalar: one episode, one objective. Typed refusals
    raise (never a NaN score); the caller records them as failures."""
    return run_episode(policy, episode)["objective"]


def clinical_context(patient: str) -> str:
    """Per-patient clinical context derived from the simulator's OWN
    patient parameters (the UVA/Padova model constants — not invented):
    body weight and the steady-state basal rate (u2ss*BW/6000,
    pmol/kg/min -> U/min -> U/h). This is the context a clinician (or
    an LLM) needs to dose safely; both gate arms receive it
    IDENTICALLY, so the strategy-vs-plain lever is unaffected."""
    from simglucose.patient.t1dpatient import T1DPatient
    pr = T1DPatient.withName(patient)._params
    bw = float(pr.get("BW"))
    u2ss = float(pr.get("u2ss"))
    basal_ss = u2ss * bw / 6000.0 * 60.0   # U/h
    return (f"patient {patient}: body weight {bw:.1f} kg; the model's "
            f"steady-state (euglycemia-maintaining) basal rate is "
            f"{basal_ss:.2f} U/h; a typical total daily insulin "
            f"requirement is ~0.7 U/kg/day (~{0.7 * bw:.0f} U/day for "
            "this patient); meal boluses are typically 0.4-1.0 U per "
            "10 g carbs adjusted by insulin sensitivity")


def controls(episode: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The pre-registered controls on the S1/adolescent#001 episode
    (or a supplied episode): known-good basal-bolus, no-bolus (hyper
    failure), over-bolus (hypo failure). The interior optimum these
    prove is the preregistration's measured basis."""
    ep = episode or {
        "patient": "adolescent#001",
        "meals": [[2, 45], [8, 70], [13, 80]],
        "seed": 1000, "horizon_hours": 24,
    }
    good = run_episode(
        {"basal_u_h": 0.6, "bolus_u_per_10g": 0.4}, ep)
    bad_no_bolus = run_episode(
        {"basal_u_h": 0.6, "bolus_u_per_10g": 0.0}, ep)
    bad_over = run_episode(
        {"basal_u_h": 0.6, "bolus_u_per_10g": 1.0}, ep)
    return {
        "record": "SIMGLUCOSE_CONTROLS/1.0.0",
        "evaluator": EVALUATOR_VERSION,
        "objective_class": _objective_class,
        "episode": {k: ep[k] for k in ("patient", "meals", "seed")},
        "known_good": good,
        "known_bad_no_bolus": bad_no_bolus,
        "known_bad_over_bolus": bad_over,
        "separation_no_bolus": round(
            good["objective"] - bad_no_bolus["objective"], 4),
        "separation_over_bolus": round(
            good["objective"] - bad_over["objective"], 4),
        "separates": (
            good["objective"] - bad_no_bolus["objective"] >= 0.15
            and good["objective"] - bad_over["objective"] >= 0.15),
    }
