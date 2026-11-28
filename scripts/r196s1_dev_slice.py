#!/usr/bin/env python3
"""r196s1_dev_slice.py — owner D1/D2: compute-matched DEV slice.

Both arms get FOUR generator calls and the SAME deterministic verifier
pick (longest passing draw; owner-fixed order breaks ties):
  PIPELINE: departure / relaxation / contradiction / plain strategy draws
  BASELINE: four independent plain single-shot draws
The pipeline additionally uses the R196 narrow soundness signal as a
SELECTION tie-break (sound candidates before flawed ones) — never as a
new admission gate at this calibration.

Blind order-swapped two-family judging (deepseek + ctai), AM53 genuine
win counting (novel-strategy champion + blind WIN). Byte-resume per item.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import (  # noqa: E402
    agnes, blind_prompt, env_keys, judge_leg, plain_prompt, verify,
)
from r176_invention_run import strat_prompts  # noqa: E402
from discovery_fabric.engine import problem_router as pr  # noqa: E402

OUT = REPO / "eval" / "r196s1_dev_slice"
OUT.mkdir(exist_ok=True)
CORPUS = REPO / "eval" / "r176_invention_corpus" / "items.jsonl"
POOL = ("departure", "relaxation", "contradiction", "plain")
NOVEL = ("departure", "relaxation", "contradiction")
N_SLICE = 8


def pick(draws: dict, gate: dict, soundness_weighted: bool) -> str | None:
    passing = [a for a in draws if gate[a]["ok"]
               and not draws[a].startswith("TYPED_GEN_FAILURE")]
    if not passing:
        return None
    def key(a):
        s = gate[a].get("soundness", 1) if soundness_weighted else 1
        return (s, len(draws[a]), -POOL.index(a) if a in POOL else 0)
    return max(passing, key=key)


def run_one(prob: dict, keys: dict) -> dict:
    pid = prob["problem_id"]
    t0 = time.time()
    prompts = strat_prompts(prob)
    draws, gate = {}, {}
    for arm in POOL:
        try:
            draws[arm] = agnes(prompts[arm], keys, what=f"{pid} {arm}")
        except Exception as e:  # noqa: BLE001 typed, no re-roll
            draws[arm] = f"TYPED_GEN_FAILURE {type(e).__name__}"
        gate[arm] = verify(draws[arm])
    base_draws, base_gate = {}, {}
    for i in range(4):
        try:
            base_draws[i] = agnes(plain_prompt(prob), keys,
                                  what=f"{pid} baseline-draw{i}")
        except Exception as e:  # noqa: BLE001
            base_draws[i] = f"TYPED_GEN_FAILURE {type(e).__name__}"
        base_gate[i] = verify(base_draws[i])
    champ = pick(draws, gate, soundness_weighted=True)
    base_champ = pick(base_draws, base_gate, soundness_weighted=True)
    votes, jmeta = {}, []
    if champ is not None and base_champ is not None:
        for seat in ("deepseek-tr", "gpt6luna-ctai"):
            vals = []
            for order in ("XY", "YX"):
                a, b = ((draws[champ], base_draws[base_champ])
                        if order == "XY" else
                        (base_draws[base_champ], draws[champ]))
                try:
                    v, _ = judge_leg(seat, blind_prompt(prob, a, b),
                                     keys, f"{pid} {seat} {order}")
                except Exception as e:  # noqa: BLE001
                    v = f"TYPED_FAILURE {type(e).__name__}"
                vals.append(v if order == "XY" else
                            ("X" if v == "Y" else "Y" if v == "X" else v))
            votes[seat] = ("WIN" if all(x in ("X", "TIE") for x in vals)
                           and "X" in vals else
                           "LOSS" if all(x in ("Y", "TIE") for x in vals)
                           and "Y" in vals else "TIE")
            jmeta.append({"seat": seat, "vote": votes[seat]})
    vs = list(votes.values())
    outcome = vs[0] if vs and vs[0] == vs[1] else "TIE"
    return {
        "problem_id": pid, "status": "JUDGED",
        "router": pr.route_for_problem(prob)["router_version"],
        "champion_arm": champ, "baseline_pick": base_champ,
        "selection": "compute-matched 4+4 draws, verifier pick, "
                     "R196 soundness tie-break",
        "pipeline_soundness": {a: gate[a].get("soundness") for a in POOL},
        "votes": votes, "judges": jmeta, "outcome": outcome,
        "genuine_AM53": champ in NOVEL and outcome == "WIN",
        "fab_in_rejected_arms": sum(len(gate[a]["citation_patterns"])
                                    for a in POOL),
        "calls": {"pipeline": 4, "baseline": 4, "critic": 0},
        "wall_s": round(time.time() - t0, 1),
    }


def main() -> None:
    keys = env_keys()
    rows = [json.loads(l) for l in
            CORPUS.read_text(encoding="utf-8").splitlines()
            if l.strip()][:N_SLICE]
    for prob in rows:
        pid = prob["problem_id"]
        f = OUT / f"item_{pid}.json"
        if f.exists():
            continue
        r = run_one(prob, keys)
        f.write_text(json.dumps(r, indent=1, ensure_ascii=False) + "\n",
                     encoding="utf-8")
        print(f"  {pid}: {r['champion_arm']} vs baseline "
              f"{r['outcome']} genuine={r['genuine_AM53']} "
              f"{r['wall_s']}s", flush=True)
    done = [json.loads((OUT / f"item_{p['problem_id']}.json").read_text(
        encoding="utf-8")) for p in rows
        if (OUT / f"item_{p['problem_id']}.json").exists()]
    gen = sum(1 for r in done if r["genuine_AM53"])
    wins = sum(1 for r in done if r["outcome"] == "WIN")
    summ = {
        "record": "R196S1_DEV_SLICE/1.0.0",
        "n": len(done), "n_target": len(rows),
        "genuine_AM53": gen, "wins_all": wins,
        "ties": sum(1 for r in done if r["outcome"] == "TIE"),
        "compute_matched": True,
        "soundness_tiebreak": True,
        "median_wall_s": round(statistics.median(
            [r["wall_s"] for r in done]), 1) if done else 0,
        "accept": "genuine wins > 0 on the slice",
        "accepted": gen > 0,
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
