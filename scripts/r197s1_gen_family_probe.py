#!/usr/bin/env python3
"""r197s1_gen_family_probe.py — owner D1: generation-family capability
probe at matched budget (n>=8).

Generator = deepseek (typed alternate family via the engine transport);
judges = ctai gpt-6-luna + agnes, BOTH distinct from the generator and
from each other (Art. 26). Same 4+4 compute-matched protocol as
r196s1_dev_slice: 4 strategy draws + verifier pick for the pipeline,
4 independent single-shot draws + the same verifier pick for baseline.
GENUINE AM53 win = novel-strategy champion + blind WIN.

Byte-resume per item; no re-roll; no GPU rental; judge-queue seats only.
"""
from __future__ import annotations

import argparse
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
from discovery_fabric.engine import route_adapter as ra  # noqa: E402

OUT = REPO / "eval" / "r197s1_gen_family_probe"
CORPUS = REPO / "eval" / "r176_invention_corpus" / "items.jsonl"
GEN_FAMILY = "deepseek-tr"   # overridden by --generator in main()
POOL = ("departure", "relaxation", "contradiction", "plain")
NOVEL = ("departure", "relaxation", "contradiction")
N_SLICE = 8


def generate(prompt: str, keys: dict) -> str:
    r = ra.alternate_generator_chat(
        [{"role": "user", "content": prompt}], GEN_FAMILY,
        max_tokens=3000, api_key=None)
    return r["content"]


def judge(seat: str, prob: dict, a: str, b: str, keys: dict,
          tag: str) -> str:
    if seat == "gpt6luna-ctai":
        return judge_leg(seat, blind_prompt(prob, a, b), keys, tag)[0]
    # agnes judge leg: same blind prompt, typed parse, retry ladder.
    last = None
    for i in range(1, 5):
        try:
            txt = agnes(blind_prompt(prob, a, b), keys,
                        what=f"{tag} agnes-judge")
            up = txt.upper()
            v = ("X" if "VERDICT: X" in up else
                 "Y" if "VERDICT: Y" in up else
                 "TIE" if "VERDICT: TIE" in up else None)
            if v:
                return v
            last = RuntimeError("unparseable agnes judge verdict")
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def pick(draws: dict, gate: dict) -> str | None:
    passing = [a for a in draws if gate[a]["ok"]
               and not str(draws[a]).startswith("TYPED_GEN_FAILURE")]
    if not passing:
        return None
    return max(passing, key=lambda a: (len(draws[a]), -POOL.index(a)
                                       if a in POOL else 0))


def run_one(prob: dict, keys: dict) -> dict:
    pid = prob["problem_id"]
    t0 = time.time()
    prompts = strat_prompts(prob)
    draws, gate = {}, {}
    for arm in POOL:
        try:
            draws[arm] = generate(prompts[arm], keys)
        except Exception as e:  # noqa: BLE001 typed, no re-roll
            draws[arm] = f"TYPED_GEN_FAILURE {type(e).__name__}"
        gate[arm] = verify(draws[arm])
    base_draws, base_gate = {}, {}
    for i in range(4):
        try:
            base_draws[i] = generate(plain_prompt(prob), keys)
        except Exception as e:  # noqa: BLE001
            base_draws[i] = f"TYPED_GEN_FAILURE {type(e).__name__}"
        base_gate[i] = verify(base_draws[i])
    champ = pick(draws, gate)
    base_champ = pick(base_draws, base_gate)
    votes, jmeta = {}, []
    if champ is not None and base_champ is not None:
        for seat in ("gpt6luna-ctai", "agnes-judge"):
            vals = []
            for order in ("XY", "YX"):
                a, b = ((draws[champ], base_draws[base_champ])
                        if order == "XY" else
                        (base_draws[base_champ], draws[champ]))
                try:
                    v = judge(seat, prob, a, b, keys,
                              f"{pid} {seat} {order}")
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
        # R198: the FULL draw texts are committed, not just votes —
        # the auditor must be able to blind-read the champions.
        "draws": draws, "baseline_draws": baseline_draws,
        "generator_family": ra.ALTERNATE_GENERATORS[GEN_FAMILY]["family"],
        "champion_arm": champ, "baseline_pick": base_champ,
        "protocol": "compute-matched 4+4 draws, same verifier pick, "
                    "no soundness tie-break (check retired R196)",
        "votes": votes, "judges": jmeta, "outcome": outcome,
        "genuine_AM53": champ in NOVEL and outcome == "WIN",
        "calls": {"generator": 8, "critic": 0},
        "wall_s": round(time.time() - t0, 1),
    }


def main() -> None:
    global OUT, GEN_FAMILY
    ap = argparse.ArgumentParser()
    ap.add_argument("--generator", default="deepseek-tr",
                    help="typed alternate generator family key")
    ap.add_argument("--tag", default="r197s1_gen_family_probe",
                    help="output directory name under eval/")
    args = ap.parse_args()
    GEN_FAMILY = args.generator
    if GEN_FAMILY not in ra.ALTERNATE_GENERATORS:
        raise SystemExit(f"unknown generator family {GEN_FAMILY}")
    OUT = REPO / "eval" / args.tag
    OUT.mkdir(exist_ok=True)
    keys = env_keys()
    rows = [json.loads(l) for l in
            CORPUS.read_text(encoding="utf-8").splitlines()
            if l.strip()][:N_SLICE]
    todo = [p for p in rows if not (OUT / f"item_{p['problem_id']}.json")
            .exists()]

    def one(prob):
        pid = prob["problem_id"]
        r = run_one(prob, keys)
        (OUT / f"item_{pid}.json").write_text(
            json.dumps(r, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8")
        print(f"  {pid}: {r['champion_arm']} {r['outcome']} "
              f"genuine={r['genuine_AM53']} {r['wall_s']}s", flush=True)

    # Wall-time only: rows are independent (temperature 0, per-item
    # draws and per-item judge legs, byte-resume files). No shared
    # cache, no re-roll, no epistemic change.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as ex:
        list(ex.map(one, todo))
    done = [json.loads((OUT / f"item_{p['problem_id']}.json").read_text(
        encoding="utf-8")) for p in rows
        if (OUT / f"item_{p['problem_id']}.json").exists()]
    gen = sum(1 for r in done if r["genuine_AM53"])
    wins = sum(1 for r in done if r["outcome"] == "WIN")
    family_check = ra.judge_family_check(
        ra.ALTERNATE_GENERATORS[GEN_FAMILY]["family"],
        ["openai", "agnes"])
    summ = {
        "record": "R197S1_GEN_FAMILY_PROBE/1.0.0 (R198 seat variant)",
        "generator_family": ra.ALTERNATE_GENERATORS[GEN_FAMILY]["family"],
        "judge_families": ["openai (ctai)", "agnes"],
        "art26_family_check": family_check,
        "n": len(done), "n_target": len(rows),
        "genuine_AM53": gen, "wins_all": wins,
        "ties": sum(1 for r in done if r["outcome"] == "TIE"),
        "compute_matched": True,
        "median_wall_s": round(statistics.median(
            [r["wall_s"] for r in done]), 1) if done else 0,
        "accept": ">=1 genuine win -> scale recipe to n>=24",
        "accepted": gen >= 1,
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
