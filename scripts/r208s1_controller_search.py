#!/usr/bin/env python3
"""r208s1_controller_search.py — owner D2 after the compute-matched
2-parameter gate measured 13/24 (no recipe edge).

Both arms use the SAME controller schema and budget (1 LLM call -> 8
policies -> 8 simglucose evaluations, best-of-N). DIVERSE prompting asks
for eight DIFFERENT controller mechanism classes (proportional,
integral, predictive horizon, bolus-timing variants); PLAIN asks for
eight ordinary controllers with no strategy framing. No harness grid.
A win is diverse best > plain best; ties excluded. Byte-resume OK rows.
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
OUT = REPO / "eval" / "r208s1_controller_search"
N = 8


def prompt(ep: dict, diverse: bool) -> str:
    common = (
        "For this type-1 diabetes patient and the announced meals, return "
        f"EXACTLY {N} DISTINCT CONTROLLER policies as a JSON list under "
        '"policies". Each has basal_U_per_h, bolus_U_per_10g, kp '
        '(proportional CGM gain 0..1), ki (integral gain 0..0.05) and '
        'timing_shift_min (-30..30). Objective: time in 70-180 mg/dL minus '
        "penalties for hypoglycaemia (heavier) and hyperglycaemia.\n\n"
        f"PATIENT: {ep['patient']}\nMEALS (hour, grams): {ep['meals']}\n\n"
        'Answer with ONLY JSON: {"policies": [{"basal_U_per_h": n, '
        '"bolus_U_per_10g": n, "kp": n, "ki": n, '
        '"timing_shift_min": n}, ...]}'
    )
    if diverse:
        return (
            "You are a controller architect. Spread the eight policies "
            "across DIFFERENT mechanism classes: pure proportional, "
            "proportional+integral, aggressive correction, conservative "
            "damping, early meal bolus, late meal bolus, and two interior "
            "hybrids. Add a \"class\" field to each.\n\n" + common)
    return ("List eight ordinary basal/bolus controller settings with no "
            "special strategy or commentary.\n\n" + common)


def parse(text: str) -> list:
    try:
        m = re.search(r"\{[\s\S]*\}|\[[\s\S]*\]", text or "")
        doc = json.loads(m.group(0)) if m else None
        seq = (doc.get("policies") if isinstance(doc, dict) else doc) or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for p in seq[:N]:
        try:
            b, c = float(p["basal_U_per_h"]), float(p["bolus_U_per_10g"])
            kp, ki = float(p.get("kp", 0)), float(p.get("ki", 0))
            sh = float(p.get("timing_shift_min", 0))
            if 0 < b <= 5 and 0 <= c <= 3 and 0 <= kp <= 1 and \
                    0 <= ki <= 0.05 and -30 <= sh <= 30:
                out.append({"basal_U_per_h": b, "bolus_U_per_10g": c,
                            "kp": kp, "ki": ki, "timing_shift_min": sh})
        except Exception:  # noqa: BLE001
            continue
    return out


def best(pols: list, ep: dict) -> dict:
    bv, bs = None, None
    for p in pols:
        s = runner.score_controller_episode(ep["patient"], ep["meals"],
                                            ep["seed"], p)
        if s.get("score") is not None and (bs is None or
                                           s["score"] > bs["score"]):
            bv, bs = p, s
    return {"best_policy": bv, "best_score": bs}


def run_one(ep: dict, keys: dict) -> dict:
    t0 = time.time()
    attempts = {"diverse": 0, "plain": 0}
    raw_d = raw_p = ""
    pd, pp = [], []
    for attempt in range(1, 3):
        if len(pd) < N:
            raw_d = agnes(prompt(ep, True), keys,
                          what=f"{ep['episode_id']} ctrl-diverse#{attempt}")
            pd = parse(raw_d)
            attempts["diverse"] = attempt
        if len(pp) < N:
            raw_p = agnes(prompt(ep, False), keys,
                          what=f"{ep['episode_id']} ctrl-plain#{attempt}")
            pp = parse(raw_p)
            attempts["plain"] = attempt
        if len(pd) >= N and len(pp) >= N:
            break
    rec = {"episode_id": ep["episode_id"], "patient": ep["patient"],
           "n_diverse": len(pd), "n_plain": len(pp),
           "calls": {"diverse_each": attempts["diverse"],
                     "plain_each": attempts["plain"],
                     "sim_evals_each": N},
           "diverse_raw": raw_d[:800], "plain_raw": raw_p[:800]}
    if len(pd) < N or len(pp) < N:
        rec.update({"status": "GEN_PARSE_FAILURE", "win": False, "nan": False})
    else:
        d, p = best(pd, ep), best(pp, ep)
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
              f"n=({r['n_diverse']},{r['n_plain']}) {r['wall_s']}s",
              flush=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as ex:
        list(ex.map(one, todo))
    done = [json.loads((OUT / f"item_{e['episode_id']}.json").read_text(
        encoding="utf-8")) for e in eps
        if (OUT / f"item_{e['episode_id']}.json").exists()]
    ok = [r for r in done if r["status"] == "OK"]
    wins = sum(1 for r in ok if r["win"])
    summ = {"record": "R208S1_CONTROLLER_SEARCH/1.0.0", "dev_sha256": got,
            "n": len(done), "n_ok": len(ok), "candidate_budget_each": N,
            "llm_calls_each": 1, "sim_evals_each": N,
            "wins": wins, "gate_ge_17": wins >= 17,
            "nan_items": sum(1 for r in ok if r["nan"]),
            "median_wall_s": round(statistics.median(
                [r["wall_s"] for r in ok]), 1) if ok else 0,
            "kill": "no edge -> record measured ceiling"}
    summ["bar_met"] = (wins >= 17 and len(done) >= 22
                       and summ["nan_items"] == 0)
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
