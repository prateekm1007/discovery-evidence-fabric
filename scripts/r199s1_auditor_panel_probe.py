#!/usr/bin/env python3
"""r199s1_auditor_panel_probe.py — owner D1/D2 unblock.

Generator: gpt-6-luna@ctai OR deepseek@tokenrouter (typed alternate).
Machine judge: deepseek (for gpt) or ctai (for deepseek). The auditor
(Claude/Anthropic) supplies the SECOND leg externally on the committed
texts; this script never fabricates or substitutes that leg.

Commits, per item: all 4 strategy draws + 4 compute-matched baseline
draws (FULL TEXT), verifier gate, champion, baseline pick, and the
machine judge's blind order-swapped verdict. Also commits the KW/KT
win/tie control PAIR TEXTS for the auditor's AUC control.

Summary is typed PENDING_AUDITOR — no genuine-win claim until both legs
land. No GPU rental; judge-queue seats only.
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
    blind_prompt, env_keys, judge_leg, plain_prompt, verify,
)
from r176_invention_run import strat_prompts  # noqa: E402
from discovery_fabric.engine import route_adapter as ra  # noqa: E402
from discovery_fabric.engine import auditor_panel as ap  # noqa: E402

CORPUS = REPO / "eval" / "r176_invention_corpus" / "items.jsonl"
CALIB = REPO / "eval" / "judge_calibration.json"
POOL = ("departure", "relaxation", "contradiction", "plain")
NOVEL = ("departure", "relaxation", "contradiction")


def generate(prompt: str) -> str:
    # R202S1 transport fix (typed, no prompt change): the ctai gpt-6-luna
    # seat burns ~1.5-2k completion tokens on invisible reasoning before
    # any visible content at strat-prompt scale — max_tokens=3000 yields
    # finish=length with ZERO content (the r201s2-measured class; the API
    # ignores reasoning_effort/thinking knobs — verified identical usage
    # with and without). max_tokens=4000 measured: finish=stop, 2044
    # visible chars on the same strat prompt. deepseek-tr unaffected.
    mt = 4000 if GEN == "gpt6luna-ctai" else 3000
    return ra.alternate_generator_chat(
        [{"role": "user", "content": prompt}], GEN, max_tokens=mt)["content"]


def machine_verdict(prob: dict, a: str, b: str, keys: dict,
                    tag: str) -> str:
    vals = []
    for order in ("XY", "YX"):
        x, y = (a, b) if order == "XY" else (b, a)
        try:
            v = judge_leg(MACHINE, blind_prompt(prob, x, y), keys,
                          f"{tag} {order}")
        except Exception as e:  # noqa: BLE001 typed, no re-roll
            v = f"TYPED_FAILURE {type(e).__name__}"
        vals.append(v if order == "XY" else
                    ("X" if v == "Y" else "Y" if v == "X" else v))
    return ("WIN" if all(x in ("X", "TIE") for x in vals) and "X" in vals
            else "LOSS" if all(x in ("Y", "TIE") for x in vals)
            and "Y" in vals else "TIE")


def run_one(prob: dict, keys: dict) -> dict:
    pid = prob["problem_id"]
    t0 = time.time()
    prompts = strat_prompts(prob)
    draws, gate = {}, {}
    for arm in POOL:
        try:
            draws[arm] = generate(prompts[arm])
        except Exception as e:  # noqa: BLE001
            draws[arm] = f"TYPED_GEN_FAILURE {type(e).__name__}"
        gate[arm] = verify(draws[arm])
    base_draws, base_gate = {}, {}
    for i in range(4):
        try:
            base_draws[i] = generate(plain_prompt(prob))
        except Exception as e:  # noqa: BLE001
            base_draws[i] = f"TYPED_GEN_FAILURE {type(e).__name__}"
        base_gate[i] = verify(base_draws[i])
    passing = [a for a in POOL if gate[a]["ok"]
               and not str(draws[a]).startswith("TYPED_GEN_FAILURE")]
    champ = max(passing, key=lambda a: (len(draws[a]), -POOL.index(a))) \
        if passing else None
    bpass = [i for i in range(4) if base_gate[i]["ok"]]
    bchamp = max(bpass, key=lambda i: (len(base_draws[i]), -i)) \
        if bpass else None
    machine = None
    panel = None
    if champ is not None and bchamp is not None:
        machine = machine_verdict(prob, draws[champ], base_draws[bchamp],
                                  keys, pid)
        panel = ap.panel_record(pid, ra.ALTERNATE_GENERATORS[GEN]["family"],
                                MACHINE, machine, None)
    return {
        "problem_id": pid, "status": "JUDGED_PENDING_AUDITOR",
        "generator_family": ra.ALTERNATE_GENERATORS[GEN]["family"],
        "generator_model": ra.ALTERNATE_GENERATORS[GEN]["model"],
        "machine_judge_seat": MACHINE,
        "draws": draws, "baseline_draws": base_draws,
        "gate": {a: gate[a]["reason"] for a in POOL},
        "champion_arm": champ, "baseline_pick": bchamp,
        "panel": panel, "machine_verdict": machine,
        "candidate_for_genuine": champ in NOVEL and machine == "WIN",
        "calls": {"generator": 8, "critic": 0},
        "wall_s": round(time.time() - t0, 1),
    }


def main() -> None:
    global OUT, GEN, MACHINE
    ap_ = argparse.ArgumentParser()
    ap_.add_argument("--generator", required=True)
    ap_.add_argument("--machine-judge", required=True)
    ap_.add_argument("--tag", required=True)
    ap_.add_argument("--n", type=int, default=8)
    args = ap_.parse_args()
    GEN, MACHINE = args.generator, args.machine_judge
    OUT = REPO / "eval" / args.tag
    OUT.mkdir(exist_ok=True)
    if GEN not in ra.ALTERNATE_GENERATORS:
        raise SystemExit(f"unknown generator {GEN}")
    fam_check = ra.judge_family_check(ra.ALTERNATE_GENERATORS[GEN]["family"],
                                      [ap.JUDGE_FAMILIES.get(MACHINE, MACHINE),
                                       "anthropic"])
    if not fam_check["ok"]:
        raise SystemExit(f"Art.26 family check failed: {fam_check}")
    rows = [json.loads(l) for l in
            CORPUS.read_text(encoding="utf-8").splitlines()
            if l.strip()][:args.n]
    keys = env_keys()

    # KW/KT control pair TEXTS for the auditor's own win/tie control.
    calib = json.loads(CALIB.read_text(encoding="utf-8"))
    controls = ap.build_win_tie_controls(calib, n_each=6)
    (OUT / "control_pairs.json").write_text(
        json.dumps({"record": ap.AUDITOR_PANEL_VERSION, "pairs": controls},
                   indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    todo = [p for p in rows if not (OUT / f"item_{p['problem_id']}.json")
            .exists()]
    from concurrent.futures import ThreadPoolExecutor
    def one(prob):
        r = run_one(prob, keys)
        (OUT / f"item_{prob['problem_id']}.json").write_text(
            json.dumps(r, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8")
        print(f"  {prob['problem_id']}: {r['champion_arm']} "
              f"machine={r['machine_verdict']} "
              f"cand={r['candidate_for_genuine']} {r['wall_s']}s",
              flush=True)
    with ThreadPoolExecutor(max_workers=2) as ex:
        list(ex.map(one, todo))

    done = [json.loads((OUT / f"item_{p['problem_id']}.json").read_text(
        encoding="utf-8")) for p in rows
        if (OUT / f"item_{p['problem_id']}.json").exists()]
    summary = {
        "record": "R199S1_AUDITOR_PANEL_PROBE/1.0.0",
        "generator": ra.ALTERNATE_GENERATORS[GEN]["family"],
        "machine_judge": MACHINE,
        "auditor_leg": "anthropic (Claude) — PENDING, supplied externally",
        "art26_family_check": fam_check,
        "n": len(done),
        "machine_wins": sum(1 for r in done if r["machine_verdict"] == "WIN"),
        "candidate_genuine": sum(1 for r in done
                                 if r["candidate_for_genuine"]),
        "median_wall_s": round(statistics.median(
            [r["wall_s"] for r in done]), 1) if done else 0,
        "panel_complete": 0,
        "genuine_AM53": None,
        "status": "PENDING_AUDITOR — no two-family verdict until the "
                  "Anthropic leg lands on the committed texts",
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
