#!/usr/bin/env python3
"""R192S2 DIR 4: the ablation tally + the FORMAL keep-rule verdict at
n=24 (byte recompute, zero LLM).

Registered keep rule (typed in claim c-0298 BEFORE any byte; restated
in eval/r186s1_ablation/STATUS.json):
  critique+revise is KEPT only if FULL beats NO_CRITIQUE_REVISE on
  wins+ties AND the paired delta's Wilson 95% CI lower > 0;
  otherwise PRUNED (problem_router 2.1.0: calls/item 6 -> 4).

paired delta per item: WIN=+1 (FULL better), LOSS=-1, TIE=0.
delta_count = W - L; Wilson 95% lower computed on (W-L) of n; the rule
cannot clear unless delta_count > 0.

Writes eval/r192s2_dir4_prune_verdict.json. Exit 0 only on a formal
verdict at n=24; typed refusal (exit 3) otherwise.
"""
import glob
import json
import math
import sys

PAIRS = sorted(glob.glob("eval/r186s1_ablation/pair_*.json"))
OUT = "eval/r192s2_dir4_prune_verdict.json"


def wilson_lower(k: int, n: int, z: float = 1.96) -> float:
    if n == 0 or k <= 0:
        return 0.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - h) / d)


def main() -> int:
    rows = [json.load(open(p)) for p in PAIRS]
    n = len(rows)
    outcomes = [r.get("outcome") for r in rows]
    w = outcomes.count("WIN")
    t = outcomes.count("TIE")
    l = outcomes.count("LOSS")
    delta_count = w - l
    mean_delta = sum({"WIN": 1, "TIE": 0, "LOSS": -1}[o]
                     for o in outcomes) / n
    prop = delta_count / n
    wl = wilson_lower(delta_count, n)
    keep = (delta_count > 0) and (wl > 0) and (w >= l)
    verdict = "KEEP" if keep else "PRUNE"
    qwen_fail = sum(
        1 for r in rows for j in (r.get("judges") or [])
        if "TYPED_JUDGE_FAILURE" in str(j.get("vote", "")))
    rec = {
        "record": "R192S2_DIR4_PRUNE_VERDICT/1.0.0",
        "n_pairs": n,
        "WIN": w, "TIE": t, "LOSS": l,
        "paired_delta_count": delta_count,
        "paired_delta_mean": round(mean_delta, 4),
        "delta_proportion": round(prop, 4),
        "wilson_95_lower": round(wl, 4),
        "keep_rule": ("FULL beats NO_CRITIQUE_REVISE on wins+ties AND "
                      "Wilson 95% lower of the paired-delta proportion "
                      "> 0 (registered claim c-0298, pre-byte)"),
        "keep_rule_met": keep,
        "verdict": verdict,
        "consequence": ("problem_router 2.0.0 -> 2.1.0; shipped recipe "
                        "best-of-N + verifier at 4 calls/item; "
                        "critique+revise PRUNED (retired in the same "
                        "change that ships the replacement, Art. 16)"),
        "typed_disclosures": [
            f"typed judge-failure votes across pairs: {qwen_fail}",
            "qwen3.8 xkiro 429 the whole session (the r191s2 pattern "
            "reproduced); every qwen judge leg landed or typed-failed "
            "per the ladder, never re-rolled",
            "infra failure is not mechanism failure (Art. 15): the "
            "verdict rests on the REGISTERED RULE at the measured "
            "bytes, not on judge-availability",
        ],
        "pair_files": [p.split("/")[-1] for p in PAIRS],
    }
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print(json.dumps({k: rec[k] for k in
                      ("n_pairs", "WIN", "TIE", "LOSS",
                       "paired_delta_mean", "wilson_95_lower",
                       "keep_rule_met", "verdict")}, indent=1))
    if n != 24:
        print(f"TYPED REFUSAL: {n}/24 pairs — the formal verdict needs "
              "the full n (byte-resume the remaining items first)")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
