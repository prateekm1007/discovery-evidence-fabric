#!/usr/bin/env python3
"""r199s1_rediscovery_controls.py — owner D3: commit known-match /
known-miss control PAIR TEXTS for the mechanism-match judge, from the
committed MOOSE-Chem benchmark (no hand-built fixtures).

KM = a finding's true_hypothesis against itself (the judge must say MATCH);
KX = finding i's true_hypothesis against finding j's (must say NO_MATCH).
The auditor (Anthropic) scores the same committed texts as its leg; the
machine legs are collected here for the AUC gate.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import env_keys, judge_leg  # noqa: E402
from inspiration_retrieval import mech_match_prompt  # noqa: E402

BENCH = REPO / "eval" / "moose_chem" / "rediscovery_benchmark.json"
OUT = REPO / "eval" / "r199s1_rediscovery_controls"
OUT.mkdir(exist_ok=True)
SEATS = ("deepseek-tr", "gpt6luna-ctai")


def build(n: int = 8):
    bench = json.loads(BENCH.read_text(encoding="utf-8"))
    items = bench["items"][:n]
    pairs = []
    for i, it in enumerate(items):
        pairs.append({"pair_id": f"KM-{i:02d}", "kind": "KNOWN_MATCH",
                      "item_id": it["item_id"],
                      "a_text": it["true_hypothesis"],
                      "b_text": it["true_hypothesis"],
                      "expected": "MATCH"})
    for i in range(min(n, len(items) - 1)):
        pairs.append({"pair_id": f"KX-{i:02d}", "kind": "KNOWN_MISS",
                      "item_id": items[i]["item_id"],
                      "distractor_item_id": items[i + 1]["item_id"],
                      "a_text": items[i]["true_hypothesis"],
                      "b_text": items[i + 1]["true_hypothesis"],
                      "expected": "NO_MATCH"})
    return pairs


def flip(v):
    return "Y" if v == "X" else "X" if v == "Y" else v


def main():
    pairs = build()
    (OUT / "pairs.json").write_text(
        json.dumps({"record": "R199S1_REDISCOVERY_CONTROLS/1.0.0",
                    "pairs": pairs}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    keys = env_keys()
    outf = OUT / "legs.jsonl"
    done = {}
    if outf.exists():
        for line in outf.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                done[(d["pair_id"], d["seat"], d["order"])] = d
    for p in pairs:
        for seat in SEATS:
            for order in ("XY", "YX"):
                k = (p["pair_id"], seat, order)
                if k in done and done[k].get("verdict"):
                    continue
                a, b = ((p["a_text"], p["b_text"]) if order == "XY"
                        else (p["b_text"], p["a_text"]))
                try:
                    v, _ = judge_leg(seat, mech_match_prompt(
                        "Mechanism match control", a, b), keys,
                        f"control {p['pair_id']} {seat} {order}")
                except Exception as e:  # noqa: BLE001
                    v = f"TYPED_FAILURE {type(e).__name__}"
                rec = {"pair_id": p["pair_id"], "kind": p["kind"],
                       "seat": seat, "order": order, "verdict": v,
                       "expected": p["expected"]}
                with outf.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                done[k] = rec
    # Per-pair score: MATCH=1, SPLIT=0.5, NO_MATCH=0 (candidate is A).
    per: dict = {}
    for r in done.values():
        v = r["verdict"]
        if v not in ("X", "Y", "TIE"):
            continue
        s = 1.0 if v == "X" else 0.5 if v == "TIE" else 0.0
        if r["order"] == "YX":
            s = 1.0 - s
        per.setdefault(r["pair_id"], []).append(s)
    pos = [sum(v) / len(v) for k, v in per.items()
           if k.startswith("KM") and v]
    neg = [sum(v) / len(v) for k, v in per.items()
           if k.startswith("KX") and v]
    auc = (sum(1.0 if a > b else 0.5 if a == b else 0.0
               for a in pos for b in neg) / (len(pos) * len(neg))
           if pos and neg else 0.0)
    summary = {
        "record": "R199S1_REDISCOVERY_CONTROL/1.0.0",
        "n_known_match": len(pos), "n_known_miss": len(neg),
        "mean_known_match": round(sum(pos) / len(pos), 3) if pos else 0,
        "mean_known_miss": round(sum(neg) / len(neg), 3) if neg else 0,
        "auc": round(auc, 3), "gate_auc_min": 0.80,
        "gate_met": auc >= 0.80,
        "auditor_leg": "PENDING_AUDITOR (Anthropic scores committed pairs)",
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
