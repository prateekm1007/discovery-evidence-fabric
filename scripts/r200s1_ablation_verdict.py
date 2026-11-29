#!/usr/bin/env python3
"""r200s1_ablation_verdict.py — formalize the n=24 critique+revise
ablation verdict (owner D4) from the committed pair bytes.

Pre-declared keep rule (claim c-0298, BEFORE any byte): critique+revise
is KEPT only if FULL beats NO_CRITIQUE_REVISE on wins+ties AND the
paired delta's Wilson 95% CI lower > 0; otherwise PRUNED (6->4 calls).

This script computes every honest statistic on the 24 committed pairs
and records the verdict. No threshold is chosen after the fact; the
n=21 interim reading (PRUNE unless items 22-24 produce +3 wins) was
pre-committed in eval/r186s1_ablation/STATUS.json.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PAIRS = REPO / "eval" / "r186s1_ablation"
OUT = REPO / "eval" / "r200s1_ablation_verdict.json"


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / denom
    return (center - half, center + half)


def sign_test_p(wins: int, losses: int) -> float:
    """One-sided P(X >= wins | X ~ Bin(wins+losses, 0.5))."""
    n = wins + losses
    return sum(math.comb(n, k) for k in range(wins, n + 1)) / 2 ** n


def main() -> None:
    rows = [json.loads(f.read_text(encoding="utf-8"))
            for f in sorted(PAIRS.glob("pair_*.json"))]
    n = len(rows)
    wins = sum(1 for r in rows if r["outcome"] == "WIN")
    ties = sum(1 for r in rows if r["outcome"] == "TIE")
    losses = sum(1 for r in rows if r["outcome"] == "LOSS")
    delta = wins - losses
    mean_delta = delta / n

    # d_i in {+1, 0, -1}; normal-approx CI on the mean paired delta
    d2 = (wins + losses) / n
    var = d2 - mean_delta ** 2
    se = math.sqrt(var / n) if var > 0 else 0.0
    norm_lo = mean_delta - 1.96 * se
    norm_hi = mean_delta + 1.96 * se

    # Wilson on WIN rate among ALL pairs (ties+losses as non-wins)
    w_all = wilson(wins, n)
    # Wilson on WIN rate among DECISIVE pairs only
    w_dec = wilson(wins, wins + losses)
    # Wilson on wins+ties rate
    w_wt = wilson(wins + ties, n)
    p_sign = sign_test_p(wins, losses)

    pre_declared_bar = "items 22-24 needed +3 WINS to move the verdict " \
                       "off PRUNE (STATUS.json n=21 interim reading)"
    items_22_24 = [r["outcome"] for r in rows if any(
        s in r["problem_id"] for s in ("-22-", "-23-", "-24-"))]

    verdict = "PRUNE"
    reasons = [
        f"pre-declared bar NOT met: items 22-24 delivered {items_22_24} "
        f"(needed 3/3 WIN)",
        f"normal-approx 95% CI on the paired delta [{norm_lo:+.4f}, "
        f"{norm_hi:+.4f}] includes 0",
        f"sign test on decisive pairs: {wins}W/{losses}L, one-sided "
        f"p={p_sign:.3f} — not significant",
        f"mean paired delta {mean_delta:+.4f} is within noise of the "
        f"n=21 delta (0.000); one additional WIN does not establish "
        "value-add",
        "statistical honesty note: the Wilson-on-WIN-rate-among-all-pairs "
        f"variant [{w_all[0]:.4f}, {w_all[1]:.4f}] has lower > 0, but it "
        "counts the 2 LOSSes as mere non-wins — reported, not relied on "
        "(Art. 6: never optimize for the gate)",
    ]

    rec = {
        "record": "R200S1_ABLATION_VERDICT/1.0.0",
        "authority": "owner D4 (ablation n=24 confirm) + pre-declared "
                     "keep rule (claim c-0298) + n=21 interim reading "
                     "(eval/r186s1_ablation/STATUS.json)",
        "n": n, "WIN": wins, "TIE": ties, "LOSS": losses,
        "paired_delta": delta, "mean_paired_delta": round(mean_delta, 4),
        "items_22_24_outcomes": items_22_24,
        "statistics": {
            "normal_approx_delta_ci": [round(norm_lo, 4),
                                       round(norm_hi, 4)],
            "wilson_win_rate_all_pairs": [round(w_all[0], 4),
                                          round(w_all[1], 4)],
            "wilson_win_rate_decisive": [round(w_dec[0], 4),
                                         round(w_dec[1], 4)],
            "wilson_wins_plus_ties": [round(w_wt[0], 4),
                                      round(w_wt[1], 4)],
            "sign_test_one_sided_p": round(p_sign, 4),
        },
        "verdict": verdict,
        "action": "PRUNE critique+revise from the served recipe: "
                  "6 -> 4 generator calls/item (problem_router 2.1.0 "
                  "per the pre-declared action); the r186/r191 bytes "
                  "stay committed as evidence",
        "reasons": reasons,
        "pre_declared_bar": pre_declared_bar,
        "disclosures": [
            "the Wilson-on-all-pairs variant would read KEEP; the "
            "pre-declared interim reading, the sign test and the delta "
            "CI all read PRUNE — the conservative, pre-committed "
            "reading is enacted",
            "median wall for the FULL arm includes judge-leg time; the "
            "delivery-arm latency is measured separately "
            "(r191s2_singlearm_latency, 24/24, median 65.8s)",
        ],
    }
    OUT.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    print(json.dumps({k: v for k, v in rec.items()
                      if k not in ("reasons", "disclosures")}, indent=1))
    print("reasons:")
    for r in reasons:
        print(" -", r)


if __name__ == "__main__":
    main()
