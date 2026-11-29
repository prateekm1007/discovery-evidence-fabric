#!/usr/bin/env python3
"""R204S1 claim registration (Art. 29(b) claim-before-work).

Work: r204s1-audit-response — the five auditor directions:
D1 refs reconciliation (already satisfied at 07e84f6b08 by the R202-close
push; verify + record), D2 the missing R203s1 coder report (written from
committed bytes), D3 the 24/24 TIE pattern analysis (from the committed
dev_gate item files), D4 the medical-device simulator pre-registration
(validated harness, PENDING_AUDITOR, no generation), D5 the AUDIT_LEDGER
status entry (BUILDER-PROVIDED, on the queue lineage where the work
lives — the auditor adopts/merges it per the ledger's own convention).

Id c-0321 from the committed counter; counter -> c-0322 in the same
commit (the R128 dir-1 protocol).
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAIMS = REPO / "eval" / "work_claims.json"
COUNTER = REPO / "eval" / "claim_next_id.txt"

SESSION = "builder-r204s1"
WORK_ID = "r204s1-audit-response"
CLAIM_ID = "c-0321"


def main() -> int:
    d = json.loads(CLAIMS.read_text(encoding="utf-8"))
    claims = d["claims"]

    if any(c["claim_id"] == CLAIM_ID for c in claims):
        print(f"{CLAIM_ID} already registered — abort")
        return 1
    if any(c.get("work_id") == WORK_ID and c.get("role") == "EXECUTOR"
           and c.get("status") == "OPEN" for c in claims):
        print(f"an OPEN EXECUTOR claim on {WORK_ID} exists — stand down")
        return 1

    next_id = COUNTER.read_text().strip()
    assert next_id == CLAIM_ID, f"counter says {next_id}, expected {CLAIM_ID}"

    d.setdefault("sessions", {})
    if SESSION not in d["sessions"]:
        d["sessions"][SESSION] = {
            "registered_at": "2026-11-29T11:20:00Z",
            "role": "BUILDER",
            "note": "R204 audit-response round (owner D1-D5): refs "
                    "reconciliation verified, the R203s1 coder report "
                    "restored from committed bytes, the 24/24 TIE pattern "
                    "analysis, the medical-device simulator "
                    "pre-registration (PENDING_AUDITOR), the AUDIT_LEDGER "
                    "status entry.",
        }

    base_sha = subprocess.run(
        ["git", "rev-parse", "--short=10", "HEAD"],
        capture_output=True, text=True, check=True,
        cwd=REPO).stdout.strip()

    claims.append({
        "claim_id": CLAIM_ID,
        "work_id": WORK_ID,
        "role": "EXECUTOR",
        "kind": "measurement",
        "status": "OPEN",
        "session_id": SESSION,
        "claimed_at": "2026-11-29T11:20:00Z",
        "lease_expiry": "2026-11-30T11:20:00Z",
        "base_sha": base_sha,
        "scope": (
            "Owner R204 audit-response directions: D1 reconcile main with "
            "queue/dev12_r7 (both at 07e84f6b08 — satisfied by the "
            "R202-close push before this brief; verified and recorded with "
            "ls-remote evidence); D2 write the R203s1 coder report from "
            "the committed bytes (eval/r203s1_dev_gate/, "
            "r203s1_round_status.json, r201_final_archive_decision.json) "
            "-> eval/r203s1_coder_report.md; D3 the 24/24 TIE pattern "
            "analysis from the committed item files -> "
            "eval/r203s1_tie_pattern_analysis.md; D4 pre-register ONE "
            "medical-device sub-domain with a deterministic CPU-only "
            "simulator validated locally (<5s objective, good/bad "
            "controls) -> eval/r204_medical_device_preregistration.json, "
            "status PENDING_AUDITOR, NO generation runs; D5 the "
            "AUDIT_LEDGER entry for R203s1 (0/24 gate 4, score 2, refs "
            "resolved, next steps) as a BUILDER-PROVIDED status entry on "
            "the queue lineage (the auditor-owned ledger lives on audit/* "
            "branches; the 1b17003e5 precedent). Sealed holdout untouched "
            "(SHA only). No new guard/claim kinds, articles or round "
            "folders."),
        "artifact_paths": [
            "eval/r203s1_coder_report.md",
            "eval/r203s1_tie_pattern_analysis.md",
            "eval/r204_medical_device_preregistration.json",
            "eval/r204s1_ledger_entry_R203s1.json",
            "eval/r204s1_round_status.json",
            "scripts/r204s1_claim.py",
        ],
        "note": (
            "Audit-response round (Art. 27 typed exception: the "
            "deliverables gate the owner's D1-D5 decisions — "
            "documentation + a validated harness pre-registration, no "
            "engine change)."),
    })

    CLAIMS.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    COUNTER.write_text("c-0322\n")
    print(f"registered {CLAIM_ID} ({WORK_ID}); counter -> c-0322")
    return 0


if __name__ == "__main__":
    sys.exit(main())
