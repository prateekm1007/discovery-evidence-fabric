#!/usr/bin/env python3
"""r196s1_judge_control.py — owner D1: judge DISCRIMINATION control.

An all-TIE DEV result is only interpretable if the two-family judge can
separate a known-win pair from a known-tie pair. Pairs are built from
the committed judge_calibration.json good/bad answers (no hand-written
fixtures): known-win = (good, bad) for the same problem; known-tie =
two good answers for DIFFERENT problems (both sound, neither dominates).

Verdict is blind + order-swapped (XY/YX) on both live families. AUC is
computed from a 3-level score: X=1, TIE=0.5, Y=0, with position flipped
back to the candidate's slot. Gate: AUC >= 0.80 on the control set.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import (  # noqa: E402
    agnes, blind_prompt, env_keys, judge_leg,
)


def verdict_from_text(txt: str) -> str | None:
    up = (txt or "").upper()
    return ("X" if "VERDICT: X" in up else
            "Y" if "VERDICT: Y" in up else
            "TIE" if "VERDICT: TIE" in up else None)

OUT = REPO / "eval" / "r196s1_judge_control"
OUT.mkdir(exist_ok=True)
CAL = REPO / "eval" / "judge_calibration.json"
_DEFAULT_SEATS = ("deepseek-tr", "gpt6luna-ctai")


def blind_prompt_strict_tie(p, a, b) -> str:
    """R198 instrument repair: the tie arm of blind_prompt was too weak
    for the agnes seat (it never emitted TIE). This restates the SAME
    judging task with an explicit, symmetric tie rule; it does not
    lower any gate and is calibrated before use on the control pairs."""
    return blind_prompt(p, a, b).replace(
        "Answer in EXACTLY this format:\nVERDICT: X|Y|TIE\n",
        "If neither proposal clearly dominates on BOTH physical "
        "soundness and genuine mechanism novelty, answer TIE. "
        "Answer in EXACTLY this format:\nVERDICT: X|Y|TIE\n")


def _leg(seat, prompt, keys, tag):
    """One judge vote. 'agnes-judge' is the R198 alternate-generator
    cross-check: agnes serves as a JUDGE only while the generator is a
    different family (R198 D1), never in the same run as its own output."""
    if seat == "agnes-judge":
        return verdict_from_text(agnes(prompt, keys, what=tag)) or \
            "TYPED_JUDGE_FAILURE unparseable"
    return judge_leg(seat, prompt, keys, tag)[0]


def build_pairs() -> list:
    rows = json.loads(CAL.read_text(encoding="utf-8"))
    good = [r for r in rows if r.get("good_answer")]
    bad = [r for r in rows if r.get("bad_answer")]
    wins = [(f"KW-{i:02d}", g["good_answer"], b["bad_answer"])
            for i, (g, b) in enumerate(zip(good, bad), 1)][:8]
    ties = [(f"KT-{i:02d}", good[i]["good_answer"],
             good[i + 8]["good_answer"])
            for i in range(8)]
    return wins + ties


def flip(v: str) -> str:
    return ("X" if v == "Y" else "Y" if v == "X" else v)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seats", default=",".join(_DEFAULT_SEATS),
                    help="comma-separated judge seats; include "
                         "agnes-judge for the R198 alternate-generator "
                         "cross-check")
    ap.add_argument("--tag", default="default",
                    help="output filename tag (e.g. agnes-judge)")
    ap.add_argument("--strict-tie", action="store_true",
                    help="use the symmetric tie rule (instrument repair, "
                         "calibrated before use on the control pairs)")
    args = ap.parse_args()
    seats = tuple(s.strip() for s in args.seats.split(",") if s.strip())
    prompt_fn = blind_prompt_strict_tie if args.strict_tie else blind_prompt
    keys = env_keys()
    pairs = build_pairs()
    outf = OUT / f"legs{('_' + args.tag) if args.tag != 'default' else ''}.jsonl"
    done = {}
    if outf.exists():
        for line in outf.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                done[(d["pair_id"], d["seat"], d["order"])] = d
    for pid, a, b in pairs:
        for seat in seats:
            for order in ("XY", "YX"):
                k = (pid, seat, order)
                if k in done and done[k].get("verdict"):
                    continue
                x, y = (a, b) if order == "XY" else (b, a)
                try:
                    v = _leg(seat, prompt_fn(
                        "Same engineering problem; pick the stronger "
                        "mechanism proposal.", x, y), keys,
                        f"control {pid} {seat} {order}")
                except Exception as e:  # noqa: BLE001 typed, no re-roll
                    v = f"TYPED_FAILURE {type(e).__name__}"
                rec = {"pair_id": pid, "seat": seat, "order": order,
                       "verdict": v, "expected": ("WIN" if pid.startswith(
                           "KW") else "TIE")}
                with outf.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                done[k] = rec
    # Tally: a pair's candidate score = mean over seats/orders of
    # 1 (its own slot wins), 0.5 (tie), 0 (loses).
    legs = list(done.values())
    per_pair: dict = {}
    for rec in legs:
        s = rec["verdict"]
        if s not in ("X", "Y", "TIE"):
            continue
        score = (1.0 if s == "X" else 0.0 if s == "Y" else 0.5)
        if rec["order"] == "YX":
            score = 1.0 - score
        per_pair.setdefault(rec["pair_id"], []).append(score)
    wins = [v for k, v in per_pair.items() if k.startswith("KW")]
    ties = [v for k, v in per_pair.items() if k.startswith("KT")]
    mw = [sum(v) / len(v) for v in wins]
    mt = [sum(v) / len(v) for v in ties]
    # Mann-Whitney AUC of a random known-win score > random known-tie.
    num = sum((1.0 if a > b else 0.5 if a == b else 0.0)
              for a in mw for b in mt)
    auc = num / (len(mw) * len(mt)) if mw and mt else 0.0
    summary = {
        "record": "R196S1_JUDGE_CONTROL/1.0.0 (R198 seat variant)",
        "seats": list(seats),
        "n_known_win": len(mw), "n_known_tie": len(mt),
        "mean_known_win_score": round(sum(mw) / len(mw), 3) if mw else 0,
        "mean_known_tie_score": round(sum(mt) / len(mt), 3) if mt else 0,
        "auc": round(auc, 3),
        "gate_auc_min": 0.80,
        "gate_met": auc >= 0.80,
        "note": "AUC<0.80 => any all-TIE DEV result is untrustworthy; "
                "repair the instrument before a gate claim (Art. 2/19)",
    }
    (OUT / f"SUMMARY{('_' + args.tag) if args.tag != 'default' else ''}.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
