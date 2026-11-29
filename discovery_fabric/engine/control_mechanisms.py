"""discovery_fabric/engine/control_mechanisms.py — R212 decisive fix.

Executable CONTROL mechanisms borrowed from real patent records. A
mechanism is no longer a label beside a 2-parameter policy: it MODIFIES
the simulated controller, so two different mechanism sets with identical
basal/bolus MUST produce different simulator scores.

Classes (from the re-mined control-patent corpus):
  PREDICTIVE_SUSPEND  - suspend basal when hypoglycaemia is predicted
  MPC                 - proportional model-predictive basal correction
  ADAPTIVE_BASAL      - circadian (dawn-phenomenon) basal scaling
  BOLUS_CALCULATOR    - meal bolus + correction for above-target glucose
  KALMAN_FILTER       - filtered CGM estimate drives the feedback loop

All parameters of the executable mapping are fixed, declared here and
provenance-bound to the patent class (Art. 9: labelled ASSUMPTION with a
calibration path — the wiring test measures whether the mechanism changes
physics; no threshold is smuggled in silently).
"""
from __future__ import annotations

import datetime
import random
import types
from typing import Any, Dict, List

from discovery_fabric.engine.simglucose_runner import STEPS

CONTROL_VERSION = "control_mechanisms/1.0.0"
MECHANISM_CLASSES = (
    "PREDICTIVE_SUSPEND", "MPC", "ADAPTIVE_BASAL",
    "BOLUS_CALCULATOR", "KALMAN_FILTER",
)
CLASS_KEYWORDS = {
    "PREDICTIVE_SUSPEND": ("predictive", "suspend", "hypoglycemia prediction",
                           "low glucose suspend"),
    "MPC": ("model predictive", "mpc", "predictive control", "horizon"),
    "ADAPTIVE_BASAL": ("adaptive basal", "basal rate", "circadian",
                       "dawn phenomenon"),
    "BOLUS_CALCULATOR": ("bolus calculator", "carbohydrate", "bolus dose",
                         "correction bolus"),
    "KALMAN_FILTER": ("kalman", "state estimate", "filtering", "estimation"),
}


def classify_patent(title: str, snippet: str) -> str:
    text = (title + " " + snippet).lower()
    scores = {k: sum(text.count(w) for w in ws)
              for k, ws in CLASS_KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "UNCLASSIFIED"


def _setup(patient: str, meals: List[List[float]], seed: int):
    from simglucose.simulation.scenario import CustomScenario
    from simglucose.simulation.env import T1DSimEnv
    from simglucose.patient.t1dpatient import T1DPatient
    from simglucose.sensor.cgm import CGMSensor
    from simglucose.actuator.pump import InsulinPump
    from simglucose.controller.base import Action
    random.seed(seed)
    env = T1DSimEnv(
        T1DPatient.withName(patient),
        CGMSensor.withName("Dexcom", seed=seed),
        InsulinPump.withName("Insulet"),
        CustomScenario(start_time=datetime.datetime(2020, 1, 1),
                       scenario=[(float(h), float(c)) for h, c in meals]))
    env.reset()
    env.patient._params = types.SimpleNamespace(**{
        k: v for k, v in env.patient._params.items()})
    return env, Action


def score_hybrid_episode(patient: str, meals: List[List[float]], seed: int,
                         policy: Dict[str, Any]) -> Dict[str, Any]:
    """Score a HYBRID controller. `policy` carries numeric basal/bolus
    plus `mechanisms` (list of mechanism classes). The mechanisms change
    the insulin actually delivered each step."""
    try:
        mechs = [m for m in (policy.get("mechanisms") or [])
                 if m in MECHANISM_CLASSES]
        base = float(policy["basal_U_per_h"])
        bolus = float(policy["bolus_U_per_10g"])
        if not (0 < base <= 5 and 0 <= bolus <= 3):
            raise ValueError("policy levers out of range")
        env, Action = _setup(patient, meals, seed)
        meal_bolus = {}
        for hour, carbs in meals:
            meal_bolus[int(round(float(hour) * 20))] = (
                bolus * float(carbs) / 10.0)
        bg_values, filtered = [], 140.0
        suspended = 0
        for step in range(STEPS):
            bg = bg_values[-1] if bg_values else 140.0
            filtered = 0.7 * filtered + 0.3 * bg
            sense = filtered if "KALMAN_FILTER" in mechs else bg
            basal_u_min = base / 60.0
            if "MPC" in mechs:
                basal_u_min *= max(0.0, 1.0 + 0.30 * (sense - 140.0) / 100.0)
            if "ADAPTIVE_BASAL" in mechs and 4.0 <= step * 3 / 60.0 < 8.0:
                basal_u_min *= 1.30
            if "PREDICTIVE_SUSPEND" in mechs and sense < 110:
                basal_u_min = 0.0
                suspended += 1
            basal_u_min = min(0.2, max(0.0, basal_u_min))
            dose = float(meal_bolus.get(step, 0.0))
            if "BOLUS_CALCULATOR" in mechs and dose > 0 and sense > 180:
                dose += min(2.0, (sense - 180.0) / 40.0)
            _o, _r, done, info = env.step(
                Action(basal=basal_u_min, bolus=dose))
            bg_values.append(float(info["bg"]))
            if done:
                break
        n = len(bg_values)
        tir = sum(1 for v in bg_values if 70 <= v <= 180) / n
        hypo = sum(1 for v in bg_values if v < 70) / n
        hyper = sum(1 for v in bg_values if v > 180) / n
        severe = sum(1 for v in bg_values if v < 54) / n
        return {
            "status": "OK", "version": CONTROL_VERSION,
            "mechanisms": mechs,
            "score": round(tir - 0.5 * hypo - 0.25 * hyper - 2.0 * severe, 6),
            "tir": round(tir, 4), "hypo": round(hypo, 4),
            "hyper": round(hyper, 4), "severe_hypo": round(severe, 4),
            "suspended_steps": suspended, "n_samples": n,
        }
    except Exception as e:  # noqa: BLE001 typed refusal
        return {"status": "REFUSED", "version": CONTROL_VERSION,
                "score": None,
                "reason": f"{type(e).__name__}: {str(e)[:160]}"}


def wiring_test(patient: str, meals: List[List[float]], seed: int,
                basal: float = 0.6, bolus: float = 0.4) -> Dict[str, Any]:
    """The decisive check: basal/bolus HELD FIXED, only mechanism ids vary.
    At least two distinct scores required, else mechanisms are decoration."""
    scores = {}
    for m in MECHANISM_CLASSES:
        scores[m] = score_hybrid_episode(
            patient, meals, seed,
            {"basal_U_per_h": basal, "bolus_U_per_10g": bolus,
             "mechanisms": [m]})["score"]
    distinct = len(set(scores.values()))
    return {"patient": patient, "seed": seed,
            "basal_U_per_h": basal, "bolus_U_per_10g": bolus,
            "scores": scores, "distinct_scores": distinct,
            "wired": distinct >= 2}
