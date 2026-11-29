#!/usr/bin/env python3
"""r201s2_bind_rates.py — owner R200 D3 (claims c-0307/c-0315): the
physics-binding ROLE GATE measured on FIVE REAL COMMITTED TEXTS.

Surface (Art. 22 real-bytes: committed real outputs, no hand-built
fixtures): the 5 r176 invention-run generation records
(gen_r176i-01..05, agnes-3.0-flash, committed bytes) — per item the
champion-class text is the DEPARTURE strategy candidate (the novel-
mechanism arm the genuine-win definition credits, AM53) with the
baseline_final as the sixth comparison row.

Metrics (pre-declared):
  bind-rate      = fraction of the 5 real texts whose OWN numbers bind
                   >=1 registry check (role physics_bound) — the gate's
                   coverage on real machine output;
  mis-bind-rate  = among ALL bound (check, kwarg, claim) triples across
                   the 5 texts, the fraction where the bound kwarg is
                   SEMANTICALLY UNRELATED to the claim's source context
                   — measured by the deterministic span-word test: the
                   claim's own sentence must contain a noun that names
                   the bound quantity's physical role (the INPUT_UNITS
                   kwarg name minus its unit suffix tokens), else the
                   bind is a DIMENSION-ONLY mis-bind (the honest typed
                   limitation BINDING_IS_DIMENSIONAL_ONLY, made
                   numerical here).

Both numbers are computed, never tuned; the mis-bind-rate gates
nothing by itself — it is the disclosed calibration of the role gate
(Art. 12: every attacker/critic is calibrated; sensitivity +
false-kill reported). Zero LLM, zero network, zero quota.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from discovery_fabric.engine.problem_router import (  # noqa: E402
    ROUTER_VERSION, physics_role_for_champion)
from discovery_fabric.engine.numeric_claims import (  # noqa: E402
    extract_numeric_claims)
from discovery_fabric.engine import onrow_physics as _orp  # noqa: E402
from discovery_fabric.engine import physics_checks as _pc  # noqa: E402

OUT = REPO / "eval" / "r201s2_bind_rates"
OUT.mkdir(exist_ok=True)
SRC = REPO / "eval" / "r176_invention_run"
N_ITEMS = 5
UNIT_TOKENS = {"deg", "c", "k", "f", "kpa", "mpa", "pa", "bar", "atm",
               "mm", "cm", "m", "km", "kg", "g", "mg", "s", "h", "hr",
               "day", "a", "v", "mv", "w", "kw", "j", "kj", "mol",
               "kmol", "l", "ml", "ph", "n", "mn", "s_m", "siemens",
               # bare direction/position tokens that name no physical
               # role by themselves (w_in_kg_kg -> 'in' is a flow
               # direction, not the quantity's name)
               "in", "out", "init", "initial", "prop", "proposed",
               "ref", "op", "1", "2", "3"}


def kwarg_role_words(check_id: str, kwarg: str) -> list:
    """The physical-role nouns of a kwarg name: strip the unit-suffix
    tokens the INPUT_UNITS convention appends (t1_degC -> t1;
    hardness_pa -> hardness; sliding_distance_m -> sliding distance)."""
    parts = re.split(r"[_\-]", kwarg.lower())
    keep = [p for p in parts if p and p not in UNIT_TOKENS
            and not re.fullmatch(r"\d+", p)]
    # also split camelCase-ish compounds like 'npshr' stay whole
    words = set()
    if keep:
        words.add(" ".join(keep))
        for p in keep:
            if len(p) > 3:
                words.add(p)
    return sorted(words)


def claim_sentence(text: str, span) -> str:
    lo, hi = span
    start = text.rfind(".", 0, lo) + 1
    end = text.find(".", hi)
    if end == -1:
        end = len(text)
    return text[start:end].lower()


def mis_bind_audit(text: str, extraction: dict, check_id: str,
                   bindings: dict) -> dict:
    """One bound check -> its bound triples + the span-word verdicts."""
    triples = []
    for kwarg, b in bindings.items():
        cid = b["claim_id"]
        claim = next((c for c in extraction["claims"]
                      if c["claim_id"] == cid), None)
        if claim is None:
            continue
        sent = claim_sentence(text, claim["source_span"])
        roles = kwarg_role_words(check_id, kwarg)
        hit = None
        for w in roles:
            if w and w in sent:
                hit = w
                break
        triples.append({
            "check_id": check_id, "kwarg": kwarg, "claim_id": cid,
            "claim_quantity": claim.get("quantity"),
            "claim_sentence": sent[:160],
            "role_words": roles,
            "semantic_match": hit is not None,
            "matched_role_word": hit,
        })
    return {"triples": triples}


def main() -> None:
    rows, audit = [], []
    n_bound = 0
    for i in range(1, N_ITEMS + 1):
        f = next(SRC.glob(f"gen_r176i-{i:02d}-*.json"))
        d = json.loads(f.read_text(encoding="utf-8"))
        text = d["cands"]["departure"]
        baseline = d.get("baseline_final") or ""
        role = physics_role_for_champion(text, text)
        role_base = physics_role_for_champion(baseline, baseline)
        row = {
            "item": f.stem.replace("gen_", ""),
            "text_chars": len(text),
            "n_numeric_claims": role["n_numeric_claims"],
            "role": role["role"],
            "bound_checks": [c["check_id"] for c in
                             role["checks_run_verdict"]
                             if c["row_claim_inputs"]],
            "baseline_role": role_base["role"],
            "baseline_n_claims": role_base["n_numeric_claims"],
            "router_version": ROUTER_VERSION,
        }
        rows.append(row)
        if role["role"] == "physics_bound":
            n_bound += 1
        # mis-bind audit: re-run binding per check for triple detail
        extraction = extract_numeric_claims(text)
        for check_id in sorted(set(_pc.CHECKS) & set(_orp.INPUT_UNITS)):
            bound = _orp.bind_claims(check_id, extraction)
            if bound["bindings"]:
                a = mis_bind_audit(text, extraction, check_id,
                                   bound["bindings"])
                audit.append({"item": row["item"], **a})

    all_triples = [t for a in audit for t in a["triples"]]
    n_mis = sum(1 for t in all_triples if not t["semantic_match"])
    summary = {
        "record": "R201S2_BIND_RATES/1.0.0",
        "router_version": ROUTER_VERSION,
        "role_gate": "physics-binding/1.0.0 (problem_router/2.2.0)",
        "surface": ("5 real committed generation texts "
                    "(eval/r176_invention_run/gen_r176i-01..05, "
                    "agnes-3.0-flash, departure arm) + the 5 baselines "
                    "as comparison rows"),
        "n_texts": N_ITEMS,
        "bind_rate": {
            "definition": ("fraction of the 5 real champion texts with "
                           "role == physics_bound (>=1 registry check "
                           "binds the text's OWN numbers and runs)"),
            "value": round(n_bound / N_ITEMS, 3),
            "n_bound": n_bound, "n": N_ITEMS,
        },
        "mis_bind_rate": {
            "definition": ("among all bound (check, kwarg, claim) "
                           "triples, the fraction whose claim sentence "
                           "names none of the kwarg's physical-role "
                           "words — the typed cost of "
                           "BINDING_IS_DIMENSIONAL_ONLY made numerical"),
            "n_triples": len(all_triples),
            "n_mis": n_mis,
            "value": round(n_mis / len(all_triples), 3) if all_triples
                     else None,
            "note": ("the span-word test is deterministic and "
                     "conservative-by-construction (a sentence naming "
                     "the role word with different vocabulary still "
                     "counts as mis-bind; the number UPPER-bounds the "
                     "true semantic mis-bind rate)"),
        },
        "rows": rows,
        "art12_calibration": {
            "sensitivity": ("the gate fires physics_bound on real "
                            "champion output at the measured bind_rate"),
            "false_kill": ("a physics_UNBOUND/CONTRADICTED champion "
                           "still ships (role gate, not admission gate) "
                           "— no candidate is killed; the false-kill "
                           "cost is a mislabeled role, disclosed in the "
                           "genuine-win record"),
        },
        "integrity": "zero LLM, zero network; deterministic recomputable",
    }
    (OUT / "bind_rates.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    (OUT / "mis_bind_audit.json").write_text(
        json.dumps({"record": "R201S2_MIS_BIND_AUDIT/1.0.0",
                    "audits": audit}, indent=1, ensure_ascii=False)
        + "\n", encoding="utf-8")
    print(f"bind_rate: {summary['bind_rate']['value']} "
          f"({n_bound}/{N_ITEMS})")
    print(f"mis_bind_rate: {summary['mis_bind_rate']['value']} "
          f"({n_mis}/{len(all_triples)} triples)")
    for r in rows:
        print(f"  {r['item']}: {r['role']} "
              f"(claims={r['n_numeric_claims']}, "
              f"baseline={r['baseline_role']})")


if __name__ == "__main__":
    main()
