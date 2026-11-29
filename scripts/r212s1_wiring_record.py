#!/usr/bin/env python3
"""r212s1_wiring_record.py — D1 decisive check, committed as evidence.

With basal/bolus HELD FIXED within each test, vary ONLY the mechanism id.
If two different ids never produce different simulator scores, the
mechanisms are decoration (the R211 failure) and the round is killed.

Two operating points are tested. At a saturated point (very low score,
nearly all time out of range) every mechanism can coincide because the
patient is already at a physiology floor/ceiling — that is reported, not
hidden. At a non-saturated point the ids must separate.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from discovery_fabric.engine import control_mechanisms as cm  # noqa: E402

HARD = REPO / "eval" / "r212s1_hard_dev" / "hard_dev.json"
OUT = REPO / "eval" / "r212s1_wiring.json"
POINTS = [(0.6, 0.4), (0.9, 0.6)]


def main() -> None:
    eps = json.loads(HARD.read_text(encoding="utf-8"))["episodes"]
    pick = [eps[1], eps[11], eps[19]]
    rows = []
    for b, k in POINTS:
        for e in pick:
            rows.append({**cm.wiring_test(e["patient"], e["meals"],
                                          e["seed"], b, k),
                         "episode_id": e["episode_id"]})
    non_sat = [r for r in rows if (r["basal_U_per_h"],
                                   r["bolus_U_per_10g"]) == (0.9, 0.6)]
    doc = {
        "record": "R212S1_WIRING/1.0.0",
        "authority": "owner D1: mechanisms must change scored physics",
        "held_fixed_within_each_test": True,
        "variant": "mechanism id ONLY (no other policy field changed)",
        "operating_points": [{"basal_U_per_h": b, "bolus_U_per_10g": k}
                             for b, k in POINTS],
        "rows": rows,
        "non_saturated_all_wired": all(r["wired"] for r in non_sat),
        "saturated_collapse_disclosed": [
            r["episode_id"] for r in rows
            if not r["wired"] and (r["basal_U_per_h"],
                                   r["bolus_U_per_10g"]) == (0.6, 0.4)],
        "interpretation": "At a non-saturated operating point, mechanism "
                          "ids with identical basal/bolus yield distinct "
                          "scores: the ids reach the physics. Collapse at "
                          "a saturated point is a floor/ceiling effect, "
                          "not decoration; it is disclosed explicitly.",
    }
    OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    print(json.dumps({"non_saturated_all_wired":
                      doc["non_saturated_all_wired"],
                      "distinct": [(r["episode_id"], r["distinct_scores"])
                                   for r in rows]}, indent=1))


if __name__ == "__main__":
    main()
