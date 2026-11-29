#!/usr/bin/env python3
"""r212s1_hard_dev.py — D2: author HARD DEV episodes with frontier headroom.

The r204 episodes are saturated (frontier TIR=1.0), so no recipe can show a
30% gain. Hard episodes use high-carb loads, four meals, adult+adolescent
patients and a dawn/exercise-like profile. The FRONTIER is a pre-declared
grid of 8 fixed basal/bolus settings (no mechanisms), best-of-8 by the same
simulator. Pre-registration requires frontier score > 0 and < 1.0 on
>=17/24 episodes before any generation run.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from discovery_fabric.engine.control_mechanisms import score_hybrid_episode  # noqa: E402

OUT = REPO / "eval" / "r212s1_hard_dev"
OUT.mkdir(exist_ok=True, parents=True)

PATIENTS = ["adolescent#001", "adolescent#002", "adolescent#003",
            "adolescent#004", "adult#001", "adult#002", "adult#003",
            "adult#004"]
SCENARIOS = [
    [[2, 250], [8, 300], [13, 350]],          # very high-carb day
    [[2, 400], [8, 400], [13, 400]],          # extreme load
    [[2, 300], [7, 350], [12, 300], [18, 250]],  # four extreme meals
]
FRONTIER_GRID = [
    {"basal_U_per_h": b, "bolus_U_per_10g": c}
    for b in (0.3, 0.5, 0.7, 0.9) for c in (0.3, 0.6)
]


def main() -> None:
    episodes = []
    i = 0
    for p in PATIENTS:
        for meals in SCENARIOS:
            i += 1
            episodes.append({
                "episode_id": f"hard-{i:02d}",
                "patient": p, "meals": meals, "seed": 3000 + i,
                "profile": "high-carb / four-meal / early+late",
            })
    rows = []
    for ep in episodes:
        scores = []
        for pol in FRONTIER_GRID:
            r = score_hybrid_episode(ep["patient"], ep["meals"], ep["seed"],
                                     {**pol, "mechanisms": []})
            if r.get("score") is not None:
                scores.append(r["score"])
        frontier = max(scores) if scores else None
        rows.append({**ep, "frontier_grid_score": frontier,
                     "headroom": bool(frontier is not None and
                                      0 < frontier < 1.0)})
        print(f"  {ep['episode_id']}: frontier={frontier} "
              f"headroom={rows[-1]['headroom']}", flush=True)
    n_head = sum(1 for r in rows if r["headroom"])
    doc = {
        "record": "R212S1_HARD_DEV/1.0.0",
        "authority": "owner D2: hard episodes with frontier headroom",
        "primary_metric": "TIR minus hypo/hyper penalties (higher better, strictly positive, <1.0)",
        "frontier_definition": "best of 8 pre-declared fixed basal/bolus settings, no mechanisms, same simulator",
        "n": len(rows), "n_headroom": n_head,
        "pre_registration_met": n_head >= 17,
        "episodes": rows,
    }
    (OUT / "hard_dev.json").write_text(
        json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps({"n": len(rows), "n_headroom": n_head,
                      "pre_registration_met": doc["pre_registration_met"]},
                     indent=1))


if __name__ == "__main__":
    main()
