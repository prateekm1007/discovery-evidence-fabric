#!/usr/bin/env python3
"""r211s1_combination_dev.py — owner D2 capability test.

COMBINATION arm: one LLM call proposes 8 policies, each combining 2-3
committed patent mechanisms with numeric dosing levers; 8 simglucose evals;
best-of-8.
BASELINE arm (compute-matched): one LLM call proposes 8 policies, each
using ONE patent mechanism with a parameter sweep; 8 simglucose evals;
best-of-8.

Gate: combination wins >=17/24 (ties excluded) AND mean improvement
>=30% over baseline; 0 NaN; median <=120s; <=12 LLM calls.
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
from discovery_fabric.engine import patent_combinator as pc  # noqa: E402
from discovery_fabric.engine import simglucose_runner as runner  # noqa: E402

MECH = REPO / "eval" / "r211s1_patent_corpus" / "mechanisms.json"
DEV = REPO / "eval" / "r204_medical_device_dev_set.json"
OUT = REPO / "eval" / "r211s1_combination_dev"
OUT.mkdir(exist_ok=True, parents=True)


def baseline_prompt(mechs, ep) -> str:
    return (
        "Propose exactly 8 insulin-dosing policies for this patient. Each "
        "candidate must use ONE mechanism from the committed patent list "
        "(cite exactly one publication number) with a different numeric "
        "parameter setting. No combinations.\n\n"
        f"PATIENT: {ep['patient']}\nMEALS: {ep['meals']}\n\n"
        + pc.mechanism_block(mechs) + "\n\n"
        'Answer ONLY JSON: {"candidates": [{"mechanism_ids": ["US..."], '
        '"basal_U_per_h": n, "bolus_U_per_10g": n}, ...]}'
    )


def parse_baseline(raw: str, valid_ids: set) -> list:
    try:
        m = re.search(r"\{[\s\S]*\}|\[[\s\S]*\]", raw or "")
        doc = json.loads(m.group(0)) if m else {}
        seq = (doc.get("candidates") if isinstance(doc, dict) else doc) or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for c in seq[:12]:
        ids = [str(x) for x in (c.get("mechanism_ids") or [])]
        if len(ids) != 1 or not set(ids) <= valid_ids:
            continue
        try:
            b, k = float(c["basal_U_per_h"]), float(c["bolus_U_per_10g"])
        except Exception:  # noqa: BLE001
            continue
        if 0 < b <= 5 and 0 <= k <= 3:
            out.append({"mechanism_ids": ids, "basal_U_per_h": b,
                        "bolus_U_per_10g": k})
    return out


def best(pols, ep):
    bv, bs = None, None
    for p in pols:
        r = runner.score_episode(ep["patient"], ep["meals"], ep["seed"],
                                 p["basal_U_per_h"], p["bolus_U_per_10g"])
        if r.get("score") is not None and (bs is None or
                                           r["score"] > bs["score"]):
            bv, bs = p, r
    return bv, bs


def run_one(ep, mechs, valid_ids, keys):
    t0 = time.time()
    raw_c = agnes(pc.combination_prompt(mechs, ep, 8, True), keys,
                  what=f"{ep['episode_id']} combination")
    raw_b = agnes(baseline_prompt(mechs, ep), keys,
                  what=f"{ep['episode_id']} baseline")
    cands = pc.parse_candidates(raw_c, valid_ids)
    base = parse_baseline(raw_b, valid_ids)
    rec = {"episode_id": ep["episode_id"], "patient": ep["patient"],
           "n_comb_candidates": len(cands), "n_baseline_candidates": len(base),
           "calls": {"combination": 1, "baseline": 1, "sim_each": 8},
           "combination_raw": raw_c[:900], "baseline_raw": raw_b[:600]}
    if len(cands) < 2 or len(base) < 2:
        rec.update({"status": "GEN_PARSE_FAILURE", "win": False})
    else:
        bc, bcs = best(cands, ep)
        bb, bbs = best(base, ep)
        rec.update({"status": "OK", "best_combination": bc,
                    "best_combination_score": bcs,
                    "best_baseline": bb, "best_baseline_score": bbs,
                    "win": bool(bcs and bbs and bcs["score"] > bbs["score"]),
                    "improvement": (round((bcs["score"] - bbs["score"]) /
                                          abs(bbs["score"]), 4)
                                    if bcs and bbs and bbs["score"] else None)})
    rec["wall_s"] = round(time.time() - t0, 1)
    return rec


def main() -> None:
    mechdoc = json.loads(MECH.read_text(encoding="utf-8"))
    mechs = pc.usable_mechanisms(mechdoc)
    valid_ids = {m["publication_number"] for m in mechs}
    eps = json.loads(DEV.read_text(encoding="utf-8"))["episodes"]
    keys = env_keys()
    for e in eps:
        f = OUT / f"item_{e['episode_id']}.json"
        if not f.exists():
            r = run_one(e, mechs, valid_ids, keys)
            f.write_text(json.dumps(r, indent=1, ensure_ascii=False) + "\n",
                         encoding="utf-8")
            print(f"  {e['episode_id']}: {r['status']} win={r['win']} "
                  f"{r['wall_s']}s", flush=True)
    done = [json.loads((OUT / f"item_{e['episode_id']}.json").read_text(
        encoding="utf-8")) for e in eps]
    ok = [r for r in done if r["status"] == "OK"]
    wins = sum(1 for r in ok if r["win"])
    imp = [r["improvement"] for r in ok if r["improvement"] is not None]
    summ = {
        "record": "R211S1_COMBINATION_DEV/1.0.0",
        "n_patents": mechdoc.get("n"), "n_usable_mechanisms": len(mechs),
        "n": len(done), "n_ok": len(ok), "wins": wins,
        "gate_ge_17": wins >= 17,
        "mean_improvement": round(statistics.mean(imp), 4) if imp else None,
        "improvement_ge_30pct": bool(imp and statistics.mean(imp) >= 0.30),
        "nan_items": sum(1 for r in ok
                         if r.get("best_combination_score", {}).get("score") is None
                         or r.get("best_baseline_score", {}).get("score") is None),
        "median_wall_s": round(statistics.median(
            [r["wall_s"] for r in done]), 1),
    }
    summ["bar_met"] = (wins >= 17 and summ["improvement_ge_30pct"]
                       and summ["nan_items"] == 0)
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
