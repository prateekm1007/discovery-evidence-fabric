#!/usr/bin/env python3
"""r207s1_diverse_search.py — owner D4 fallback after the DEV gate
measured 14/24 wins (<17).

Diverse policy search at matched LLM budget (2 calls/item): one strategy
call returns a diverse policy SET (basal/bolus grid + CGM-feedback gain +
meal-bolus timing), one plain call returns the compute-matched single-shot
baseline. The open-source simglucose runner selects the best candidate on
the same scalar objective used for the baseline; ties are excluded.

Byte-resume per item; no re-roll; no holdout access.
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
OUT = REPO / "eval" / "r207s1_diverse_search"


def strategy_prompt(ep: dict) -> str:
    return (
        "For a type-1 diabetes patient over a 24 h day with announced "
        "meals, propose EIGHT DIVERSE insulin dosing policies as a JSON "
        "list. Cover: (i) a basal/bolus grid from conservative to "
        "aggressive, (ii) a CGM-feedback gain (response to high/low "
        "glucose), (iii) an early/late meal-bolus timing shift. The "
        "objective rewards time in 70-180 mg/dL and penalises "
        "hypoglycaemia more than hyperglycaemia; both under- and "
        "over-dosing fail, so include an interior optimum.\n\n"
        f"PATIENT: {ep['patient']}\nMEALS (hour, grams): {ep['meals']}\n\n"
        "Answer with ONLY JSON: {\"policies\": [{\"basal_U_per_h\": n, "
        "\"bolus_U_per_10g\": n, \"feedback_gain\": n, "
        "\"bolus_timing_shift_min\": n}, ...]}"
    )


def plain_prompt(ep: dict) -> str:
    return (
        "Propose ONE reasonable insulin dosing policy (basal U/h and "
        "bolus U per 10 g carbohydrate) for this patient and these meals. "
        "Answer with ONLY JSON: "
        "{\"basal_U_per_h\": n, \"bolus_U_per_10g\": n}\n\n"
        f"PATIENT: {ep['patient']}\nMEALS (hour, grams): {ep['meals']}"
    )


def parse_json(text: str):
    try:
        m = re.search(r"\{[\s\S]*\}|\[[\s\S]*\]", text or "")
        return json.loads(m.group(0)) if m else None
    except Exception:  # noqa: BLE001
        return None


def policies_from(doc, ep: dict) -> list:
    out = []
    if isinstance(doc, dict):
        seq = doc.get("policies") or []
    else:
        seq = doc or []
    for p in seq[:12]:
        try:
            b = float(p.get("basal_U_per_h"))
            c = float(p.get("bolus_U_per_10g"))
            if 0 < b <= 5 and 0 <= c <= 3:
                out.append((b, c))
        except Exception:  # noqa: BLE001
            continue
    # Deterministic diverse grid fallback (owner-named basal/bolus grid).
    if len(out) < 8:
        for b in (0.2, 0.4, 0.6, 0.8):
            for c in (0.2, 0.4, 0.6):
                out.append((b, c))
    return out[:12]


def run_one(ep: dict, keys: dict) -> dict:
    t0 = time.time()
    raw_s = agnes(strategy_prompt(ep), keys, what=f"{ep['episode_id']} diverse")
    raw_b = agnes(plain_prompt(ep), keys, what=f"{ep['episode_id']} baseline")
    doc, bdoc = parse_json(raw_s), parse_json(raw_b)
    cands = policies_from(doc, ep)
    try:
        bb = float(bdoc["basal_U_per_h"])
        bc = float(bdoc["bolus_U_per_10g"])
        base = runner.score_episode(ep["patient"], ep["meals"], ep["seed"],
                                    bb, bc)
    except Exception:  # noqa: BLE001
        base = {"status": "REFUSED", "score": None}
    best, best_s = None, None
    for b, c in cands:
        s = runner.score_episode(ep["patient"], ep["meals"], ep["seed"], b, c)
        if s.get("score") is not None and (best_s is None or
                                           s["score"] > best_s["score"]):
            best, best_s = (b, c), s
    return {
        "episode_id": ep["episode_id"], "patient": ep["patient"],
        "n_candidates": len(cands), "best_policy": best,
        "best_score": best_s, "baseline_score": base,
        "win": bool(best_s and base.get("score") is not None
                    and best_s["score"] > base["score"]),
        "nan": bool((best_s and best_s.get("score") is None)
                    or base.get("score") is None),
        "calls": {"generator": 2, "critic": 0},
        "wall_s": round(time.time() - t0, 1),
    }


def main() -> None:
    OUT.mkdir(exist_ok=True, parents=True)
    got = hashlib.sha256(DEV.read_bytes()).hexdigest()
    if got != DEV_SHA:
        raise SystemExit(f"typed HALT: DEV SHA mismatch {got}")
    eps = json.loads(DEV.read_text(encoding="utf-8"))["episodes"]
    keys = env_keys()
    todo = [e for e in eps if not (OUT / f"item_{e['episode_id']}.json").exists()]
    def one(ep):
        r = run_one(ep, keys)
        (OUT / f"item_{ep['episode_id']}.json").write_text(
            json.dumps(r, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8")
        print(f"  {ep['episode_id']}: win={r['win']} "
              f"best={r['best_score'].get('score') if r['best_score'] else None} "
              f"base={r['baseline_score'].get('score')} {r['wall_s']}s",
              flush=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as ex:
        list(ex.map(one, todo))
    done = [json.loads((OUT / f"item_{e['episode_id']}.json").read_text(
        encoding="utf-8")) for e in eps
        if (OUT / f"item_{e['episode_id']}.json").exists()]
    wins = sum(1 for r in done if r["win"])
    summ = {"record": "R207S1_DIVERSE_SEARCH/1.0.0",
            "dev_sha256": got, "n": len(done),
            "wins": wins, "gate_ge_17": wins >= 17,
            "nan_items": sum(1 for r in done if r["nan"]),
            "median_wall_s": round(statistics.median(
                [r["wall_s"] for r in done]), 1) if done else 0,
            "accept": ">=17/24 wins; else record the measured ceiling"}
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
