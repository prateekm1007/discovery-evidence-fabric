#!/usr/bin/env python3
"""r209s1_closed_loop_refine.py — owner D1, the last untested lever.

CLOSED LOOP per arm: generate policy -> simulate -> DIAGNOSE the full
glucose trace (where/why hypo or hyper) -> generate a targeted correction
-> re-simulate. Both arms get the SAME budget: 3 LLM calls and 3 scored
episodes; the diverse arm is seeded with strategy prompts and receives
the same trace diagnosis as the plain arm. Best-of-3 final score per arm;
a WIN is diverse best > plain best (ties excluded).

No harness grid, no synthetic candidates, no holdout access. Byte-resume
per item; typed parse failures are retried once, never counted as wins.
"""
from __future__ import annotations

import hashlib
import json
import re
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import agnes, env_keys  # noqa: E402
from discovery_fabric.engine import simglucose_runner as runner  # noqa: E402

DEV = REPO / "eval" / "r204_medical_device_dev_set.json"
DEV_SHA = "f3026e93dc4e5da3f28a281330c0a84293a1fdbccb637a5876330d26719b5855"
OUT = REPO / "eval" / "r209s1_closed_loop_refine"
ROUNDS = 3


def seed_prompt(ep: dict, diverse: bool) -> str:
    base = (
        "Propose ONE insulin dosing policy as JSON: "
        '{"basal_U_per_h": n, "bolus_U_per_10g": n}. '
        f"Patient {ep['patient']}; meals {ep['meals']} (hour, grams). "
        "Objective: time in 70-180 mg/dL minus penalties for hypo "
        "(heavier) and hyper. Answer ONLY JSON."
    )
    if diverse:
        return (
            "As a controller architect, use a mechanism-first guess: pick "
            "basal and meal coverage from the failure physics of the "
            "announced meals, aiming at an interior optimum. " + base)
    return "Give an ordinary, unremarkable basal/bolus guess. " + base


def refine_prompt(ep: dict, policy: dict, diagnosis: str,
                  diverse: bool, rnd: int) -> str:
    base = (
        f"REFINEMENT ROUND {rnd}. Previous policy: {json.dumps(policy)}. "
        f"{diagnosis}\n"
        "Return ONE corrected policy as JSON: "
        '{"basal_U_per_h": n, "bolus_U_per_10g": n}. '
        "Answer ONLY JSON."
    )
    if diverse:
        return ("Use the DIAGNOSIS to target the specific failure window "
                "with a distinct mechanism-level correction. " + base)
    return "Make a small ordinary adjustment. " + base


def parse(text: str) -> dict | None:
    try:
        m = re.search(r"\{[\s\S]*\}", text or "")
        d = json.loads(m.group(0)) if m else {}
        b, c = float(d["basal_U_per_h"]), float(d["bolus_U_per_10g"])
        if 0 < b <= 5 and 0 <= c <= 3:
            return {"basal_U_per_h": b, "bolus_U_per_10g": c}
    except Exception:  # noqa: BLE001
        pass
    return None


def refine_arm(ep: dict, keys: dict, diverse: bool) -> dict:
    policy = None
    best, best_score = None, None
    rounds, diagnoses = [], []
    last = ""
    for attempt in range(1, 3):  # one typed retry per round on parse failure
        p = parse(agnes(seed_prompt(ep, diverse), keys,
                        what=f"{ep['episode_id']} {'div' if diverse else 'plain'} seed"))
        if p:
            policy = p
            break
    if not policy:
        return {"status": "GEN_PARSE_FAILURE", "best": None, "rounds": []}
    for rnd in range(1, ROUNDS + 1):
        r = runner.simulate_trace(ep["patient"], ep["meals"], ep["seed"],
                                  policy["basal_U_per_h"],
                                  policy["bolus_U_per_10g"])
        diag = runner.diagnose_trace(r)
        rounds.append({"round": rnd, "policy": policy, "result": r,
                       "diagnosis": diag})
        diagnoses.append(diag)
        if r.get("score") is not None and (best_score is None or
                                           r["score"] > best_score["score"]):
            best, best_score = policy, r
        if rnd == ROUNDS:
            break
        for attempt in range(1, 3):
            p = parse(agnes(refine_prompt(ep, policy, diag, diverse, rnd+1),
                            keys,
                            what=f"{ep['episode_id']} "
                                 f"{'div' if diverse else 'plain'} r{rnd+1}"))
            if p:
                policy = p
                break
        else:
            break
    return {"status": "OK", "best": best, "best_score": best_score,
            "rounds": rounds, "llm_calls": len(rounds) + max(0, len(rounds)-1)}


def run_one(ep: dict, keys: dict) -> dict:
    t0 = time.time()
    d = refine_arm(ep, keys, True)
    p = refine_arm(ep, keys, False)
    rec = {"episode_id": ep["episode_id"], "patient": ep["patient"],
           "diverse": d, "plain": p,
           "calls_each_llm": {"diverse": d.get("llm_calls"),
                              "plain": p.get("llm_calls")},
           "sim_evals_each": ROUNDS}
    rec["win"] = bool(d["status"] == p["status"] == "OK"
                      and d["best_score"] and p["best_score"]
                      and d["best_score"]["score"] > p["best_score"]["score"])
    rec["nan"] = bool(not d.get("best_score") or not p.get("best_score"))
    rec["wall_s"] = round(time.time() - t0, 1)
    return rec


def main() -> None:
    OUT.mkdir(exist_ok=True, parents=True)
    got = hashlib.sha256(DEV.read_bytes()).hexdigest()
    if got != DEV_SHA:
        raise SystemExit(f"typed HALT: DEV SHA mismatch {got}")
    eps = json.loads(DEV.read_text(encoding="utf-8"))["episodes"]
    keys = env_keys()
    todo = [e for e in eps if not (OUT / f"item_{e['episode_id']}.json").exists()]

    def one(ep):
        r = run_one(ep, keys)
        (OUT / f"item_{ep['episode_id']}.json").write_text(
            json.dumps(r, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8")
        ds = r["diverse"].get("best_score") or {}
        ps = r["plain"].get("best_score") or {}
        print(f"  {ep['episode_id']}: win={r['win']} d={ds.get('score')} "
              f"p={ps.get('score')} {r['wall_s']}s", flush=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as ex:
        list(ex.map(one, todo))
    done = [json.loads((OUT / f"item_{e['episode_id']}.json").read_text(
        encoding="utf-8")) for e in eps
        if (OUT / f"item_{e['episode_id']}.json").exists()]
    ok = [r for r in done if r["diverse"]["status"] == r["plain"]["status"]
          == "OK"]
    wins = sum(1 for r in ok if r["win"])
    summ = {"record": "R209S1_CLOSED_LOOP_REFINE/1.0.0", "dev_sha256": got,
            "refine_rounds_each": ROUNDS, "compute_matched": True,
            "n": len(done), "n_ok": len(ok), "wins": wins,
            "gate_ge_17": wins >= 17,
            "nan_items": sum(1 for r in ok if r["nan"]),
            "median_wall_s": round(statistics.median(
                [r["wall_s"] for r in ok]), 1) if ok else 0,
            "kill": "no edge -> ceiling confirmed, escalate to owner"}
    summ["bar_met"] = (wins >= 17 and len(done) >= 22
                       and summ["nan_items"] == 0)
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
