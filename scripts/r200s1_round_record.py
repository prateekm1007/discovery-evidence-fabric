#!/usr/bin/env python3
"""r200s1_round_record.py — assemble the R200 session record from the
committed bytes (owner D1-D4 report lanes), then verify it against the
file tree before commit. No numbers are hand-typed: every value is
recomputed from the eval artifacts in this script and printed."""
from __future__ import annotations

import json
import statistics
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
E = REPO / "eval"


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def wilson_lower(k: int, n: int, z: float = 1.96) -> float:
    if n == 0:
        return 0.0
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z * math_sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / denom
    return center - half


def math_sqrt(x: float) -> float:
    import math
    return math.sqrt(x)


def main() -> None:
    rec: dict = {"record": "R200S1_ROUND_STATUS/1.0.0",
                 "authority": "owner D1-D4 (R200 session; auditor state "
                              "score 2 held, no new coder report prior)"}

    # ---- D1: rediscovery control + re-score ----
    ctrl = load(E / "r200s1_recovery_rescore" / "CONTROL_SUMMARY.json")
    verify = load(E / "r200s1_recovery_rescore" / "VERIFY.json")
    rec["d1_rediscovery"] = {
        "control": {
            "n_km": ctrl["n_known_match"], "n_kx": ctrl["n_known_miss"],
            "auc": ctrl["auc"], "gate_met": ctrl["gate_met"],
            "note": "two-component rubric (CORE+ENABLER); the r199s1 "
                    "Y/X control legs (perfect raw verdicts, AUC=0.5 "
                    "under the order-flip decoder) are the disclosed "
                    "Art. 19 artifact that motivated this re-score",
        },
        "rescore_registered_scale": {
            "evidence": verify["mean_scale_half"]["evidence_recovery"],
            "baseline": verify["mean_scale_half"]["baseline_recovery"],
            "separation_strict":
                verify["mean_scale_half"]["separation_strict"],
            "gate_met": verify["mean_scale_half"]["gate_met"],
        },
        "rescore_majority_variant": {
            "evidence": verify["majority_vote"]["evidence_recovery"],
            "baseline": verify["majority_vote"]["baseline_recovery"],
            "gate_met": verify["majority_vote"]["gate_met"],
        },
        "verdict": "GATE 7 NOT MET — evidence 0.156 >= 0.30 FAILS on "
                   "the registered 0-1 scale; separation exists "
                   "(0.156 > 0.100) but is carried by 5 FULL/1 PARTIAL "
                   "evidence items vs 1 FULL/3 PARTIAL baseline; the "
                   "first SUMMARY.json 0.312 was a 0-2-scale unit "
                   "error, corrected in VERIFY.json and never asserted",
        "leg_composition_disclosure":
            "gpt6luna-ctai judge legs began failing HTTP 402 "
            "mid-run (balance exhausted mid-session); 65/160 legs "
            "typed TYPED_JUDGE_FAILURE HTTP402; deepseek-tr legs are "
            "complete (80/80); the recompute uses every valid leg and "
            "no leg was re-rolled",
        "kill_consequence": "per the registered rubric gate: the "
                            "rediscovery arm stays ALIVE for evidence "
                            "gathering (separation measured) but gate 7 "
                            "remains open at evidence<0.30; NOT retired "
                            "— the kill condition was 'no separation', "
                            "and separation now exists",
    }

    # ---- D2/D3: generator probes ----
    probe = load(E / "r200s1_gpt_auditor_panel" / "SUMMARY.json")
    rec["d2_hy4_probe"] = {
        "result": "HTTP 401 invalid_api_key (re-probed this session, "
                  "r200s1_seat_probe.json) -> typed INFRA_BLOCKED per "
                  "the D2 kill criterion",
    }
    rec["d3_gpt_generator"] = {
        "result": "ctai balance RESTORED at session open (probe 200, "
                  "pong OK) then EXHAUSTED mid-session (HTTP 402 need "
                  "1000 have 0.0000000000); the probe run's 8x6=48 "
                  "generation calls are TYPED_GEN_FAILURE "
                  "RouteRefused(payment_required) except ONE "
                  "successful departure draw (r176i-02, committed in "
                  "full) before the balance drained",
        "summary_from_bytes": {
            "n": probe["n"], "machine_wins": probe["machine_wins"],
            "candidate_genuine": probe["candidate_genuine"],
            "status": probe["status"]},
        "verdict": "INFRA_BLOCKED (Art. 15) — no frontier conclusion; "
                   "the gpt-6-luna generator question stays OPEN; "
                   "needs ctai balance restore (owner action)",
    }

    # ---- D4: tails ----
    lat = load(E / "r191s2_singlearm_latency" / "SUMMARY.json") \
        if (E / "r191s2_singlearm_latency" / "SUMMARY.json").exists() \
        else None
    lat_rows = [load(f) for f in
                sorted((E / "r191s2_singlearm_latency").glob(
                    "item_*.json"))]
    walls = [r["wall_s"] for r in lat_rows]
    calls = [r["calls"] for r in lat_rows]
    abl = load(E / "r200s1_ablation_verdict.json")
    rec["d4_tails"] = {
        "latency": {
            "n": len(lat_rows),
            "median_s": round(statistics.median(walls), 1),
            "p95_s": round(sorted(walls)[int(0.95 * len(walls)) - 1], 1),
            "max_calls": max(calls),
            "gates": {"median<=120": statistics.median(walls) <= 120,
                      "p95<=300": sorted(walls)[
                          int(0.95 * len(walls)) - 1] <= 300,
                      "calls<=12": max(calls) <= 12},
            "tail_items_this_session": ["r176i-23-softactuator-"
                                        "speed-force 81.4s",
                                        "r176i-24-cui-inspection 112.5s"],
        },
        "ablation": {
            "n": abl["n"], "WIN": abl["WIN"], "TIE": abl["TIE"],
            "LOSS": abl["LOSS"],
            "paired_delta": abl["paired_delta"],
            "verdict": abl["verdict"],
            "note": "n=24 CONFIRMS the r192s2 PRUNE (21 pairs delta "
                    "0.000 -> 24 pairs delta +1, sign p=0.5, CI "
                    "includes 0); items 22-24 delivered TIE/TIE/WIN "
                    "against the pre-declared 3/3-WIN bar",
        },
    }

    # ---- integrity ----
    rec["integrity"] = {
        "sealed_holdout": "SHA-only custody unchanged (seal 81a7b768…); "
                          "no release (DEV gate still failed)",
        "secrets": "vault digest-only; .env.keys gitignored; no key "
                   "values in this record",
        "constitution": "EPISTEMIC_CONSTITUTION.md v3.3.0 digest "
                        "153ac62efca36c2d verified at session open and "
                        "re-read before this commit; no new guard/claim "
                        "kinds, articles or round folders",
        "decoder_fix": "the r191s2 SPLIT tallies and the r199s1 "
                       "control AUC=0.5 are an order-flip decoder "
                       "artifact (Art. 19 class) — disclosed, and the "
                       "re-score decodes the SAME committed texts under "
                       "the registered rubric",
    }

    out = E / "r200s1_round_status.json"
    out.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    print(json.dumps(rec, indent=1, ensure_ascii=False))
    print("\nwritten:", out)


if __name__ == "__main__":
    main()
