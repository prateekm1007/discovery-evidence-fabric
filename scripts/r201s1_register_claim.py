#!/usr/bin/env python3
"""R201S1 claim registration (Art. 29(b) claim-before-work).

Work: r201s1-ci-fastcheck-fix — complete the incomplete CI fix from 1cff432d6:
the fetch-all-branches step was added ONLY to the `certify` job; the actually
failing job is `fast-check` (bare actions/checkout@v4, depth-1, no fetch), so
tests/test_article22_real_bytes.py::test_article22_fresh_heldout_half_measured
fails on every main push (scripts/r23_verify_holdout.py reads
origin/audit/r11-auditor-verdict-20261114 -> exit 128 in CI).

Fix: mirror the SAME fetch step (the r11_queue_surface precedent, line 246)
into the fast-check job. No new mechanism; completes the prior commit's own
stated intent ("mirrored into the Fast check job" — which it was not).

This script registers the claim in eval/work_claims.json (id c-0313; the
work_claims registry max is c-0312 and refs/claims/counter rides the push),
creates the session entry builder-r201s1 if absent, and writes the file
staged for the claim commit. The PUSH IS THE LOCK (Art. 29(b)).
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAIMS = REPO / "eval" / "work_claims.json"

SESSION = "builder-r201s1"
WORK_ID = "r201s1-ci-fastcheck-fix"
CLAIM_ID = "c-0313"


def main() -> int:
    d = json.loads(CLAIMS.read_text(encoding="utf-8"))
    claims = d["claims"]

    if any(c["claim_id"] == CLAIM_ID for c in claims):
        print(f"{CLAIM_ID} already registered — abort (no duplicate)")
        return 1
    # sanity: no other OPEN EXECUTOR claim on the same work_id (Art. 29(c))
    if any(c.get("work_id") == WORK_ID and c.get("role") == "EXECUTOR"
           and c.get("status") == "OPEN" for c in claims):
        print(f"an OPEN EXECUTOR claim on {WORK_ID} exists — stand down")
        return 1

    ids = [c["claim_id"] for c in claims]
    print("last claim id in registry:", ids[-1])

    d.setdefault("sessions", {})
    d["sessions"].setdefault(SESSION, {
        "registered_at": "2026-11-29T08:10:00Z",
        "note": "R201 session: completes the r200s1 CI fix (fast-check fetch), "
                "seat re-probes per owner D2/D3, and the missing R200 coder "
                "report (owner prompt placeholder never populated).",
    })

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
        "claimed_at": "2026-11-29T08:10:00Z",
        "lease_expiry": "2026-11-30T08:10:00Z",
        "base_sha": base_sha,
        "scope": "Complete the incomplete CI fix from 1cff432d6: the fetch-all "
                 "step landed only in the certify job; the failing fast-check "
                 "job (bare checkout, depth-1) still cannot resolve "
                 "origin/audit/* refs for the Art. 22 real-bytes step. Mirror "
                 "the same fetch step into fast-check (the established "
                 "r11_queue_surface precedent). No engine change; no new "
                 "guard/claim kinds; sealed holdout untouched (SHA only).",
        "artifact_paths": [
            ".github/workflows/epistemic_certification.yml",
            "eval/r201s1_seat_probe.json",
            "scripts/r201s1_seat_probe.py",
            "eval/r201s1_round_status.json",
        ],
        "note": "Also carries: (a) the fresh seat probes for owner D2/D3 "
                "decision (hy4/ctai/deepseek/agnes) with the exact "
                "owner-delivered keys (digests only in records); (b) the R200 "
                "missing-report disclosure (the r200s1 session closed without "
                "delivering the coder report; the auditor's checklist stayed "
                "stale — Art. 5 disclosure, this report closes it).",
    })

    CLAIMS.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    print(f"registered {CLAIM_ID} ({WORK_ID}) — status OPEN, lease 24h")
    print("next: commit work_claims.json + workflow fix, push queue (the push "
          "is the lock)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
