"""discovery_fabric/engine/patent_combinator.py — R211 combinatorial
recombination support (owner pivot from de novo invention to combination).

The LLM proposes combinations of 2-3 MECHANISMS extracted from a committed
real patent corpus; each candidate carries the mechanism ids (provenance)
plus the numeric dosing levers the simulator consumes. This module is a
typed prompt/parse utility: it never invents a mechanism or a patent id,
and it is the only place the combination schema is defined.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List

COMBINATOR_VERSION = "patent_combinator/1.0.0"


def usable_mechanisms(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [m for m in (doc.get("mechanisms") or [])
            if m.get("usable_for_combination", True)
            and m.get("mechanism_name") not in ("", "EXTRACTION_MISSING")]


def mechanism_block(mechs: List[Dict[str, Any]]) -> str:
    return "\n".join(
        f"- {m['publication_number']}: {m['mechanism_name']} | "
        f"principle: {m['physical_principle'][:160]} | "
        f"params: {', '.join(str(x) for x in m.get('parameters', [])[:3])}"
        for m in mechs)


def combination_prompt(mechs: List[Dict[str, Any]], episode: Dict[str, Any],
                       n: int = 8, strategy: bool = True) -> str:
    head = (
        "Propose exactly "
        f"{n} candidate insulin-dosing policies for a type-1 diabetes "
        "patient. Each candidate must combine 2-3 mechanisms from the "
        "committed patent list below (cite their publication numbers) and "
        "state the numeric basal_U_per_h and bolus_U_per_10g implied by "
        "the combination. The simulator rewards time in 70-180 mg/dL and "
        "penalises hypo more than hyper; both under- and over-dosing fail.\n\n"
        f"PATIENT: {episode.get('patient')}\n"
        f"MEALS: {episode.get('meals')}\n\n"
        "MECHANISMS:\n" + mechanism_block(mechs) + "\n\n"
        'Answer ONLY JSON: {"candidates": [{"mechanism_ids": ["US...", '
        '"US..."], "combination_rationale": "one line", '
        '"basal_U_per_h": n, "bolus_U_per_10g": n}, ...]}\n'
    )
    if strategy:
        head = (
            "You are a mechanism-recombination designer. Prefer mechanisms "
            "that act on DIFFERENT failure channels (basal coverage, meal "
            "coverage, hypoglycaemia prediction) and explain the coupling "
            "in one line.\n\n" + head)
    return head


def parse_candidates(raw: str, valid_ids: set) -> List[Dict[str, Any]]:
    """Typed parse; a candidate naming an unknown patent id is refused."""
    try:
        m = re.search(r"\{[\s\S]*\}|\[[\s\S]*\]", raw or "")
        doc = json.loads(m.group(0)) if m else {}
        seq = doc.get("candidates") if isinstance(doc, dict) else doc
        seq = seq or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for c in seq[:12]:
        ids = [str(x) for x in (c.get("mechanism_ids") or [])]
        if not (2 <= len(ids) <= 3) or not set(ids) <= valid_ids:
            continue
        try:
            b = float(c["basal_U_per_h"])
            k = float(c["bolus_U_per_10g"])
        except Exception:  # noqa: BLE001
            continue
        if not (0 < b <= 5 and 0 <= k <= 3):
            continue
        out.append({
            "mechanism_ids": ids,
            "rationale": str(c.get("combination_rationale") or "")[:200],
            "basal_U_per_h": b, "bolus_U_per_10g": k,
            "version": COMBINATOR_VERSION,
        })
    return out
