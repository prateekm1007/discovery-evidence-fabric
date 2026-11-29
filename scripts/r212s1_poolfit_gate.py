#!/usr/bin/env python3
"""r212s1_poolfit_gate.py — owner D2 correction: re-run the SAME matched
triple gate with a hyper-capable mechanism pool.

Nothing about the episodes, the metric, the budgets or the controls changes.
Only the mechanism pool is corrected: the original pool was hypo-safety and
the hard episodes are high-carb hyperglycaemia. Three executable classes
grounded in real committed patents are added (MEAL_ANTICIPATION,
HYPER_CORRECTION, SUPER_BOLUS). The kill rule is explicit: if the LLM's
combinations still cannot beat B_random, the combination engine adds
negative value and no capability credit is claimed.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
import r212s1_triple_gate as g  # noqa: E402
from discovery_fabric.engine import control_mechanisms as cm  # noqa: E402

OUT = REPO / "eval" / "r212s1_poolfit_gate"
OUT.mkdir(exist_ok=True, parents=True)


def main() -> None:
    hard = json.loads(g.HARD.read_text(encoding="utf-8"))
    if not hard.get("pre_registration_met"):
        raise SystemExit("typed HALT: hard DEV pre-registration not met")
    pool = g.mechanism_pool()
    assert all(pool[c] for c in cm.MECHANISM_CLASSES), "typed HALT: empty class"
    keys = g.env_keys()
    for ep in hard["episodes"]:
        f = OUT / f"item_{ep['episode_id']}.json"
        if not f.exists():
            r = g.run_one(ep, pool, keys)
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
             for r in done if None not in (r["best"]["combination"],
                                           r["best"]["frontier"])]
    rel = [d / r["best"]["frontier"] for d, r in zip(diffs, done)
           if r["best"]["frontier"] and r["best"]["frontier"] > 0]
    summ = {
        "record": "R212S1_POOLFIT_GATE/1.0.0",
        "n": len(done), "table": table,
        "mean_absolute_gain_over_frontier": round(statistics.mean(diffs), 4)
        if diffs else None,
        "median_absolute_gain": round(statistics.median(diffs), 4)
        if diffs else None,
        "mean_relative_gain": round(statistics.mean(rel), 4) if rel else None,
        "median_relative_gain": round(statistics.median(rel), 4) if rel else None,
        "nan_items": sum(1 for r in done if r["nan"]),
        "median_wall_s": round(statistics.median(
            [r["wall_s"] for r in done]), 1),
        "misbind_mean": round(statistics.mean(
            [r["misbind"]["misbind_rate"] for r in done]), 4),
        "mechanism_classes": list(cm.MECHANISM_CLASSES),
        "bar": ">=17/24 wins vs frontier AND no loss to B_random/B_opt "
               "AND >=30% mean ABSOLUTE gain; 0 NaN",
    }
    summ["bar_met"] = (table["frontier"]["W"] >= 17
                       and table["B_random"]["L"] == 0
                       and table["B_opt"]["L"] == 0
                       and summ["nan_items"] == 0
                       and bool(diffs and statistics.mean(diffs) >= 0.30))
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
