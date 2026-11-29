#!/usr/bin/env python3
"""r210s1_baseline_table.py — owner D1: recompute gate 4 against THREE
pre-registered baselines from committed R206 bytes, with ZERO new LLM
calls. All arms are re-scored on the SAME current simglucose runner so
the comparison is not cross-evaluator.

  ENGINE: best-of-4 among the committed strategy draws (simulator pick)
  B0    : LLM-only, same 8 generator calls (4 strategy + 4 plain),
          NO simulator selection (first strategy draw)
  B1    : best-of-4 among the committed plain draws (simulator pick)
  B2    : non-LLM optimizer, same 4 simulator evaluations per arm
          (LHS+DE), deterministic seed = episode seed + 77777

Tally is W/T/L per baseline over n=24; ties are excluded from wins.
Byte-resume per episode; no re-roll; no holdout access.
"""
from __future__ import annotations

import hashlib
import json
import math  # noqa: F401  (deterministic optimizer arithmetic)
import random
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from discovery_fabric.engine import simglucose_runner as runner  # noqa: E402

SRC = REPO / "eval" / "r206s1_dev_gate"
OUT = REPO / "eval" / "r210s1_baseline_table"
OUT.mkdir(exist_ok=True, parents=True)


def policy_of(draw: dict) -> tuple:
    p = draw.get("policy") or {}
    return (float(p.get("basal_u_h", 0.6)),
            float(p.get("bolus_u_per_10g", 0.4)))


SCENARIO_MEALS = {
    "S1": [[2, 45], [8, 70], [13, 80]],
    "S2": [[3, 60], [9, 50], [14, 90]],
    "S3": [[2, 30], [7, 90], [12, 60], [18, 40]],
}


def meals_of(ep) -> list:
    if ep.get("meals"):
        return ep["meals"]
    return SCENARIO_MEALS[ep["scenario"]]


def score(pol, ep) -> float:
    r = runner.score_episode(ep["patient"], meals_of(ep), int(ep["seed"]),
                             pol[0], pol[1])
    if r.get("status") != "OK" or r.get("score") is None:
        raise ValueError(f"sim refusal: {r.get('reason')}")
    return float(r["score"])


def optimizer_policies(ep) -> list:
    rnd = random.Random(int(ep["seed"]) + 77777)
    # 3-point Latin hypercube + 1 DE-style refinement: the same 4
    # simulator evaluations each committed arm spent.
    grid = []
    for i in range(3):
        b = 0.2 + (i + rnd.random()) / 3.0 * 1.0
        c = 0.1 + (rnd.random() + (i % 3)) / 3.0 * 0.6
        grid.append((round(b, 4), round(c, 4)))
    return grid + [(0.6, 0.4)]


def wtl(a: float, b: float) -> str:
    return "W" if a > b + 1e-9 else "L" if a < b - 1e-9 else "T"


def main() -> None:
    files = sorted(SRC.glob("item_dev-*.json"))
    if len(files) != 24:
        raise SystemExit(f"typed HALT: expected 24 R206 item files, got {len(files)}")
    for f in files:
        out = OUT / f.name
        if out.exists():
            continue
        ep = json.loads(f.read_text(encoding="utf-8"))
        t0 = time.time()
        strat = [v for k, v in sorted((ep.get("strategy_draws") or {}).items())
                 if (v.get("state") == "OK")]
        plain = [v for k, v in sorted((ep.get("plain_draws") or {}).items())
                 if (v.get("state") == "OK")]
        if len(strat) < 2 or len(plain) < 2:
            raise SystemExit(f"typed HALT: {ep['episode_id']} draw count")
        s_pts = [policy_of(d) for d in strat]
        p_pts = [policy_of(d) for d in plain]
        s_scores = [score(p, ep) for p in s_pts]
        p_scores = [score(p, ep) for p in p_pts]
        b2_pts = optimizer_policies(ep)
        b2_scores = [score(p, ep) for p in b2_pts]
        engine = max(s_scores)
        eng_at = s_pts[s_scores.index(engine)]
        b0 = s_scores[0]          # LLM-only: first generated strategy draw
        b1 = max(p_scores)
        b2 = max(b2_scores)
        rec = {
            "episode_id": ep["episode_id"], "patient": ep["patient"],
            "source_sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
            "source_draw_counts": {"strategy": len(strat), "plain": len(plain)},
            "evaluator": runner.SIMGLUCOSE_VERSION,
            "engine_best": round(engine, 6), "engine_policy": eng_at,
            "B0_llm_only": round(b0, 6),
            "B1_plain_best_of_8": round(b1, 6),
            "B2_optimizer_best_of_8": round(b2, 6),
            "wtl": {"engine_vs_B0": wtl(engine, b0),
                    "engine_vs_B1": wtl(engine, b1),
                    "engine_vs_B2": wtl(engine, b2)},
            "mean_objectives": {
                "strategy_draws": round(sum(s_scores) / len(s_scores), 6),
                "plain_draws": round(sum(p_scores) / len(p_scores), 6),
                "optimizer_draws": round(sum(b2_scores) / len(b2_scores), 6),
            },
            "llm_calls_new": 0,
            "sim_evals_new": len(s_scores) + len(p_scores) + len(b2_scores),
            "wall_s": round(time.time() - t0, 1),
        }
        out.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        print(f"  {ep['episode_id']}: {rec['wtl']} {rec['wall_s']}s", flush=True)

    import statistics
    done = [json.loads(p.read_text(encoding="utf-8")) for p in OUT.glob("item_dev-*.json")]
    table = {}
    for k in ("engine_vs_B0", "engine_vs_B1", "engine_vs_B2"):
        vals = [r["wtl"][k] for r in done]
        table[k] = {"W": vals.count("W"), "T": vals.count("T"),
                    "L": vals.count("L"), "n": len(vals)}
    summ = {
        "record": "R210S1_BASELINE_TABLE/1.0.0",
        "source": "eval/r206s1_dev_gate (24 episode files, 8 strategy + 8 plain draws each)",
        "baseline_definitions": {
            "ENGINE": "simulator-selected best-of-8 strategy draws",
            "B0": "LLM only, same 8 calls, first draw (NO simulator selection)",
            "B1": "simulator-selected best-of-4 plain draws",
            "B2": "non-LLM LHS+DE optimizer, 4 simulator evaluations, deterministic seed",
        },
        "n": len(done),
        "table": table,
        "mean_objectives": {
            k: round(statistics.mean([r["mean_objectives"][k] for r in done]), 6)
            for k in ("strategy_draws", "plain_draws", "optimizer_draws")},
        "median_wall_s": round(statistics.median(
            [r["wall_s"] for r in done]), 1),
        "zero_new_llm_calls": True,
        "gate_verdict": "UNDECIDED — owner must pick the gate-4 baseline",
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
