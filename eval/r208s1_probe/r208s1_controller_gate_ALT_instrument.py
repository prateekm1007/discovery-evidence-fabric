#!/usr/bin/env python3
"""r208s1_controller_gate.py — owner R208 D2: the controller-space
gate (fires only if the D1 matched gate measures <17/24).

BASIS (the auditor's AM53): the 2-parameter (basal, bolus) policy is
trivially grid-optimizable — best-of-N finds the optimum regardless
of prompting, so it cannot discriminate invention capability. The
prereg names a stage-2 CGM-feedback controller; this gate runs it.

  * BOTH arms return a best-of-8 controller configuration set from
    ONE generator call each (same seat, same schema, same facts) —
    compute-matched, as in D1;
  * candidate space (the prereg's stage-2 controller): basal rate,
    meal-bolus ratio, bolus lead time, CGM-feedback gains (kp, ki,
    kd), prediction horizon (ph_min), feedback target — evaluated on
    the SIGN-FIXED evaluator (discovery_fabric/engine/
    simglucose_evaluator.py, feedback_basal + ph_min; battery
    tests/test_r208s1_controller_art19.py 8/8);
  * 8 simulator evals per arm per episode (16 total) — matched;
  * win = diverse_best > plain_best (strict; ties are not wins);
  * NO fallback: the LLM generates every candidate (owner clause c);
  * byte-resume per item; no re-roll of committed generations.

ACCEPT (owner D2): >=17/24 diverse wins over matched plain best-of-8
on the controller space. KILL: record the measured ceiling — the
recipe adds no invention value on this domain.

Usage: python3 scripts/r208s1_controller_gate.py [start] [end]
Writes eval/r208s1_controller_gate/item_{episode_id}.json + SUMMARY
"""
from __future__ import annotations

import hashlib
import json
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import env_keys  # noqa: E402
from r208s1_matched_gate import SEAT, generate  # noqa: E402
from discovery_fabric.engine.simglucose_evaluator import (  # noqa: E402
    PolicyRefused, clinical_context, parse_policy_set, run_episode,
)

DEV = REPO / "eval" / "r204_medical_device_dev_set.json"
DEV_SHA = ("f3026e93dc4e5da3f28a281330c0a84293a1fdbccb637a5876330d26"
           "719b5855")
OUT = REPO / "eval" / "r208s1_controller_gate"
N_SET = 8

FACTS = """{context}
PATIENT: {patient}
MEALS (hour, grams): {meals}
SENSOR: Dexcom CGM every 3 min (noisy); PUMP: Insulet; HORIZON: 24 h
SCORE (maximize): time-in-range(70-180 mg/dL) - 0.5*hypo(<70) - 0.25*hyper(>180) - 2.0*severe_hypo(<54)
This is a SIMULATED patient in a validated open-source simulator (simglucose, UVA/Padova) — no real patient is involved."""

SCHEMA = """Answer with ONLY JSON: {\"policies\": [{\"basal_u_h\": n, \"bolus_u_per_10g\": n, \"bolus_lead_min\": n, \"kp\": n, \"ki\": n, \"kd\": n, \"ph_min\": n, \"target_cgm\": n}, ...]} with EXACTLY 8 entries.
Levers (all optional except the first two): basal_u_h 0.1-3.0 U/h; bolus_u_per_10g 0-2.0 U/10g; bolus_lead_min -30..30 (bolus given before the meal); kp 0-0.05 (proportional CGM-feedback gain on basal); ki 0-0.001 (integral); kd 0-0.5 (derivative); ph_min 0-45 (prediction horizon: responds to predicted glucose); target_cgm 100-140 (feedback setpoint). Zeroes disable a lever."""

DIVERSE_PROMPT = (
    "You are designing a CLOSED-LOOP insulin controller (basal + "
    "meal boluses + CGM feedback) for a type-1 diabetes patient over a "
    "24 h day. Propose EIGHT DIVERSE controller configurations as a "
    "JSON list — deliberately spread across the design space: some "
    "open-loop basal-bolus only, some with strong CGM feedback, vary "
    "the prediction horizon, the bolus lead, the feedback target. "
    "Cover conservative and aggressive corners; both under- and "
    "over-dosing fail (hypoglycaemia is penalised hardest).\n\n"
)

PLAIN_PROMPT = (
    "Design insulin dosing controller configurations (basal + meal "
    "boluses + optional CGM feedback) for this patient over a 24 h "
    "day, as a JSON list.\n\n"
)


def parse_set(raw: str) -> list:
    """LLM text -> policy list (engine parse_policy_set: typed
    per-candidate skips, NO fallback, NO padding)."""
    import re
    m = re.search(r"\{[\s\S]*\}|\[[\s\S]*\]", raw or "")
    if not m:
        raise ValueError("PARSE_FAILURE: no JSON in draw")
    doc = json.loads(m.group(0))
    return parse_policy_set(doc, limit=N_SET)


def arm_eval(cands: list, ep: dict) -> dict:
    scored = []
    for pol in cands:
        try:
            res = run_episode(pol, ep)
            scored.append({"policy": pol, "score": res["objective"],
                           "tir": res["tir"], "hypo": res["hypo"]})
        except PolicyRefused as e:
            scored.append({"policy": pol, "score": None,
                           "refused": str(e)[:100]})
    ok = [x["score"] for x in scored if x["score"] is not None]
    return {"n_candidates": len(scored), "n_scored_ok": len(ok),
            "best": max(ok) if ok else None,
            "best_policy": max(
                (x for x in scored if x["score"] is not None),
                key=lambda x: x["score"])["policy"] if ok else None,
            "candidates": scored}


def run_one(ep: dict, keys: dict) -> dict:
    eid = ep["episode_id"]
    f = OUT / f"item_{eid}.json"
    if f.exists():
        cur = json.loads(f.read_text(encoding="utf-8"))
        if cur.get("state") == "DONE":
            return cur
    t0 = time.time()
    rec = {"episode_id": eid, "patient": ep["patient"],
           "scenario": ep.get("scenario", ""), "seed": ep["seed"],
           "seat": SEAT["name"],
           "calls": {"generator": 0, "sim_evals": 0},
           "state": "PENDING"}
    ctx = clinical_context(ep["patient"])
    facts = FACTS.format(context=ctx, patient=ep["patient"],
                         meals=ep["meals"])
    arms = {}
    for arm, tmpl in (("diverse", DIVERSE_PROMPT),
                      ("plain", PLAIN_PROMPT)):
        prompt = tmpl + facts + "\n\n" + SCHEMA
        try:
            raw = generate(prompt, keys, f"{eid} {arm}")
            rec["calls"]["generator"] += 1
        except Exception as e:  # noqa: BLE001 typed
            arms[arm] = {"state": "GEN_FAILURE",
                         "error": f"{type(e).__name__}: {str(e)[:90]}"}
            continue
        try:
            cands = parse_set(raw)
        except (ValueError, PolicyRefused) as e:
            arms[arm] = {"state": "PARSE_FAILURE", "error": str(e)[:120],
                         "raw_head": raw[:160]}
            continue
        if not cands:
            arms[arm] = {"state": "EMPTY_SET",
                         "error": "0 valid configurations in the draw"}
            continue
        ev = arm_eval(cands, ep)
        rec["calls"]["sim_evals"] += ev["n_candidates"]
        ev["state"] = "OK"
        ev["raw_head"] = raw[:160]
        arms[arm] = ev

    div, pln = arms.get("diverse", {}), arms.get("plain", {})
    rec["diverse"], rec["plain"] = div, pln
    if div.get("best") is not None and pln.get("best") is not None:
        rec["verdict"] = ("WIN" if div["best"] > pln["best"]
                          else "LOSS" if div["best"] < pln["best"]
                          else "TIE")
        rec["state"] = "DONE"
    else:
        rec["verdict"] = "INCOMPLETE"
        rec["state"] = "ARM_FAILURE"
    rec["nan_candidate_scores"] = sum(
        1 for a in (div, pln)
        for x in (a.get("candidates") or [])
        if x.get("score") is None)
    rec["wall_s"] = round(time.time() - t0, 1)
    f.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n",
                 encoding="utf-8")
    return rec


def summarize() -> dict:
    recs = [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(OUT.glob("item_*.json"))]
    n = len(recs)
    wins = sum(1 for r in recs if r.get("verdict") == "WIN")
    losses = sum(1 for r in recs if r.get("verdict") == "LOSS")
    ties = sum(1 for r in recs if r.get("verdict") == "TIE")
    done = [r for r in recs if r.get("verdict") in
            ("WIN", "LOSS", "TIE")]
    walls = [r["wall_s"] for r in recs]
    calls = [r["calls"]["generator"] for r in recs]
    nans = sum(r.get("nan_candidate_scores", 0) for r in recs)
    s = {
        "record": "R208S1_CONTROLLER_GATE_SUMMARY/1.0.0",
        "claim": "c-0327",
        "instrument": ("controller space (basal/bolus/lead/kp/ki/kd/"
                       "ph_min/target), BOTH arms best-of-8 from one "
                       "call each (same seat, same schema), 8 sim "
                       "evals per arm, sign-fixed evaluator, NO "
                       "fallback"),
        "dev_sha256": DEV_SHA,
        "n_episodes": n, "wins": wins, "losses": losses, "ties": ties,
        "incomplete": n - len(done),
        "completion_rate": round(len(done) / n, 3) if n else None,
        "median_wall_s": round(statistics.median(walls), 1)
        if walls else None,
        "max_gen_calls_per_episode": max(calls) if calls else None,
        "nan_candidate_scores": nans,
        "accept_condition": {
            "wins_ge_17_of_24": wins >= 17 and n == 24,
            "completion_ge_90pct": (len(done) / n >= 0.9) if n
            else False,
            "zero_nan_scores": nans == 0,
            "median_wall_le_120s": (statistics.median(walls) <= 120.0)
            if walls else False,
            "calls_le_12": (max(calls) <= 12) if calls else False,
        },
        "verdict": None,
    }
    ok = all(s["accept_condition"].values())
    s["verdict"] = (
        "ACCEPT — controller-space gate-4 pass (>=17/24 diverse wins "
        "over matched plain best-of-8)" if ok else
        f"NOT ACCEPTED on {n}/24 — the recipe adds no invention value "
        "on this domain; the measured ceiling is recorded (owner "
        "decides corpus/domain)" if n == 24 else f"PARTIAL ({n}/24)")
    (OUT / "SUMMARY.json").write_text(
        json.dumps(s, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return s


def main() -> int:
    OUT.mkdir(exist_ok=True, parents=True)
    got = hashlib.sha256(DEV.read_bytes()).hexdigest()
    if got != DEV_SHA:
        raise SystemExit(f"typed HALT: DEV SHA mismatch {got}")
    eps = json.loads(DEV.read_text(encoding="utf-8"))["episodes"]
    lo = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    hi = int(sys.argv[2]) if len(sys.argv) > 2 else len(eps)
    keys = env_keys()
    for ep in eps[lo:hi]:
        r = run_one(ep, keys)
        dv = r.get("diverse", {}).get("best")
        pl = r.get("plain", {}).get("best")
        print(f"{r['episode_id']}: {r['verdict']} "
              f"(div {dv} vs plain {pl})", flush=True)
    print(json.dumps(summarize(), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
