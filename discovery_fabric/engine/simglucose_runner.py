"""discovery_fabric/engine/simglucose_runner.py — R206 approved medical-
device domain (the coder-pre-registered simglucose lane).

Open-source simulator (simglucose 0.2.11, BSD-3, UVA/Padova T1D model,
Dexcom G4 sensor, Insulet pump), CPU-only, deterministic per seed. This
module scores ONE 24 h episode for a fixed dosing policy and returns a
single scalar, with the objective declared in
eval/r204_medical_device_preregistration.json:

  TIR(70-180) - 0.5*hypo(<70) - 0.25*hyper(>180) - 2.0*severe_hypo(<54)

Zero LLM calls; no new guard/claim kind (a deterministic evaluator).
"""
from __future__ import annotations

import datetime
import random
import warnings
from typing import Any, Dict, List

SIMGLUCOSE_VERSION = "simglucose_runner/1.0.0"
STEPS = 480  # 24 h at 3-min CGM samples

warnings.filterwarnings("ignore")  # gym/pkg_resources deprecation noise


def score_episode(patient: str, meals: List[List[float]], seed: int,
                  basal_u_h: float, bolus_u_per_10g: float) -> Dict[str, Any]:
    """One deterministic episode. Returns the scalar objective plus the
    component rates; a simulator failure is typed, never a NaN score."""
    try:
        from simglucose.simulation.scenario import CustomScenario
        from simglucose.simulation.env import T1DSimEnv
        from simglucose.patient.t1dpatient import T1DPatient
        from simglucose.sensor.cgm import CGMSensor
        from simglucose.actuator.pump import InsulinPump
        from simglucose.controller.base import Action
        random.seed(seed)
        scenario = CustomScenario(
            start_time=datetime.datetime(2020, 1, 1),
            scenario=[(float(h), float(c)) for h, c in meals])
        env = T1DSimEnv(T1DPatient.withName(patient),
                        CGMSensor.withName("Dexcom", seed=seed),
                        InsulinPump.withName("Insulet"), scenario)
        env.reset()
        bg_values: List[float] = []
        # A meal at hour h occurs at step h*20 (3-minute sampling).
        meal_bolus = {}
        for hour, carbs in meals:
            meal_bolus[int(round(float(hour) * 20))] = (
                bolus_u_per_10g * float(carbs) / 10.0)
        # simglucose pump convention: basal is U/min (validated in
        # eval/r204_medical_device_validation.json; 0.6 U/h -> 0.01 U/min).
        basal_u_min = float(basal_u_h) / 60.0
        for step in range(STEPS):
            action = Action(basal=basal_u_min,
                            bolus=float(meal_bolus.get(step, 0.0)))
            _obs, _r, done, info = env.step(action)
            bg_values.append(float(info["bg"]))
            if done:
                break
        n = len(bg_values)
        tir = sum(1 for v in bg_values if 70 <= v <= 180) / n
        hypo = sum(1 for v in bg_values if v < 70) / n
        hyper = sum(1 for v in bg_values if v > 180) / n
        severe = sum(1 for v in bg_values if v < 54) / n
        objective = tir - 0.5 * hypo - 0.25 * hyper - 2.0 * severe
        return {"status": "OK", "version": SIMGLUCOSE_VERSION,
                "score": round(objective, 6), "n_samples": n,
                "tir": round(tir, 4), "hypo": round(hypo, 4),
                "hyper": round(hyper, 4), "severe_hypo": round(severe, 4),
                "seed": seed, "patient": patient}
    except Exception as e:  # noqa: BLE001 typed refusal
        return {"status": "REFUSED", "version": SIMGLUCOSE_VERSION,
                "score": None,
                "reason": f"{type(e).__name__}: {str(e)[:160]}"}
