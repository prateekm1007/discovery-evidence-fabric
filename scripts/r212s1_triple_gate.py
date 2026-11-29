#!/usr/bin/env python3
"""r212s1_triple_gate.py — owner D3: full matched-budget comparison.

Arms (identical budget: 1 LLM call for the LLM arm, 8 candidates,
8 simulator evaluations EVERY arm):
  COMBINATION - LLM proposes 8 hybrids of 2-3 executable CONTROL mechanisms
                (real patent ids) + numeric basal/bolus.
  FRONTIER    - the pre-declared 8-point fixed controller grid, no mechanisms.
  B_random    - 8 seeded random mechanism combinations, random numeric levers.
  B_opt       - 8-eval coordinate-descent hill-climb, no mechanisms, no LLM.
Physics: score_hybrid_episode (mechanisms ACTUALLY change delivered insulin;
wiring test in engine/control_mechanisms.py). Primary metric: the preregistered
objective (higher better), frontier strictly positive and <1.0 on all 24 hard
episodes. Mis-bind rate is reported, never silently dropped.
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

from r186s1_ablation_run import agnes, env_keys  # noqa: E402
from discovery_fabric.engine import control_mechanisms as cm  # noqa: E402

HARD = REPO / "eval" / "r212s1_hard_dev" / "hard_dev.json"
PATENTS = REPO / "eval" / "r212s1_control_patents" / "control_patents.json"
OUT = REPO / "eval" / "r212s1_triple_gate"
OUT.mkdir(exist_ok=True, parents=True)


def mechanism_pool() -> dict:
    doc = json.loads(PATENTS.read_text(encoding="utf-8"))
    pool = {c: [] for c in cm.MECHANISM_CLASSES}
    for p in doc["patents"]:
        c = cm.classify_patent(p["title"], p["snippet"])
        if c in pool:
            pool[c].append(p["publication_number"])
    return pool


def prompt(ep, pool) -> str:
    classes = "\n".join(
        f"- {c}: example patents {', '.join(v[:3]) or 'NONE'}"
        for c, v in pool.items())
    return (
        "Propose exactly 8 HYBRID insulin controllers. Each combines 2-3 "
        "CONTROL mechanism classes below, cites the patent publication "
        "numbers, and gives numeric basal_U_per_h and bolus_U_per_10g. "
        "These hard episodes carry very large meals: prefer mechanisms "
        "that prevent hyperglycaemia without causing hypoglycaemia.\n\n"
        f"PATIENT: {ep['patient']}\nMEALS: {ep['meals']}\n\n"
        f"MECHANISM CLASSES (with real patent ids):\n{classes}\n\n"
        'Answer ONLY JSON: {"candidates": [{"mechanism_ids": ["US...",'
        '"US..."], "basal_U_per_h": n, "bolus_U_per_10g": n}, ...]}'
    )


def run_one(ep, pool, keys) -> dict:
    t0 = time.time()
    id2class = {p: c for c, v in pool.items() for p in v}
    raw = agnes(prompt(ep, pool), keys, what=f"{ep['episode_id']} hybrid")
    comb_pols, misbind = cm.parse_hybrid_candidates(raw, id2class)
    arms = cm.evaluate_arms(ep, comb_pols)
    best = {k: v["best"] for k, v in arms.items()}
    wtl = {f"comb_vs_{k}": cm.wtl(best["combination"], v)
           for k, v in best.items() if k != "combination"}
    return {
        "episode_id": ep["episode_id"], "patient": ep["patient"],
        "meals": ep["meals"], "seed": ep["seed"],
        "frontier_preregistered": ep.get("frontier_grid_score"),
        "n_candidates": {k: len(v["policies"]) for k, v in arms.items()},
        "sim_evals_each": {k: v["evals"] for k, v in arms.items()},
        "calls_each_llm": {"combination": 1, "frontier": 0,
                           "B_random": 0, "B_opt": 0},
        "B_opt_method": arms["B_opt"].get("method"),
        "misbind": misbind, "best": best, "wtl": wtl,
        "raw_llm_head": (raw or "")[:700],
        "wall_s": round(time.time() - t0, 1),
        "nan": any(v is None for v in best.values()),
    }


def main() -> None:
    hard = json.loads(HARD.read_text(encoding="utf-8"))
    if not hard.get("pre_registration_met"):
        raise SystemExit("typed HALT: hard DEV pre-registration not met")
    pool = mechanism_pool()
    keys = env_keys()
    for ep in hard["episodes"]:
        f = OUT / f"item_{ep['episode_id']}.json"
        if not f.exists():
            r = run_one(ep, pool, keys)
            f.write_text(json.dumps(r, indent=1, ensure_ascii=False) + "\n",
                         encoding="utf-8")
            print(f"  {ep['episode_id']}: {r['wtl']} "
                  f"misbind={r['misbind']['misbind_rate']} {r['wall_s']}s",
                  flush=True)
    done = [json.loads((OUT / f"item_{e['episode_id']}.json").read_text(
        encoding="utf-8")) for e in hard["episodes"]
        if (OUT / f"item_{e['episode_id']}.json").exists()]
    table = {}
    for k in ("frontier", "B_random", "B_opt"):
        vals = [r["wtl"][f"comb_vs_{k}"] for r in done]
        table[k] = {"W": vals.count("W"), "T": vals.count("T"),
                    "L": vals.count("L")}
    diffs = [r["best"]["combination"] - r["best"]["frontier"]
             for r in done if r["best"]["combination"] is not None
             and r["best"]["frontier"] is not None]
    rel = [d / r["best"]["frontier"] for d, r in zip(diffs, done)
           if r["best"]["frontier"] and r["best"]["frontier"] > 0]
    summ = {
        "record": "R212S1_TRIPLE_GATE/1.0.0",
        "n": len(done),
        "table": table,
        "mean_gain_over_frontier": round(statistics.mean(diffs), 4)
        if diffs else None,
        "mean_relative_gain": round(statistics.mean(rel), 4) if rel else None,
        "nan_items": sum(1 for r in done if r["nan"]),
        "median_wall_s": round(statistics.median(
            [r["wall_s"] for r in done]), 1),
        "misbind_mean": round(statistics.mean(
            [r["misbind"]["misbind_rate"] for r in done]), 4),
        "bar": ">=17/24 wins vs frontier AND no loss to B_random/B_opt "
               "AND >=30% mean relative gain; 0 NaN",
    }
    summ["bar_met"] = (table["frontier"]["W"] >= 17
                       and table["B_random"]["L"] == 0
                       and table["B_opt"]["L"] == 0
                       and summ["nan_items"] == 0
                       and bool(rel and statistics.mean(rel) >= 0.30))
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
