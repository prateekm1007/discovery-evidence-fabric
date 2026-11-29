#!/usr/bin/env python3
"""r200s1_verify_rescore.py — independent recompute of the D1 re-score
from the committed leg bytes (Art. 19 tally-recompute discipline).

Corrects the unit error in the first SUMMARY.json: decode_rubric scores
are on a 0-2 scale (0=MISS, 1=one component, 2=FULL). The registered
recovery_fraction (eval/r198s1_recovery_rubric.json) is
(FULL + 0.5*PARTIAL)/N on a 0-1 scale. Two registered-scale mappings
are computed (mean-based and majority-based) plus leg composition and
the separation test. Nothing is hand-tuned; both mappings are reported.
"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "eval" / "r200s1_recovery_rescore"

legs = [json.loads(l) for l in
        (OUT / "item_legs.jsonl").read_text().splitlines() if l.strip()]
ctrl = [json.loads(l) for l in
        (OUT / "control_legs.jsonl").read_text().splitlines() if l.strip()]

# ---- leg composition disclosure ----
typed = [r for r in legs if not isinstance(r["score"], float)]
n_legs_total = len(legs)
per_item_n = {}
for r in legs:
    per_item_n.setdefault(r["pair_id"], 0)
    per_item_n[r["pair_id"]] += 1 if isinstance(r["score"], float) else 0
partial_items = {k: v for k, v in per_item_n.items() if 0 < v < 4}
no_leg_items = [k for k, v in per_item_n.items() if v == 0]

def item_scores(pair_id):
    ss = [r["score"] for r in legs
          if r["pair_id"] == pair_id and isinstance(r["score"], float)]
    return ss

def mean_mapping(ss):  # registered scale via mean of 0-2 legs / 2
    return (sum(ss) / len(ss)) / 2 if ss else None

def majority_mapping(ss):  # each leg -> FULL(2)/PARTIAL(1)/MISS(0), majority
    if not ss:
        return None
    full = sum(1 for s in ss if s >= 1.5)
    part = sum(1 for s in ss if 0.5 <= s < 1.5)
    if full > len(ss) / 2:
        return 1.0
    if full + part > len(ss) / 2:
        return 0.5
    return 0.0

def recovery(mapper):
    ev, bl = {}, {}
    for pid in per_item_n:
        ss = item_scores(pid)
        m = mapper(ss)
        if m is None:
            continue
        (ev if pid.endswith("_evidence") else bl)[pid] = m
    evf = sum(ev.values()) / len(ev) if ev else 0
    blf = sum(bl.values()) / len(bl) if bl else 0
    return ev, bl, round(evf, 3), round(blf, 3)

rows = {"record": "R200S1_RECOVERY_RESCORE_VERIFY/1.0.0",
        "corrects": "the first SUMMARY.json scored recovery on the "
                    "0-2 leg scale (0.312) — a unit error vs the "
                    "registered 0-1 fraction; this recompute is the "
                    "authoritative number",
        "leg_composition": {
            "total_legs": n_legs_total,
            "typed_failed_legs": len(typed),
            "typed_failed_detail": [
                {"pair_id": r["pair_id"], "seat": r["seat"],
                 "order": r["order"], "score": r["score"]} for r in typed],
            "items_with_partial_legs": partial_items,
            "items_with_no_valid_leg": no_leg_items,
        }}

for name, mapper in (("mean_scale_half", mean_mapping),
                     ("majority_vote", majority_mapping)):
    ev, bl, evf, blf = recovery(mapper)
    rows[name] = {
        "n_evidence": len(ev), "n_baseline": len(bl),
        "evidence_recovery": evf, "baseline_recovery": blf,
        "separation_strict": evf > blf,
        "gate_evidence_min": 0.30,
        "gate_met": evf >= 0.30 and evf > blf and len(ev) >= 20,
    }

# per-item table under the mean mapping
rows["per_item_mean_half"] = [
    {"item": pid, "mean_half": round(mean_mapping(item_scores(pid)), 3)
     if item_scores(pid) else None}
    for pid in sorted(per_item_n)]

# control gate recompute (already 0-2 scale; AUC is scale-free)
km = [sum(r["score"] for r in ctrl if r["pair_id"] == p["pair_id"]
          and isinstance(r["score"], float)) /
      max(1, sum(1 for r in ctrl if r["pair_id"] == p["pair_id"]
                 and isinstance(r["score"], float)))
      for p in [{"pair_id": r} for r in
                sorted({r["pair_id"] for r in ctrl
                        if r["kind"] == "KNOWN_MATCH"})]]
kx = [sum(r["score"] for r in ctrl if r["pair_id"] == p["pair_id"]
          and isinstance(r["score"], float)) /
      max(1, sum(1 for r in ctrl if r["pair_id"] == p["pair_id"]
                 and isinstance(r["score"], float)))
      for p in [{"pair_id": r} for r in
                sorted({r["pair_id"] for r in ctrl
                        if r["kind"] == "KNOWN_MISS"})]]
auc = sum(1.0 if a > b else 0.5 if a == b else 0.0
          for a in km for b in kx) / (len(km) * len(kx))
rows["control_auc_recomputed"] = round(auc, 3)

(OUT / "VERIFY.json").write_text(
    json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps({k: v for k, v in rows.items()
                  if k not in ("per_item_mean_half",
                               "leg_composition")}, indent=1))
print("partial-leg items:", partial_items)
print("no-leg items:", no_leg_items)
