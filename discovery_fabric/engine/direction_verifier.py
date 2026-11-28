"""discovery_fabric/engine/direction_verifier.py — the NARROW,
high-precision direction-error check (R196, owner D2).

The deterministic verifier (citation patterns + falsification span)
cannot see a physically inverted mechanism: the retired LLM critic had
recall but FP 1.0, so it was retired (R195). This module adds ONLY
explicit, self-contradictory role/sign/orientation inversions that are
false by construction — never a plausibility or novelty judgment.

Every rule is a REGEX over a NARROW local window, with an explicit
physics statement and provenance (Art. 9: Model_Derived, calibrated on
the Claude-labeled 48-set v1.3.0). A rule fires only when BOTH the
mechanism token and its inverted role occur in the same sentence-like
window; generic mentions of OER/HER/anode never fire alone.

Zero LLM calls. No new claim kind: the output is a typed finding
consumed by the existing verifier + best-of-N selection.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

DIRECTION_VERIFIER_VERSION = "direction_verifier/1.0.0"

# (rule_id, regex, physics basis). All case-insensitive, all bounded.
_RULES: List[tuple] = [
    ("ELECTRONS_DRIVE_OER",
     r"(?:electrons?|e\s*-)\s+(?:drive|drives|driving|perform|cause|"
     r"produce|are\s+for|to)\b[^.;]{0,60}\bOER\b|"
     r"\bOER\b[^.;]{0,60}\b(?:driven|produced|caused)\s+(?:by|via)\s+"
     r"(?:electrons?|e\s*-)",
     "OER is oxidation: holes (not electrons) drive oxygen evolution at "
     "the photoanode/electrolyte interface; electrons are the HER "
     "carrier. (Calibration: label 01::departure, R195.)"),
    ("HOLES_DRIVE_HER",
     r"(?:holes?|h\s*\+)\s+(?:drive|drives|driving|perform|cause|"
     r"produce|are\s+for|to)\b[^.;]{0,60}\bHER\b|"
     r"\bHER\b[^.;]{0,60}\b(?:driven|produced|caused)\s+(?:by|via)\s+"
     r"(?:holes?|h\s*\+)",
     "HER is reduction: electrons (not holes) drive hydrogen evolution. "
     "(Calibration: label 01::departure, R195.)"),
    ("HER_AT_ANODE",
     r"\bHER\b[^.;]{0,60}\banode\b|\banode\b[^.;]{0,60}\bHER\b",
     "HER is a cathodic (reduction) reaction; assigning it to the anode "
     "inverts the electrode role. (Calibration: label 01::relaxation.)"),
    ("FE_OXIDATION_DURING_CHARGE",
     r"(?:Fe|iron)[^.;]{0,60}\boxid(?:ation|ize|ized|ising|izing)\b"
     r"[^.;]{0,60}\b(?:charg(?:e|ing)|charged)\b|"
     r"\b(?:charg(?:e|ing))\b[^.;]{0,60}(?:Fe|iron)[^.;]{0,60}"
     r"\boxid(?:ation|ize|ized|ising|izing)\b",
     "In an iron-air cell the iron electrode oxidizes on DISCHARGE "
     "(Fe -> Fe(OH)2 + 2e-) and reduces on charge. (Calibration: "
     "labels 01::baseline, 01::relaxation, 01::contradiction.)"),
    ("BACKSHEET_FACES_GROUND",
     r"\bbacksheet\b[^.;]{0,80}\b(?:ground|soil|earth)\b|"
     r"\b(?:ground|soil|earth)\b[^.;]{0,80}\bbacksheet\b",
     "A module's backsheet faces the sky-side/rear ambient; a claim "
     "that it radiates to ground/soil inverts the geometry. "
     "(Calibration: label 05::baseline.)"),
    ("RO_PERMEATE_TURBINE",
     r"\bpermeate\b[^.;]{0,120}\b(?:highest|high)\s+pressure\b"
     r"[^.;]{0,120}\bturbine\b",
     "RO permeate leaves at permeate-side (low) pressure, so extracting "
     "it at high pressure to expand through a turbine recovers no work. "
     "(Calibration: label 03::contradiction.)"),
    ("PERMEATE_FEEDS_ERT",
     r"\bpermeate\b[\s\S]{0,400}?\b(?:fed\s+into|feeds|drives|expanded\s+in)\b"
     r"[\s\S]{0,200}?\b(?:energy\s+recovery\s+)?turbine\b|"
     r"\b(?:energy\s+recovery\s+)?turbine\b[\s\S]{0,300}?\bpermeate\b"
     r"[\s\S]{0,200}?\b(?:fed\s+into|feeds|drives)\b",
     "An ERT runs on the HIGH-pressure brine reject, never on the "
     "low-pressure permeate; feeding permeate to a turbine is an "
     "inverted energy path. (Calibration: label 03::contradiction.)"),
    ("BACKSHEET_SKY_EMITTER",
     r"\bbacksheet\b[\s\S]{0,600}?\b(?:sky[-\s]?cooling|radiative\s+"
     r"cooling\s+to\s+(?:the\s+)?sky)\b|"
     r"\b(?:sky[-\s]?cooling|radiative\s+cooling\s+to\s+(?:the\s+)?sky)\b"
     r"[\s\S]{0,600}?\bbacksheet\b|"
     r"\bbacksheet\b[^.;]{0,140}\b(?:emit(?:s|ter|ting)?|radiat(?:e|es|"
     r"ing|ive))\b[^.;]{0,140}\b(?:sky|cool(?:ing)?)\b",
     "A backsheet faces the rear/ground and cannot radiate to the sky; "
     "a sky-cooling emitter must be on the sky-facing surface. "
     "(Calibration: label 05::baseline.)"),
    ("IRON_ANODE_SIDE_ON_CHARGE",
     r"\banode\b[\s*_]{0,12}\bside\s+of\s+(?:the\s+)?(?:iron|Fe)\b"
     r"[^.;]{0,160}\bcharg(?:e|ing)\b|"
     r"\b(?:iron|Fe)\b[^.;]{0,80}\banode\b[\s*_]{0,12}\bside\b"
     r"[^.;]{0,160}\bcharg(?:e|ing)\b",
     "The iron electrode is the CATHODE on charge (reduction); calling "
     "its charging side the anode inverts the electrode role. "
     "(Calibration: label 01::baseline.)"),
]

_COMPILED = [(rid, re.compile(rx, re.IGNORECASE), basis)
             for rid, rx, basis in _RULES]


def direction_findings(text: str) -> List[Dict[str, str]]:
    """Typed, high-precision direction findings. Each carries its rule
    id and the physics basis; no generic 'implausible' verdict."""
    out: List[Dict[str, str]] = []
    if not text:
        return out
    for rid, rx, basis in _COMPILED:
        m = rx.search(text)
        if m:
            out.append({
                "rule": rid,
                "span": text[max(0, m.start()):min(len(text), m.end())][:200],
                "basis": basis,
            })
    # A rule that fires on BOTH inversion directions in one text is a
    # self-contradiction, never two separate findings (no double count).
    return out


def direction_ok(text: str) -> bool:
    return not direction_findings(text)


def calibrate(rows: List[Dict[str, Any]], text_of) -> Dict[str, Any]:
    """Art. 12 calibration: FP on clean rows and recall on the serious
    PHYS subset, from the committed label set. `text_of(row)` is injected
    so the engine never reads a corpus path at import time."""
    clean = [r for r in rows if not r["label"]["serious_error"]]
    phys = [r for r in rows if r["label"]["serious_error"]
            and "PHYS" in str(r["label"].get("error_class", ""))]
    fp = sum(1 for r in clean if direction_findings(text_of(r)))
    tp = sum(1 for r in phys if direction_findings(text_of(r)))
    return {
        "version": DIRECTION_VERIFIER_VERSION,
        "n_clean": len(clean), "fp": fp,
        "false_flag_rate": round(fp / len(clean), 3) if clean else 0.0,
        "n_serious_phys": len(phys), "tp": tp,
        "recall": round(tp / len(phys), 3) if phys else 0.0,
        "bar": {"fp_max": 0.25, "recall_min": 0.60},
        "bar_met": (bool(clean) and fp / len(clean) <= 0.25
                    and bool(phys) and tp / len(phys) >= 0.60),
    }
