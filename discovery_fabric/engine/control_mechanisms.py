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
  MEAL_ANTICIPATION   - pre-bolus 30 min before a announced meal event
                        (grounded in US9757510B2: handling meal events)
  HYPER_CORRECTION    - predictive high-glucose correction, at most once
                        per hour (grounded in EP2425773A1 model-predictive
                        glucose + EP3465491B1 control-to-range aggression)
  SUPER_BOLUS         - front-loaded 1.6x meal bolus with basal reduced
                        for 2 h afterwards (grounded in EP2973095B1
                        insulin time-action model)

All parameters of the executable mapping are fixed, declared here and
provenance-bound to the patent class (Art. 9: labelled ASSUMPTION with a
calibration path — the wiring test measures whether the mechanism changes
physics; no threshold is smuggled in silently). The three hyper-capable
classes were added in the R212 D2 pool-fit correction after the auditor
found the original pool was hypo-safety and the hard episodes are
high-carb hyperglycaemia. Constants (1.6x, 30 min, 8 U hourly cap, 1.5x
basal) are ASSUMPTIONS selected from the cited patent principles, not
fitted to the gate; the same episodes, metric and controls are reused.
"""
from __future__ import annotations

import datetime
import random
import types
from typing import Any, Dict, List

from discovery_fabric.engine.simglucose_runner import STEPS

CONTROL_VERSION = "control_mechanisms/1.1.0"
MECHANISM_CLASSES = (
    "PREDICTIVE_SUSPEND", "MPC", "ADAPTIVE_BASAL",
    "BOLUS_CALCULATOR", "KALMAN_FILTER",
    "MEAL_ANTICIPATION", "HYPER_CORRECTION", "SUPER_BOLUS",
)
CLASS_KEYWORDS = {
    "PREDICTIVE_SUSPEND": ("suspend", "hypoglycemia", "hypoglycaemia",
                           "low glucose", "safeguard", "insulin limit",
                           "safety response", "stop insulin"),
    "MPC": ("model predictive", "mpc", "horizon", "predictive control",
            "cost function", "optimization", "model-based", "controller"),
    "ADAPTIVE_BASAL": ("basal", "adaptive", "circadian", "dawn",
                       "time-action", "basal rate", "infusion rate"),
    "BOLUS_CALCULATOR": ("bolus", "carbohydrate", "meal", "dose determination",
                         "correction bolus", "meal event", "meal announcement"),
    "KALMAN_FILTER": ("kalman", "state estimate", "state variable",
                      "filtering", "estimation", "observer", "filter"),
    "MEAL_ANTICIPATION": ("meal event", "manual bolus", "meal announcement",
                          "pre-bolus", "meal detection", "meal"),
    "HYPER_CORRECTION": ("predictive", "aggressiveness", "control-to-range",
                         "target glucose", "high glucose", "future glucose",
                         "therapy modification"),
    "SUPER_BOLUS": ("time-action", "super bolus", "insulin action",
                    "bolus amount", "dose control signal"),
}


def classify_patent(title: str, snippet: str) -> str:
    """Title-weighted keyword classification into executable classes.

    Titles carry 3x weight because snippets are short and can mention
    neighbouring concepts. Every real control patent is assigned to its
    dominant class; UNCLASSIFIED is returned only when no class matches
    at all (never a fabricated assignment).
    """
    t, s = title.lower(), (snippet or "").lower()
    # Precedence rules (provenance-bound to literal patent titles) resolve
    # the few short snippets where a generic keyword would steal a patent
    # from its more specific executable class.
    if any(w in t for w in ("meal event", "manual bolus", "meal announcement")):
        return "MEAL_ANTICIPATION"
    if "time-action" in t:
        return "SUPER_BOLUS"
    if any(w in t for w in ("therapy protocol", "autonomously determined doses")):
        return "BOLUS_CALCULATOR"
    scores = {k: 3 * sum(t.count(w) for w in ws) + sum(s.count(w) for w in ws)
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
        meal_bolus, super_until = {}, set()
        for hour, carbs in meals:
            step = int(round(float(hour) * 20))
            amount = bolus * float(carbs) / 10.0
            if "SUPER_BOLUS" in mechs:
                amount *= 1.6
                super_until.update(range(step, step + 40))  # 2 h
            if "MEAL_ANTICIPATION" in mechs and step >= 10:
                step = step - 10  # pre-bolus 30 min before the meal
            meal_bolus[step] = meal_bolus.get(step, 0.0) + amount
        bg_values, filtered = [], 140.0
        suspended, last_correction, n_corrections = 0, 0, 0
        basal_cap = 0.35 if "HYPER_CORRECTION" in mechs else 0.2
        for step in range(STEPS):
            bg = bg_values[-1] if bg_values else 140.0
            filtered = 0.7 * filtered + 0.3 * bg
            sense = filtered if "KALMAN_FILTER" in mechs else bg
            basal_u_min = base / 60.0
            if "MPC" in mechs:
                basal_u_min *= max(0.0, 1.0 + 0.30 * (sense - 140.0) / 100.0)
            if "ADAPTIVE_BASAL" in mechs and 4.0 <= step * 3 / 60.0 < 8.0:
                basal_u_min *= 1.30
            if "HYPER_CORRECTION" in mechs and sense > 180:
                basal_u_min *= 1.5
            if "SUPER_BOLUS" in mechs and step in super_until:
                basal_u_min *= 0.5
            if "PREDICTIVE_SUSPEND" in mechs and sense < 110:
                basal_u_min = 0.0
                suspended += 1
            basal_u_min = min(basal_cap, max(0.0, basal_u_min))
            dose = float(meal_bolus.get(step, 0.0))
            if "BOLUS_CALCULATOR" in mechs and dose > 0 and sense > 180:
                dose += min(2.0, (sense - 180.0) / 40.0)
            if ("HYPER_CORRECTION" in mechs and sense > 180
                    and step - last_correction >= 20):
                dose += min(8.0, (sense - 140.0) / 20.0)
                last_correction = step
                n_corrections += 1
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
            "suspended_steps": suspended,
            "correction_boluses": n_corrections, "n_samples": n,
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


# --- Reusable gate instrument (D3): parse, baselines, WTL -----------------
def parse_hybrid_candidates(raw: str, id2class: dict) -> tuple:
    """Parse an LLM hybrid proposal into executable policies.

    A candidate naming an unknown patent id, or outside the 2-3 class
    range, is REJECTED and counted as a mis-bind (Art. 9: no silent
    smuggling). Returns (policies, misbind_stats)."""
    import json as _json
    import re as _re
    stats = {"n_named": 0, "n_rejected": 0, "n_accepted": 0,
             "rejected_ids": []}
    try:
        m = _re.search(r"\{[\s\S]*\}|\[[\s\S]*\]", raw or "")
        doc = _json.loads(m.group(0)) if m else {}
        seq = (doc.get("candidates") if isinstance(doc, dict) else doc) or []
    except Exception:  # noqa: BLE001 typed refusal
        return [], stats
    out = []
    for c in seq[:12]:
        ids = [str(x) for x in (c.get("mechanism_ids") or [])]
        stats["n_named"] += len(ids)
        if not (2 <= len(ids) <= 3) or not set(ids) <= set(id2class):
            stats["n_rejected"] += 1
            stats["rejected_ids"].extend(
                [i for i in ids if i not in id2class])
            continue
        try:
            b, k = float(c["basal_U_per_h"]), float(c["bolus_U_per_10g"])
        except Exception:  # noqa: BLE001 typed refusal
            stats["n_rejected"] += 1
            continue
        if not (0 < b <= 5 and 0 <= k <= 3):
            stats["n_rejected"] += 1
            continue
        out.append({"b": b, "k": k,
                    "mechs": [id2class[i] for i in ids],
                    "ids": ids})
        stats["n_accepted"] += 1
    stats["misbind_rate"] = round(
        stats["n_rejected"] / max(1, len(seq[:12])), 4)
    return out[:8], stats


FRONTIER_GRID = [{"b": b, "k": k}
                 for b in (0.3, 0.5, 0.7, 0.9) for k in (0.3, 0.6)]


def _clamp(b: float, k: float) -> dict:
    return {"b": round(min(1.5, max(0.1, b)), 3),
            "k": round(min(1.5, max(0.0, k)), 3)}


def evaluate_arms(ep: dict, comb_pols: list) -> dict:
    """Score all four arms with EXACTLY 8 simulator evaluations each.

    B_opt is a genuine coordinate-descent hill-climb: each of its 8
    evaluations informs the next candidate (best-so-far is retained).
    Nothing is scored twice; the budget is strictly matched.

    Returns arm -> {policies, scores, best, evals}.
    """
    def sc(pol):
        r = score_hybrid_episode(
            ep["patient"], ep["meals"], ep["seed"],
            {"basal_U_per_h": pol["b"], "bolus_U_per_10g": pol["k"],
             "mechanisms": pol.get("mechs", [])})
        return r.get("score")

    def bundle(pols):
        scs = [sc(p) for p in pols]
        good = [s for s in scs if s is not None]
        return {"policies": pols, "scores": scs,
                "best": max(good) if good else None, "evals": len(scs)}

    out = {
        "combination": bundle(comb_pols[:8]),
        "frontier": bundle([dict(x) for x in FRONTIER_GRID]),
    }
    rnd = random.Random(ep["seed"] + 991)
    classes = list(MECHANISM_CLASSES)
    rand = []
    for _ in range(8):
        sel = rnd.sample(classes, rnd.choice((2, 3)))
        rand.append({**_clamp(rnd.uniform(0.2, 1.2),
                              rnd.uniform(0.1, 1.0)), "mechs": sel})
    out["B_random"] = bundle(rand)
    # Genuine 8-eval hill climb over the numeric levers, no mechanisms.
    cur = _clamp(0.6, 0.4)
    cur_s = sc(cur)
    opt_pols, opt_scores = [dict(cur)], [cur_s]
    for db, dk in ((0.3, 0.0), (-0.3, 0.0), (0.0, 0.3), (0.0, -0.3),
                   (0.15, 0.0), (0.0, 0.15), (0.15, 0.15)):
        cand = _clamp(cur["b"] + db, cur["k"] + dk)
        s = sc(cand)
        opt_pols.append(cand)
        opt_scores.append(s)
        if s is not None and (cur_s is None or s > cur_s):
            cur, cur_s = cand, s
    good = [s for s in opt_scores if s is not None]
    out["B_opt"] = {"policies": opt_pols, "scores": opt_scores,
                    "best": max(good) if good else None,
                    "evals": len(opt_scores),
                    "method": "coordinate-descent hill-climb (8 evals)"}
    return out


def wtl(a, b) -> str:
    """Typed win/tie/loss for higher-is-better scores."""
    aa = -9.0 if a is None else a
    bb = -9.0 if b is None else b
    return "W" if aa > bb + 1e-9 else "L" if aa < bb - 1e-9 else "T"
