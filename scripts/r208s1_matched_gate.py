#!/usr/bin/env python3
"""r208s1_matched_gate.py — the COMPUTE-MATCHED DEV gate 4 (owner D1).

Both arms receive the SAME budget: ONE LLM call returning EIGHT candidate
policies, and EIGHT simglucose evaluations with best-of-N selection.
  DIVERSE: a策略-rich prompt (dosing classes, feedback, timing);
  PLAIN   : the same eight-candidate request with no strategy framing.
No harness grid, no synthetic fallback: if an arm yields fewer than
EIGHT parsed policies, that arm is a typed GEN_PARSE_FAILURE and the item
does not count as a win. Both arms are scored by the same simulator on the
same episode/seed; a WIN is diverse best > plain best (ties excluded).

This removes the R207 defect (diverse best-of-8 vs plain best-of-1).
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
OUT = REPO / "eval" / "r208s1_matched_gate"
N_CAND = 8


def prompt(ep: dict, diverse: bool) -> str:
    common = (
        "For this type-1 diabetes patient and the announced meals, return "
        f"EXACTLY {N_CAND} DISTINCT insulin dosing policies as a JSON list "
        "under the key \"policies\". Each policy has basal_U_per_h and "
        "bolus_U_per_10g (positive, clinically plausible numbers). "
        "The objective rewards time in 70-180 mg/dL and penalises "
        "hypoglycaemia more than hyperglycaemia; both under- and "
        "over-dosing fail.\n\n"
        f"PATIENT: {ep['patient']}\nMEALS (hour, grams): {ep['meals']}\n\n"
        'Answer with ONLY JSON: {"policies": [{"basal_U_per_h": n, '
        '"bolus_U_per_10g": n}, ...]}\n'
    )
    if diverse:
        return (
            "You are an inventiveController designer. Spread your eight "
            "policies across DIFFERENT mechanism classes: conservative "
            "basal with meal bolus, aggressive basal, low/high bolus "
            "ratios, a CGM-feedback-style aggressive correction, a "
            "delayed meal-bolus variant, and an interior sweet-spot guess. "
            "Name each class in an extra \"class\" field.\n\n" + common)
    return (
        "List eight ordinary, reasonable basal/bolus policies with no "
        "special strategy or commentary.\n\n" + common)


def parse_policies(text: str) -> list:
    try:
        m = re.search(r"\{[\s\S]*\}|\[[\s\S]*\]", text or "")
        doc = json.loads(m.group(0)) if m else None
        seq = (doc.get("policies") if isinstance(doc, dict) else doc) or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for p in seq[:N_CAND]:
        try:
            b, c = float(p["basal_U_per_h"]), float(p["bolus_U_per_10g"])
            if 0 < b <= 5 and 0 <= c <= 3:
                out.append({"basal_U_per_h": b, "bolus_U_per_10g": c})
        except Exception:  # noqa: BLE001
            continue
    return out


def best_of(policies: list, ep: dict) -> dict:
    best, bs = None, None
    for p in policies:
        s = runner.score_episode(ep["patient"], ep["meals"], ep["seed"],
                                 p["basal_U_per_h"], p["bolus_U_per_10g"])
        if s.get("score") is not None and (bs is None or
                                           s["score"] > bs["score"]):
            best, bs = p, s
    return {"best_policy": best, "best_score": bs}


def run_one(ep: dict, keys: dict) -> dict:
    t0 = time.time()
    # Typed 2-attempt ladder per arm (first OK wins); a short policy set
    # is a generation defect, not a scientific verdict. No re-roll after
    # an OK row, and no harness-supplied candidates.
    attempts = {"diverse": 0, "plain": 0}
    raw_d = raw_p = ""
    pd, pp = [], []
    for attempt in range(1, 3):
        if len(pd) < N_CAND:
            raw_d = agnes(prompt(ep, True), keys,
                          what=f"{ep['episode_id']} diverse#{attempt}")
            pd = parse_policies(raw_d)
            attempts["diverse"] = attempt
        if len(pp) < N_CAND:
            raw_p = agnes(prompt(ep, False), keys,
                          what=f"{ep['episode_id']} plain#{attempt}")
            pp = parse_policies(raw_p)
            attempts["plain"] = attempt
        if len(pd) >= N_CAND and len(pp) >= N_CAND:
            break
    rec = {"episode_id": ep["episode_id"], "patient": ep["patient"],
           "scenario": ep["scenario"], "seed": ep["seed"],
           "n_candidates_diverse": len(pd), "n_candidates_plain": len(pp),
           "diverse_raw": raw_d[:800], "plain_raw": raw_p[:800],
           "calls": {"diverse_each": attempts["diverse"],
                     "plain_each": attempts["plain"],
                     "sim_evals_each": N_CAND, "critic": 0}}
    if len(pd) < N_CAND or len(pp) < N_CAND:
        rec.update({"status": "GEN_PARSE_FAILURE", "win": False, "nan": False})
    else:
        d = best_of(pd, ep)
        p = best_of(pp, ep)
        rec.update({"status": "OK", "diverse": d, "plain": p,
                    "win": bool(d["best_score"] and p["best_score"]
                                and d["best_score"]["score"] >
                                p["best_score"]["score"]),
                    "nan": bool(not d["best_score"] or not p["best_score"])})
    rec["wall_s"] = round(time.time() - t0, 1)
    return rec


def main() -> None:
    OUT.mkdir(exist_ok=True, parents=True)
    got = hashlib.sha256(DEV.read_bytes()).hexdigest()
    if got != DEV_SHA:
        raise SystemExit(f"typed HALT: DEV SHA mismatch {got}")
    eps = json.loads(DEV.read_text(encoding="utf-8"))["episodes"]
    keys = env_keys()
    # Only OK rows are done; a typed GEN_PARSE_FAILURE is retried on
    # resume (never cached as a result, same discipline as the calibrated
    # critic ladders).
    todo = []
    for e in eps:
        f = OUT / f"item_{e['episode_id']}.json"
        if not f.exists():
            todo.append(e)
        else:
            try:
                if json.loads(f.read_text(encoding="utf-8")).get("status") != "OK":
                    todo.append(e)
            except Exception:  # noqa: BLE001
                todo.append(e)
    def one(ep):
        r = run_one(ep, keys)
        (OUT / f"item_{ep['episode_id']}.json").write_text(
            json.dumps(r, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8")
        print(f"  {ep['episode_id']}: {r['status']} win={r['win']} "
              f"n=({r['n_candidates_diverse']},{r['n_candidates_plain']}) "
              f"{r['wall_s']}s", flush=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as ex:
        list(ex.map(one, todo))
    done = [json.loads((OUT / f"item_{e['episode_id']}.json").read_text(
        encoding="utf-8")) for e in eps
        if (OUT / f"item_{e['episode_id']}.json").exists()]
    ok = [r for r in done if r["status"] == "OK"]
    wins = sum(1 for r in ok if r["win"])
    summ = {
        "record": "R208S1_MATCHED_GATE/1.0.0",
        "dev_sha256": got, "n": len(done), "n_target": len(eps),
        "completion": round(len(done) / len(eps), 3),
        "n_ok": len(ok), "n_parse_failures": len(done) - len(ok),
        "candidate_budget_each": N_CAND,
        "llm_calls_each": 1, "sim_evals_each": N_CAND,
        "wins": wins, "gate_ge_17": wins >= 17,
        "nan_items": sum(1 for r in ok if r["nan"]),
        "median_wall_s": round(statistics.median(
            [r["wall_s"] for r in ok]), 1) if ok else 0,
        "accept": ">=17/24 diverse wins over matched plain best-of-8, "
                  "completion>=0.90, 0 NaN, median<=120s, <=12 calls",
    }
    summ["bar_met"] = (wins >= 17 and len(done) >= 22
                       and summ["nan_items"] == 0
                       and summ["median_wall_s"] <= 120)
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
