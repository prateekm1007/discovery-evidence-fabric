#!/usr/bin/env python3
"""R202S1 claim registration (Art. 29(b) claim-before-work).

Work: r202s1-d1d4-verify — the owner R202 brief is a VERIFICATION round:
D1-D4 were already executed in R200; this session verifies the committed
bytes (recompute, never re-run, Art. 29(c)), re-probes the two blocked
seats (hy4/ctai) to type them current, and repairs the standing CI drift
(MODULE_INVENTORY.json stale since 11-23 — the 14-Gate certification's
blocking module-inventory step).

Id c-0316 comes from the committed counter; the counter advances to
c-0317 in the SAME commit (the R128 dir-1 protocol).
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAIMS = REPO / "eval" / "work_claims.json"
COUNTER = REPO / "eval" / "claim_next_id.txt"

SESSION = "builder-r202s1"
WORK_ID = "r202s1-d1d4-verify"
CLAIM_ID = "c-0316"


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
            "registered_at": "2026-11-29T09:45:00Z",
            "role": "BUILDER",
            "note": "R202 verification round: D1-D4 verify from R200 "
                    "committed bytes (recompute, no re-run), seat "
                    "re-probes typed current, module-inventory CI repair.",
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
        "claimed_at": "2026-11-29T09:45:00Z",
        "lease_expiry": "2026-11-30T09:45:00Z",
        "base_sha": base_sha,
        "scope": (
            "Owner R202 verification brief: D1 verify the R200 re-score "
            "bytes (evidence 0.156 vs baseline 0.100, separation strict, "
            "gate 7 open — recompute from eval/r200s1_recovery_rescore/ "
            "leg bytes, no re-run unless a measurement error is found); "
            "D2 re-probe hy4@cent-ai (401 -> INFRA_BLOCKED stands, or "
            "kill branch); D3 re-probe ctai at draw scale (402 -> "
            "INFRA_BLOCKED stands, or re-run with the committed "
            "instrument); D4 verify the R200 tails (ablation 24/24 "
            "PRUNE, latency 24/24 — recompute from pair files). Plus "
            "the standing CI repair: MODULE_INVENTORY.json regeneration "
            "(stale since 11-23; the 14-Gate blocking step). Sealed "
            "holdout untouched (SHA only)."),
        "artifact_paths": [
            "MODULE_INVENTORY.json",
            "eval/r202s1_verify_record.json",
            "eval/r202s1_seat_reprobe.json",
            "scripts/r202s1_verify_round.py",
        ],
        "note": (
            "Verification-only round per the owner brief (the R200 "
            "execution stands; the auditor's checklist reflects it). "
            "Art. 27: no capability change — the inventory regen is "
            "byte-derived bookkeeping (212 production files, 132138 "
            "LOC), not engine behavior. No new guard/claim kinds."),
    })

    CLAIMS.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    COUNTER.write_text("c-0317\n")
    print(f"registered {CLAIM_ID} ({WORK_ID}); counter -> c-0317")
    return 0


if __name__ == "__main__":
    sys.exit(main())
