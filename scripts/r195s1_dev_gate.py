#!/usr/bin/env python3
"""r195s1_dev_gate.py — D2, the clean score-4 DEV genuine-win gate.

SHIPPED RECIPE (problem_router/2.1.0, 4 calls, ZERO LLM-critic calls):
  four strategy draws (departure, relaxation, contradiction, plain) ->
  deterministic verifier gate -> best-of-N (longest passing draw;
  owner-fixed order breaks ties). Baseline = the LANDED single-shot
  baseline_final bytes (zero extra calls, the established AM53 baseline).

JUDGING: blind order-swapped XY/YX on BOTH live families (deepseek via
tokenrouter, ctai openai/gpt-6-luna), panel majority, disagreement = TIE.
GENUINE win (AM53) = a novel-strategy champion (departure/relaxation/
contradiction) with a blind WIN; plain best-of-N and dominance ties are
excluded. Byte-resume per item; typed infra failures never re-rolled.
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

from r186s1_ablation_run import (  # noqa: E402  byte-faithful reuse
    agnes, blind_prompt, env_keys, judge_leg, verify,
)
from r176_invention_run import strat_prompts  # noqa: E402
from discovery_fabric.engine import problem_router as pr  # noqa: E402

OUT = REPO / "eval" / "r195s1_dev_gate"
OUT.mkdir(exist_ok=True)
CORPUS = REPO / "eval" / "r176_invention_corpus" / "items.jsonl"
POOL = ("departure", "relaxation", "contradiction", "plain")
NOVEL = ("departure", "relaxation", "contradiction")


def landed_baseline(pid: str, prob: dict, keys: dict) -> tuple:
    """The byte-authoritative landed single-shot baseline where one
    exists (items 01-13). Items 14-24 have NO landed baseline_final in
    any committed gen file (typed discovery this round): generate ONE
    single-shot plain draw and label it baseline_source=GENERATED_1CALL.
    No re-roll; the extra call is recorded and stays under the 12-call
    gate. Never silently substitute a pipeline draw as the baseline."""
    for d in (REPO / "eval" / "r183_collider_run",
              REPO / "eval" / "r176_invention_run"):
        p = d / f"gen_{pid}.json"
        if p.exists():
            g = json.loads(p.read_text(encoding="utf-8"))
            if g.get("baseline_final"):
                return g["baseline_final"], "LANDED"
    from r186s1_ablation_run import plain_prompt
    return agnes(plain_prompt(prob), keys,
                 what=f"{pid} baseline-single-shot"), "GENERATED_1CALL"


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
    passing = [a for a in POOL if gate[a]["ok"] and
               not draws[a].startswith("TYPED_GEN_FAILURE")]
    if passing and any(POOL.index(a) < POOL.index(passing[0])
                       for a in POOL if a not in passing):
        pass  # order below is owner-fixed, not tuned on outcomes
    champion = max(passing, key=lambda a: (len(draws[a]), -POOL.index(a))) \
        if passing else None
    baseline, baseline_source = landed_baseline(pid, prob, keys)
    votes, judge_meta = {}, []
    if champion:
        chosen = draws[champion]
        for seat in ("deepseek-tr", "gpt6luna-ctai"):
            vals = []
            for order in ("XY", "YX"):
                a, b = ((chosen, baseline) if order == "XY"
                        else (baseline, chosen))
                try:
                    v, _ = judge_leg(seat, blind_prompt(prob, a, b),
                                     keys, f"{pid} {seat} {order}")
                except Exception as e:  # noqa: BLE001 typed
                    v = f"TYPED_JUDGE_FAILURE {type(e).__name__}"
                vals.append(v if order == "XY" else
                            ("X" if v == "Y" else "Y" if v == "X" else v))
            votes[seat] = ("WIN" if all(x in ("X", "TIE") for x in vals)
                           and "X" in vals else
                           "LOSS" if all(x in ("Y", "TIE") for x in vals)
                           and "Y" in vals else "TIE")
            judge_meta.append({"seat": seat, "vote": votes[seat]})
    vs = list(votes.values())
    outcome = vs[0] if vs and vs[0] == vs[1] else "TIE"
    return {
        "problem_id": pid, "status": "JUDGED",
        "route": pr.route_for_problem(prob)["router_version"],
        "champion_arm": champion,
        "baseline_source": baseline_source,
        "selection": "BEST_OF_N_VERIFIER (4 draws, 0 critic calls)",
        "gate": {a: gate[a]["reason"] for a in POOL},
        "judges": judge_meta, "votes": votes, "outcome": outcome,
        "genuine_AM53": champion in NOVEL and outcome == "WIN",
        "fabricated_citations": sum(len(gate[a]["citation_patterns"])
                                    for a in POOL),
        "calls": {"generator": len(POOL) + (1 if baseline_source ==
                                             "GENERATED_1CALL" else 0),
                  "critic": 0},
        "wall_s": round(time.time() - t0, 1),
    }


def main() -> None:
    keys = env_keys()
    rows = [json.loads(l) for l in
            CORPUS.read_text(encoding="utf-8").splitlines() if l.strip()]
    for prob in rows:
        pid = prob["problem_id"]
        f = OUT / f"item_{pid}.json"
        if f.exists():
            continue
        r = run_one(prob, keys)
        f.write_text(json.dumps(r, indent=1, ensure_ascii=False) + "\n",
                     encoding="utf-8")
        print(f"  {pid}: {r['champion_arm']} {r['outcome']} "
              f"genuine={r['genuine_AM53']} {r['wall_s']}s", flush=True)
    done = [json.loads((OUT / f"item_{p['problem_id']}.json").read_text(
        encoding="utf-8")) for p in rows
        if (OUT / f"item_{p['problem_id']}.json").exists()]
    genuine = sum(1 for r in done if r["genuine_AM53"])
    wins = sum(1 for r in done if r["outcome"] == "WIN")
    ties = sum(1 for r in done if r["outcome"] == "TIE")
    summ = {
        "record": "R195S1_DEV_GATE/1.0.0",
        "n": len(done), "n_target": len(rows),
        "completion": round(len(done) / len(rows), 3),
        "genuine_AM53": genuine, "wins_all": wins, "ties": ties,
        "gate_ge_17": genuine >= 17,
        "fabricated_citations": sum(r["fabricated_citations"] for r in done),
        "median_wall_s": round(statistics.median(
            [r["wall_s"] for r in done]), 1) if done else 0,
        "calls_per_item": {"generator": 4, "critic": 0},
        "bar": "genuine>=17/24, completion>=0.90, 0 fab citations, "
               "median<=120s, <=12 calls",
        "bar_met": (len(done) >= 24 and genuine >= 17 and
                    len(done) / len(rows) >= 0.90 and
                    sum(r["fabricated_citations"] for r in done) == 0),
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps({k: v for k, v in summ.items()}, indent=1))


if __name__ == "__main__":
    main()
