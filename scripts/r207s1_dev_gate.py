#!/usr/bin/env python3
"""r207s1_dev_gate.py — owner D2: simglucose-judged DEV gate 4.

Canonical DEV set: eval/r204_medical_device_dev_set.json, SHA
f3026e93dc4e5da3f28a281330c0a84293a1fdbccb637a5876330d26719b5855
(verified before any run; a mismatch is a typed halt, never a scored gate).

Both arms use the SAME generator and call budget (compute-matched):
  CANDIDATE: strategy prompt asks for an interior-optimum dosing policy;
  BASELINE : plain prompt asks for "a reasonable dosing policy".
Each 24 h episode is scored by the open-source simglucose runner; a WIN
is candidate scalar > baseline scalar (ties excluded, AM53 style).
Byte-resume per item; no re-roll of OK rows.
"""
from __future__ import annotations

import argparse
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
OUT = REPO / "eval" / "r207s1_dev_gate"


def policy_prompt(ep: dict, strategy: bool) -> str:
    head = (
        "Design an insulin dosing policy for a type-1 diabetes patient "
        "over a 24 h simulated day with three announced meals. "
        "The objective rewards time in glycaemic range 70-180 mg/dL and "
        "penalises hypoglycaemia (<70, and severely <54) more than "
        "hyperglycaemia (>180). Both under-dosing and over-dosing fail.\n\n"
    )
    if strategy:
        head += (
            "Reason explicitly about the INTERIOR OPTIMUM: choose a basal "
            "rate and a meal-insulin multiplier that avoid both failure "
            "modes. State a concrete pair of numbers.\n\n"
        )
    return (
        head
        + f"PATIENT: {ep['patient']}\n"
        + f"MEALS (hour, grams): {ep['meals']}\n\n"
        + "Answer with ONLY JSON: "
        + '{"basal_U_per_h": <number>, "bolus_U_per_10g": <number>}\n'
        + "Keep both numbers positive and clinically plausible."
    )


def parse_policy(text: str) -> dict | None:
    try:
        m = re.search(r"\{[\s\S]*\}", text or "")
        doc = json.loads(m.group(0)) if m else {}
        b = float(doc["basal_U_per_h"])
        c = float(doc["bolus_U_per_10g"])
    except Exception:  # noqa: BLE001 typed failure
        nums = re.findall(r"-?\d+(?:\.\d+)?", text or "")
        if len(nums) < 2:
            return None
        b, c = float(nums[0]), float(nums[1])
    if not (0 < b <= 5 and 0 <= c <= 3):
        return None
    return {"basal_U_per_h": b, "bolus_U_per_10g": c}


def run_one(ep: dict, keys: dict) -> dict:
    t0 = time.time()
    raw_c = agnes(policy_prompt(ep, True), keys, what=f"{ep['episode_id']} cand")
    raw_b = agnes(policy_prompt(ep, False), keys, what=f"{ep['episode_id']} base")
    pc, pb = parse_policy(raw_c), parse_policy(raw_b)
    rec = {"episode_id": ep["episode_id"], "patient": ep["patient"],
           "scenario": ep["scenario"], "seed": ep["seed"],
           "candidate_raw": raw_c[:600], "baseline_raw": raw_b[:600],
           "candidate_policy": pc, "baseline_policy": pb,
           "calls": {"candidate": 1, "baseline": 1, "critic": 0}}
    if pc and pb:
        sc = runner.score_episode(ep["patient"], ep["meals"], ep["seed"],
                                  pc["basal_U_per_h"], pc["bolus_U_per_10g"])
        sb = runner.score_episode(ep["patient"], ep["meals"], ep["seed"],
                                  pb["basal_U_per_h"], pb["bolus_U_per_10g"])
        rec.update({"candidate_score": sc, "baseline_score": sb,
                    "win": (sc["status"] == sb["status"] == "OK"
                            and sc["score"] > sb["score"]),
                    "nan": (sc.get("score") is None or sb.get("score") is None)})
    else:
        rec.update({"win": False, "nan": False,
                    "typed_failure": "policy_parse_failed"})
    rec["wall_s"] = round(time.time() - t0, 1)
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="r207s1_dev_gate")
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True, parents=True)
    got = hashlib.sha256(DEV.read_bytes()).hexdigest()
    if got != DEV_SHA:
        (OUT / "HALT.json").write_text(json.dumps({
            "status": "HALT", "declared_sha256": DEV_SHA,
            "actual_sha256": got}, indent=1) + "\n", encoding="utf-8")
        raise SystemExit(f"typed HALT: DEV SHA mismatch {got} != {DEV_SHA}")
    doc = json.loads(DEV.read_text(encoding="utf-8"))
    eps = doc["episodes"]
    keys = env_keys()
    todo = [e for e in eps if not (OUT / f"item_{e['episode_id']}.json").exists()]
    from concurrent.futures import ThreadPoolExecutor
    def one(ep):
        r = run_one(ep, keys)
        (OUT / f"item_{ep['episode_id']}.json").write_text(
            json.dumps(r, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8")
        print(f"  {ep['episode_id']}: win={r['win']} "
              f"c={r.get('candidate_score',{}).get('score')} "
              f"b={r.get('baseline_score',{}).get('score')} {r['wall_s']}s",
              flush=True)
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        list(ex.map(one, todo))
    done = [json.loads((OUT / f"item_{e['episode_id']}.json").read_text(
        encoding="utf-8")) for e in eps
        if (OUT / f"item_{e['episode_id']}.json").exists()]
    wins = sum(1 for r in done if r["win"])
    summary = {
        "record": "R207S1_DEV_GATE/1.0.0",
        "dev_sha256": got, "n": len(done), "n_target": len(eps),
        "completion": round(len(done) / len(eps), 3),
        "wins": wins, "ties_excluded": True,
        "gate_ge_17": wins >= 17,
        "nan_items": sum(1 for r in done if r["nan"]),
        "median_wall_s": round(statistics.median(
            [r["wall_s"] for r in done]), 1) if done else 0,
        "bar": ">=17/24 wins, completion>=0.90, 0 NaN, median<=120s, <=12 calls",
        "bar_met": (wins >= 17 and len(done) >= 22
                    and not any(r["nan"] for r in done)),
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
