#!/usr/bin/env python3
"""r200s1_patch_registry.py — fix the two schema/coverage gaps in the
ALREADY-REBASED registry (no re-conflict): (1) the c-0310 lease
violation's wrong field -> MISSING (F42 schema); (2) type the peer's
own claim commit 51c301036eb0 (blank-line trailer bug, F36)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REG = REPO / "eval" / "work_claims.json"

now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
d = json.loads(REG.read_text(encoding="utf-8"))

for v in d.get("claim_lease_violations", []):
    if v.get("claim_id") == "c-0310":
        v["finding"] = (
            "the work's live claim was MISSING at execution time "
            "(Art. 29(b) claim-before-work): the R200 D1-D4 lanes ran "
            "before any claim for r200s1-d1-d4-owner-lanes was pushed "
            "(the concurrent peer's c-0307 landed mid-execution at "
            "03:25Z and names DIFFERENT work)")
        v["wrong"] = "MISSING"
        v["correct_lease"] = (
            "c-0307 (peer, work r200s1-d1d2d3-brief-execution — the "
            "mutex-winning push this lane rebases onto)")

tv = d.setdefault("trailer_violations", [])
if not any(str(v.get("sha", "")).startswith("51c301036") for v in tv):
    tv.append({
        "detected_at": now,
        "detected_by": "builder-r200s1",
        "sha": "51c301036eb0d3636f2da42c48ec0298fc003bb5",
        "finding": "commit lacks parseable Session:/Work-Id: trailers "
                   "(Art. 29(a)) — blank line between the two trailer "
                   "lines ends git's trailer block",
        "session_attribution": "builder-r200s1 (R200 claim)",
        "work_id": "c-0307",
        "remediation": "typed violation, history never rewritten (F36)",
        "status": "remediated",
    })

REG.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n",
               encoding="utf-8")
print("patched: lease wrong=MISSING; trailer violations:",
      len(d["trailer_violations"]))
