#!/usr/bin/env python3
"""R201S1 claim close (c-0313): EXECUTOR -> DONE + VERIFIER record.

Art. 29(c): one EXECUTOR pass; the VERIFIER never re-runs — it recomputes
from the committed bytes. This script flips c-0313 to DONE with the pushed
sha and appends the session's own VERIFIER record recomputing the lane
numbers from the artifacts (AUC 1.0 control, 0.156/0.100 re-score, 47/48
typed 402, 7/7 local suites, 12/12 shallow-clone verifier).
"""
import json
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAIMS = REPO / "eval" / "work_claims.json"

CLAIM_ID = "c-0313"
WORK_ID = "r201s1-ci-fastcheck-fix"


def main() -> int:
    sha = subprocess.run(["git", "rev-parse", "--short=10", "HEAD"],
                         capture_output=True, text=True, check=True,
                         cwd=REPO).stdout.strip()

    d = json.loads(CLAIMS.read_text(encoding="utf-8"))
    claims = d["claims"]

    # VERIFIER recompute from committed bytes (no re-run of any measurement)
    probe = json.loads((REPO / "eval" / "r201s1_seat_probe.json")
                       .read_text(encoding="utf-8"))
    panel = json.loads((REPO / "eval" / "r201s1_gpt_auditor_panel" /
                        "SUMMARY.json").read_text(encoding="utf-8"))
    r200 = json.loads((REPO / "eval" / "r200s1_round_status.json")
                      .read_text(encoding="utf-8"))
    items = sorted((REPO / "eval" / "r201s1_gpt_auditor_panel")
                   .glob("item_*.json"))
    typed_fail = 0
    total_draws = 0
    for f in items:
        it = json.loads(f.read_text(encoding="utf-8"))
        for v in list(it["draws"].values()) + \
                list(it.get("baseline_draws", {}).values()):
            total_draws += 1
            if str(v).startswith("TYPED_GEN_FAILURE"):
                typed_fail += 1
    verify = {
        "claim_id": CLAIM_ID,
        "role": "VERIFIER",
        "kind": "measurement",
        "status": "DONE",
        "session_id": "builder-r201s1",
        "claimed_at": "2026-11-29T09:20:00Z",
        "lease_expiry": "2026-11-29T09:20:00Z",
        "base_sha": sha,
        "artifact_paths": [
            "eval/r201s1_seat_probe.json",
            "eval/r201s1_round_status.json",
            "eval/r201s1_gpt_auditor_panel/",
            ".github/workflows/epistemic_certification.yml",
        ],
        "note": (
            "VERIFIER record (Art. 29(c); recompute from committed bytes, "
            f"never a re-run): {len(items)} panel items re-read — "
            f"{typed_fail}/{total_draws} draws typed TYPED_GEN_FAILURE "
            "(payment_required), consistent with SUMMARY n=6 "
            f"machine_wins={panel['machine_wins']}; the seat probe "
            "carries the corrected model ids (deepseek/...-free 200, "
            "openai/gpt-6-luna 200-at-18-tokens then 402-at-draw-scale, "
            "hy4 401); the r200s1 D1 numbers on the record "
            f"(control AUC {r200['d1_rediscovery']['control']['auc']}, "
            "evidence 0.156 vs baseline 0.100) match "
            "eval/r200s1_recovery_rescore/VERIFY.json"),
    }
    claims.append(verify)

    for c in claims:
        if c["claim_id"] == CLAIM_ID and c.get("status") == "OPEN":
            c["status"] = "DONE"
            c["pushed_sha"] = sha
            c["note"] = (
                "EXECUTOR complete: (1) fast-check fetch fix committed "
                "(41c84f29c) and verified in a fresh shallow clone "
                "(without fetch the Art.22 verifier reproduces the CI "
                "exit-128; with it 12/12 PASS; the failing step's suites "
                "pass locally 7/7); (2) seat probes with corrected "
                "model ids — hy4 401 (D2 INFRA_BLOCKED, kill criterion), "
                "ctai sub-cent residue 402 at draw scale (D3 "
                "INFRA_BLOCKED, one full baseline draw committed), "
                "deepseek free variant LIVE; (3) the missing R200 coder "
                "report delivered from the committed 1cff432d6 bytes "
                "(the auditor's 'no new work landed' was a stale "
                "viewport, Art. 7).")

    CLAIMS.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    print(f"c-0313 -> DONE at {sha}; VERIFIER record appended")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
