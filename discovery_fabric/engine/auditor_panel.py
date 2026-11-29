"""discovery_fabric/engine/auditor_panel.py — the typed artifact schema
for a machine+auditor two-family panel (R199, owner unblock).

The auditor (Claude/Anthropic) serves as the second judge family, so a
gpt-6-luna or deepseek generator can be judged without hy4 or GPU
rental. This module builds the WIN/TIE control pairs and panel records
from COMMITTED calibration bytes, and refuses to assert a verdict until
both legs are present. Zero LLM calls; no new claim/guard kind — it is
a custody/serialization utility for the existing Art. 26 panel.
"""
from __future__ import annotations

from typing import Any, Dict, List

AUDITOR_PANEL_VERSION = "auditor_panel/1.0.0"
JUDGE_FAMILIES = {
    "deepseek-tr": "deepseek",
    "gpt6luna-ctai": "openai",
    "auditor-claude": "anthropic",
    "agnes-judge": "agnes",
}


def build_win_tie_controls(rows: List[Dict[str, Any]],
                           n_each: int = 6) -> List[Dict[str, Any]]:
    """KW = (good, bad) for one problem; KT = two good answers from
    DIFFERENT problems. Full texts are carried so the auditor can
    blind-read the SAME bytes the machine leg saw."""
    good = [r for r in rows if r.get("good_answer")]
    bad = [r for r in rows if r.get("bad_answer")]
    out: List[Dict[str, Any]] = []
    for i in range(min(n_each, len(good), len(bad))):
        out.append({
            "pair_id": f"KW-{i:02d}", "kind": "KNOWN_WIN",
            "problem_id": good[i].get("problem_id", ""),
            "a_text": good[i]["good_answer"],
            "b_text": bad[i]["bad_answer"],
            "expected_candidate": "A",
        })
    for i in range(min(n_each, len(good) - n_each)):
        out.append({
            "pair_id": f"KT-{i:02d}", "kind": "KNOWN_TIE",
            "problem_id": good[i].get("problem_id", ""),
            "a_text": good[i]["good_answer"],
            "b_text": good[i + n_each]["good_answer"],
            "expected_candidate": "TIE",
        })
    return out


def control_auc(legs: List[Dict[str, Any]],
                pos_prefix: str, neg_prefix: str) -> Dict[str, Any]:
    """Mann-Whitney AUC of a control set from committed legs (R199 D1/D3).
    A leg is scored 1.0 for a candidate-side win, 0.5 for a tie/split,
    0.0 for a loss, with the order-swapped leg flipped back to the
    candidate's frame. Typed failures are EXCLUDED, never scored as 0.5.
    """
    per: Dict[str, List[float]] = {}
    for leg in legs:
        v = leg.get("verdict")
        if v not in ("X", "Y", "TIE"):
            continue
        score = 1.0 if v == "X" else 0.5 if v == "TIE" else 0.0
        if leg.get("order") == "YX":
            score = 1.0 - score
        per.setdefault(str(leg.get("pair_id")), []).append(score)
    pos = [sum(v) / len(v) for k, v in per.items()
           if str(k).startswith(pos_prefix) and v]
    neg = [sum(v) / len(v) for k, v in per.items()
           if str(k).startswith(neg_prefix) and v]
    auc = (sum(1.0 if a > b else 0.5 if a == b else 0.0
               for a in pos for b in neg) / (len(pos) * len(neg))
           if pos and neg else 0.0)
    return {
        "auc": round(auc, 3), "n_pos": len(pos), "n_neg": len(neg),
        "mean_pos": round(sum(pos) / len(pos), 3) if pos else 0.0,
        "mean_neg": round(sum(neg) / len(neg), 3) if neg else 0.0,
        "gate_auc_min": 0.80, "gate_met": auc >= 0.80 and bool(pos and neg),
    }


def recovery_fraction(labels: List[str]) -> Dict[str, Any]:
    """R199 D3 rubric arithmetic: FULL=1, PARTIAL=0.5, MISS=0.
    Separation is evidence>=0.30 AND strictly greater than baseline.
    This is the machine-readable form of the pre-registered rubric;
    it never promotes a SPLIT verdict to FULL."""
    weight = {"FULL": 1.0, "PARTIAL": 0.5, "MISS": 0.0}
    n = len(labels)
    frac = (sum(weight.get(str(x).upper(), 0.0) for x in labels) / n
            if n else 0.0)
    return {"n": n, "recovery": round(frac, 3)}


def separation_check(evidence: List[str], baseline: List[str]) -> Dict[str, Any]:
    e = recovery_fraction(evidence)
    b = recovery_fraction(baseline)
    ok = e["recovery"] >= 0.30 and e["recovery"] > b["recovery"]
    return {"evidence": e, "baseline": b,
            "separation": ok,
            "note": "evidence>=0.30 AND >baseline on N>=20; "
                    "else gate 7 open (no measured value-add)"}


def tally_panels(records: List[Dict[str, Any]], novel_arms: tuple,
                 status_field: str = "status") -> Dict[str, Any]:
    """Tally COMPLETE machine+auditor panels for an AM53 genuine-win
    gate. Only COMPLETE panels count; a PENDING_AUDITOR record is a
    typed absence, never a tie and never a win. Ties are excluded from
    the genuine count (the owner's bar counts WINS only)."""
    complete = [r for r in records if r.get(status_field) == "COMPLETE"]
    pending = [r for r in records if r.get(status_field) != "COMPLETE"]
    wins = sum(1 for r in complete if r.get("outcome") == "WIN")
    ties = sum(1 for r in complete if r.get("outcome") == "TIE")
    losses = sum(1 for r in complete if r.get("outcome") == "LOSS")
    genuine = sum(1 for r in complete
                  if r.get("outcome") == "WIN"
                  and r.get("champion_arm") in novel_arms)
    n = len(complete)
    return {
        "n_complete": n, "n_pending": len(pending),
        "wins": wins, "ties": ties, "losses": losses,
        "genuine_AM53": genuine,
        "completion": round(n / len(records), 3) if records else 0.0,
        "bar_ge_17": genuine >= 17,
        "integrity": "PENDING_AUDITOR never counted as TIE, WIN or LOSS",
    }


def panel_record(pair_id: str, generator_family: str,
                 machine_seat: str, machine_verdict: str,
                 auditor_verdict: str | None = None) -> Dict[str, Any]:
    """A panel verdict is NOT asserted until both legs land. A missing
    auditor leg stays typed PENDING_AUDITOR (Art. 3, never a silent
    single-family vote)."""
    gf = JUDGE_FAMILIES.get(machine_seat, machine_seat)
    af = JUDGE_FAMILIES["auditor-claude"]
    return {
        "pair_id": pair_id,
        "panel_version": AUDITOR_PANEL_VERSION,
        "generator_family": generator_family,
        "legs": {"machine": {"seat": machine_seat, "family": gf,
                             "verdict": machine_verdict},
                 "auditor": {"seat": "auditor-claude", "family": af,
                             "verdict": auditor_verdict}},
        "families_distinct": (gf != generator_family and af != generator_family
                              and gf != af),
        "status": ("COMPLETE" if auditor_verdict in ("X", "Y", "TIE")
                   else "PENDING_AUDITOR"),
    }
