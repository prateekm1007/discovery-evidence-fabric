#!/usr/bin/env python3
"""R204S1 D3 evidence extraction: measure WHERE the 24/24 TIE pattern
comes from in the committed r203s1_dev_gate item bytes.

Measures, per item, from the committed JSONs (no re-generation):
  * machine verdict + both order legs (XY/YX)
  * text-shape deltas: strategy vs baseline arm — length, structure,
    numeric-parameter counts, section-coverage
  * judge-callable signal: how many numeric/structural tokens differ
  * physics roles per arm

Output: eval/r203s1_tie_evidence.json (consumed by the analysis doc).
"""
import json
import re
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GATE = REPO / "eval" / "r203s1_dev_gate"
OUT = REPO / "eval" / "r203s1_tie_evidence.json"

NUM = re.compile(r"\d+\.?\d*")
SECTIONS = ("mechanism", "physics", "design", "falsification",
            "constraint", "test", "parameter")

# Mechanism-convergence lexicon (38 terms). Born in the r204s1 inline
# probe, NOT committed at first — the r204s2 verifier's Art. 1 finding
# (c-0323): the quoted Jaccard values were not byte-verifiable. Now
# committed here and in scripts/r204s2_verify.py (which carries a
# NEUTRAL lexicon of its own); the canonical values quoted in the
# analysis doc are THIS script's, and the doc carries the correction
# note with both lexicons' numbers.
MECH_LEXICON = (
    "mediator", "shuttle", "diffusion", "phonon", "scatter", "porosity",
    "graft", "vascular", "channel", "network", "percolation", "substrate",
    "anion", "intercalat", "catalyst", "electrode", "thermal", "interface",
    "gradient", "dopant", "defect", "mesopor", "hierarch", "band",
    "carrier", "couple", "redox", "deposit", "evolution", "kinetic",
    "stoichiom", "convect", "radiat", "conduct", "insulat", "absorpt",
    "emissiv",
)


def mech_jaccard(a: str, b: str):
    """Jaccard overlap of lexicon terms present in two texts."""
    def terms(t):
        tl = t.lower()
        return {m for m in MECH_LEXICON if m in tl}
    A, B = terms(a), terms(b)
    if not A and not B:
        return None
    return len(A & B) / len(A | B)


def text_stats(t: str) -> dict:
    if not t or not isinstance(t, str):
        return {"chars": 0, "words": 0, "numbers": 0, "sections": 0,
                "numbers_list": []}
    numbers = NUM.findall(t)
    return {
        "chars": len(t),
        "words": len(t.split()),
        "numbers": len(numbers),
        "sections": sum(1 for s in SECTIONS if s in t.lower()),
        "numbers_list": numbers,
    }


def main() -> int:
    items = sorted(GATE.glob("item_*.json"))
    rows = []
    for f in items:
        d = json.loads(f.read_text(encoding="utf-8"))
        pid = d.get("problem_id") or f.stem

        # schema per r203s1: champion_arm names the winning strategy draw
        # in draws{}; baseline_pick indexes baseline_draws{}
        champ = d.get("champion_arm")
        strat = d.get("draws", {}).get(champ, "")
        bp = d.get("baseline_pick")
        base = d.get("baseline_draws", {}).get(str(bp), "")
        s_stats = text_stats(strat)
        b_stats = text_stats(base)

        # numeric-overlap: which strategy numbers appear in baseline
        sset, bset = set(s_stats["numbers_list"]), set(b_stats["numbers_list"])
        shared = sset & bset if sset and bset else set()

        # mechanism-convergence (committed lexicon; see MECH_LEXICON note)
        others = [k for k in d.get("baseline_draws", {})
                  if str(k) != str(d.get("baseline_pick"))]
        j_paired = mech_jaccard(strat, base)
        j_ctrl = None
        if others:
            mid = others[len(others) // 2]
            j_ctrl = mech_jaccard(strat, str(
                d["baseline_draws"].get(mid, "")))

        row = {
            "item": pid,
            "verdict": d.get("machine_verdict"),
            "champion_arm": champ,
            "machine_leg": (d.get("panel", {}).get("legs", {})
                            .get("machine", {}).get("verdict")),
            "auditor_leg": (d.get("panel", {}).get("legs", {})
                            .get("auditor", {}).get("verdict")),
            "strat_chars": s_stats["chars"],
            "base_chars": b_stats["chars"],
            "char_ratio": round(s_stats["chars"] / b_stats["chars"], 2)
            if b_stats["chars"] else None,
            "strat_numbers": s_stats["numbers"],
            "base_numbers": b_stats["numbers"],
            "shared_numbers": len(shared),
            "strat_sections": s_stats["sections"],
            "base_sections": b_stats["sections"],
            "physics_role": (d.get("physics_role_record", {})
                             .get("physics_role")),
            "mech_jaccard_paired": round(j_paired, 3)
            if j_paired is not None else None,
            "mech_jaccard_control": round(j_ctrl, 3)
            if j_ctrl is not None else None,
        }
        rows.append(row)

    # aggregate the TIE-relevant pattern
    ratios = [r["char_ratio"] for r in rows if r["char_ratio"]]
    num_delta = [r["strat_numbers"] - r["base_numbers"] for r in rows]
    shared_frac = [r["shared_numbers"] / r["strat_numbers"]
                   for r in rows if r["strat_numbers"]]
    jp = [r["mech_jaccard_paired"] for r in rows
          if r["mech_jaccard_paired"] is not None]
    jc = [r["mech_jaccard_control"] for r in rows
          if r["mech_jaccard_control"] is not None]

    summary = {
        "n": len(rows),
        "verdicts": {v: sum(1 for r in rows if r["verdict"] == v)
                     for v in {r["verdict"] for r in rows}},
        "char_ratio": {
            "median": round(statistics.median(ratios), 2) if ratios else None,
            "min": round(min(ratios), 2) if ratios else None,
            "max": round(max(ratios), 2) if ratios else None,
        },
        "numeric_param_delta_median": round(statistics.median(num_delta), 1)
        if num_delta else None,
        "shared_number_fraction_median": round(
            statistics.median(shared_frac), 2) if shared_frac else None,
        "items_with_fewer_strat_numbers": sum(1 for x in num_delta if x < 0),
        "mech_jaccard_paired_median": round(statistics.median(jp), 3)
        if jp else None,
        "mech_jaccard_control_median": round(statistics.median(jc), 3)
        if jc else None,
        "mech_jaccard_note": (
            "committed 38-term lexicon (MECH_LEXICON in this script); "
            "the r204s2 verifier's NEUTRAL lexicon "
            "(scripts/r204s2_verify.py) gives 0.333/0.286 — the "
            "convergence DIRECTION (paired > control, both mid-range) "
            "reproduces under both lexicons"),
        "schema_note": "fields auto-detected from the committed item JSONs; "
                       "empty arm fields are recorded as 0-char and flagged "
                       "below, never guessed",
    }
    missing = [r["item"] for r in rows if not r["strat_chars"]
               or not r["base_chars"]]
    if missing:
        summary["arm_text_missing_on"] = missing

    OUT.write_text(json.dumps(
        {"record": "R203S1_TIE_EVIDENCE/1.0.0",
         "source": "recomputed from eval/r203s1_dev_gate/item_*.json "
                   "committed bytes (no generation, no re-run)",
         "per_item": rows, "summary": summary},
        indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
