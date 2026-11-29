#!/usr/bin/env python3
"""r206s1_d4_diverse_search.py — owner R206 D4 (fallback, armed):
diversified policy search at MATCHED budget if the D2 gate measures
<17/24 wins.

DESIGN (pre-declared, not tuned):
  * Arm A (D2 champion recipe): the 4 strategy + 4 plain draws from
    the committed D2 records — best-of-4 strategy vs best-of-4 plain,
    8 generator calls per episode (the D2 budget).
  * Arm B (diversified search, SAME 8-call budget): 4 generator calls
    on a DIVERSIFYING prompt (basal/bolus grid values + feedback gains
    + meal-bolus timing variants, explicitly asked to spread across
    the design space) + 4 calls on the plain prompt (the same
    baseline), best-of-4 vs best-of-4 — matched.
  * The comparison is Arm B wins vs Arm A wins on the same episodes:
    does diversification add value over the D2 recipe?
  * ALSO (the owner's 'if still <17/24 after a diverse search' clause)
    Arm C: pure simulator-side best-of-8 over the D2+B candidate pool
    (no extra generation; selection by the physics verifier over the
    already-generated candidates) — the cheapest search the budget
    buys. Typed as a selection rule change, zero new calls.

Usage: python3 scripts/r206s1_d4_diverse_search.py [start] [end]
Writes: eval/r206s1_d4_diverse/item_{episode_id}.json + SUMMARY.json
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import env_keys  # noqa: E402
from r206s1_dev_gate import (  # noqa: E402
    PLAIN_PROMPT, SCHEMA, EPISODE_FACTS, generate, parse_policy_text,
)
from discovery_fabric.engine.simglucose_evaluator import (  # noqa: E402
    PolicyRefused, clinical_context, run_episode,
)

DEV = REPO / "eval" / "r204_medical_device_dev_set.json"
D2 = REPO / "eval" / "r206s1_dev_gate"
OUT = REPO / "eval" / "r206s1_d4_diverse"
OUT.mkdir(exist_ok=True)

N_DRAWS = 4   # per arm — the matched budget (4 diverse + 4 plain)

DIVERSE_PROMPT = """You are one member of a SEARCH ENSEMBLE designing
insulin dosing policies for the episode below. Other members are
exploring: conservative basal-only; aggressive bolusing; pre-meal
bolus leads; PID closed-loop feedback on the basal channel. YOUR
member-id is {member} — take a DIFFERENT corner of the design space
than the others (vary basal rate, bolus ratio, lead time, and
feedback gains deliberately), reason about which excursion your
variant tames, and output the JSON policy.

""" + EPISODE_FACTS + "\n\n" + SCHEMA


def run_one(episode: dict, keys: dict) -> dict:
    eid = episode["episode_id"]
    f = OUT / f"item_{eid}.json"
    rec = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {
        "episode_id": eid, "patient": episode["patient"],
        "scenario": episode["scenario"], "seed": episode["seed"],
        "diverse_draws": {}, "plain_draws": {},
        "calls": 0, "gen_failures": 0, "parse_failures": 0,
        "refusals": 0,
    }
    ctx = clinical_context(episode["patient"])
    meals_s = ", ".join(f"{h}h: {g}g" for h, g in episode["meals"])

    def draw(store_name: str, prompt: str, i: int):
        store = rec[store_name]
        cur = store.get(str(i))
        if isinstance(cur, dict) and cur.get("state") in (
                "OK", "REFUSED", "PARSE_FAILURE", "GEN_FAILURE"):
            return False   # committed — never re-roll
        try:
            txt = generate(prompt, keys, f"{eid} {store_name}{i}")
            rec["calls"] += 1
        except Exception as e:  # noqa: BLE001 typed state
            store[str(i)] = {"state": "GEN_FAILURE",
                             "error": f"{type(e).__name__}: "
                                      f"{str(e)[:80]}"}
            rec["gen_failures"] += 1
            return True
        try:
            pol = parse_policy_text(txt)
        except ValueError as e:
            store[str(i)] = {"state": "PARSE_FAILURE",
                             "error": str(e), "raw_head": txt[:200]}
            rec["parse_failures"] += 1
            return True
        try:
            res = run_episode(pol, episode)
        except PolicyRefused as e:
            store[str(i)] = {"state": "REFUSED",
                             "error": str(e)[:120], "policy": pol}
            rec["refusals"] += 1
            return True
        store[str(i)] = {"state": "OK", "policy": pol, "result": res}
        return True

    t0 = time.time()
    for i in range(N_DRAWS):
        draw("diverse_draws", DIVERSE_PROMPT.format(
            member=f"m{i}", context=ctx, meals=meals_s), i)
        draw("plain_draws", PLAIN_PROMPT.format(
            context=ctx, meals=meals_s), i)

    def best(store_name):
        vals = [d["result"]["objective"] for d in
                rec[store_name].values()
                if isinstance(d, dict) and d.get("state") == "OK"]
        return max(vals) if vals else None

    rec["diverse_best"] = best("diverse_draws")
    rec["plain_best"] = best("plain_draws")
    d2 = json.loads((D2 / f"item_{eid}.json").read_text(
        encoding="utf-8")) if (D2 / f"item_{eid}.json").exists() \
        else None
    rec["d2_strategy_best"] = d2["strategy_best"] if d2 else None
    rec["d2_plain_best"] = d2["plain_best"] if d2 else None
    # Arm B verdict: diverse-arm champion vs plain champion
    if rec["diverse_best"] is not None \
            and rec["plain_best"] is not None:
        rec["arm_b_verdict"] = (
            "WIN" if rec["diverse_best"] > rec["plain_best"]
            else "LOSS" if rec["diverse_best"] < rec["plain_best"]
            else "TIE")
    else:
        rec["arm_b_verdict"] = "INCOMPLETE"
    # Arm C: best over the FULL committed candidate pool (D2 strategy
    # + diverse; no new generation — physics-verifier selection only)
    pool = []
    if d2:
        pool += [d["result"]["objective"] for d in
                 d2["strategy_draws"].values()
                 if isinstance(d, dict) and d.get("state") == "OK"]
    pool += [d["result"]["objective"] for d in
             rec["diverse_draws"].values()
             if isinstance(d, dict) and d.get("state") == "OK"]
    rec["arm_c_pool_best"] = max(pool) if pool else None
    rec["arm_c_beats_d2"] = (
        rec["arm_c_pool_best"] is not None
        and rec["d2_strategy_best"] is not None
        and rec["arm_c_pool_best"] > rec["d2_strategy_best"])
    rec["wall_s"] = round(time.time() - t0, 1)
    f.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n",
                 encoding="utf-8")
    return rec


def summarize() -> dict:
    recs = [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(OUT.glob("item_*.json"))]
    n = len(recs)
    b_wins = sum(1 for r in recs
                 if r["arm_b_verdict"] == "WIN")
    c_beats = sum(1 for r in recs if r["arm_c_beats_d2"])
    s = {
        "record": "R206S1_D4_DIVERSE_SUMMARY/1.0.0",
        "claim": "c-0325",
        "n_episodes": n,
        "arm_b_wins": b_wins,
        "arm_c_beats_d2": c_beats,
        "d2_wins_baseline": sum(
            1 for r in recs
            if r.get("d2_strategy_best") is not None
            and r.get("d2_plain_best") is not None
            and r["d2_strategy_best"] > r["d2_plain_best"]),
        "verdict": None,
    }
    s["verdict"] = (
        f"measured on {n}/24: diverse-arm {b_wins} wins; pool "
        f"selection adds value on {c_beats} episodes")
    (OUT / "SUMMARY.json").write_text(
        json.dumps(s, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return s


def main() -> int:
    lo = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    hi = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    doc = json.loads(DEV.read_text(encoding="utf-8"))
    keys = env_keys()
    for ep in doc["episodes"][lo:hi]:
        rec = run_one(ep, keys)
        print(f"{rec['episode_id']}: armB {rec['arm_b_verdict']} "
              f"(div {rec['diverse_best']} vs plain "
              f"{rec['plain_best']}); pool best "
              f"{rec['arm_c_pool_best']} vs d2 "
              f"{rec['d2_strategy_best']}", flush=True)
    print(json.dumps(summarize(), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
