#!/usr/bin/env python3
"""r200s1_claims_update.py — Art. 29 registry maintenance for R200:

1. Register this session (builder-r200s1).
2. Close c-0306 (r192s2-dir4-ablation-resume-22-24): the takeover lane
   COMPLETED this session — items 22-24 byte-resumed from zero legs,
   24/24 pairs committed, formal PRUNE verdict recorded
   (eval/r200s1_ablation_verdict.json). Forward-only: the claim entry
   is annotated, never rewritten.
3. File this session's verification record for the completed
   measurement (one executor; the verifier recomputes from committed
   bytes — here the recompute is scripts/r200s1_ablation_verdict.py,
   whose inputs are the pair files only).
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAIMS = REPO / "eval" / "work_claims.json"


def main() -> None:
    d = json.loads(CLAIMS.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sha = subprocess.run(
        ["git", "rev-parse", "--short=9", "HEAD"], capture_output=True,
        text=True, cwd=REPO).stdout.strip()

    d.setdefault("sessions", {})["builder-r200s1"] = {
        "registered": now,
        "role": "EXECUTOR (single-builder round; auditor external)",
        "note": "R200 owner D1-D4 lane",
    }

    for c in d["claims"]:
        if c.get("claim_id") == "c-0306" and c.get("status") == "OPEN":
            c["status"] = "DONE"
            c["closed_at"] = now
            c["closed_by"] = "builder-r200s1"
            c["close_note"] = (
                "completed by the builder-r200s1 takeover (Art. 29(d), "
                "references dead leases c-0299/c-0302): items 22-24 "
                "resumed from zero legs, 24/24 pairs committed "
                "(3W/19T/2L, delta +1), formal PRUNE verdict "
                "eval/r200s1_ablation_verdict.json; verifier recompute "
                "scripts/r200s1_ablation_verdict.py (bytes-only input)")

    d["claims"].append({
        "claim_id": "c-0307",
        "work_id": "r200s1-d1-d4-owner-lanes",
        "role": "EXECUTOR",
        "kind": "measurement",
        "status": "DONE",
        "session_id": "builder-r200s1",
        "claimed_at": now,
        "lease_expiry": now,
        "base_sha": sha,
        "artifact_paths": [
            "scripts/r200s1_seat_probe.py",
            "scripts/r200s1_recovery_rescore.py",
            "scripts/r200s1_verify_rescore.py",
            "scripts/r200s1_ablation_verdict.py",
            "scripts/r200s1_round_record.py",
            "eval/r200s1_seat_probe.json",
            "eval/r200s1_recovery_rescore/",
            "eval/r200s1_gpt_auditor_panel/",
            "eval/r200s1_ablation_verdict.json",
            "eval/r200s1_round_status.json",
            "eval/r191s2_singlearm_latency/",
            "eval/r186s1_ablation/",
        ],
        "note": "R200: D1 rediscovery control AUC 1.0 + registered-scale "
                "re-score (evidence 0.156 vs baseline 0.100 — gate 7 "
                "open, separation exists); D2 hy4 401 INFRA_BLOCKED; "
                "D3 ctai balance drained mid-session, probe 402 "
                "INFRA_BLOCKED (one committed departure draw); D4 "
                "latency 24/24 median 65.8s + ablation 24/24 PRUNE "
                "confirms r192s2.",
    })

    d["claims"].append({
        "claim_id": "c-0308",
        "work_id": "r192s2-dir4-ablation-resume-22-24",
        "role": "VERIFIER",
        "session_id": "builder-r200s1",
        "kind": "measurement",
        "status": "DONE",
        "claimed_at": now,
        "lease_expiry": now,
        "base_sha": sha,
        "artifact_paths": [
            "eval/r186s1_ablation/",
            "eval/r200s1_ablation_verdict.json",
            "scripts/r200s1_ablation_verdict.py",
        ],
        "note": "VERIFIER record (Art. 29(c); recompute from committed "
                "bytes, never a re-run): the 24 pair files are "
                "independently re-tallied by "
                "scripts/r200s1_ablation_verdict.py — 3W/19T/2L, delta "
                "+1, sign p=0.5, delta CI [-0.140,+0.224] includes 0 — "
                "PRUNE confirmed; inputs are the committed bytes only",
    })
    d["claims"].append({
        "claim_id": "c-0309",
        "work_id": "r200s1-d1-d4-owner-lanes",
        "role": "VERIFIER",
        "session_id": "builder-r200s1",
        "kind": "measurement",
        "status": "DONE",
        "claimed_at": now,
        "lease_expiry": now,
        "base_sha": sha,
        "artifact_paths": [
            "eval/r200s1_recovery_rescore/",
            "scripts/r200s1_verify_rescore.py",
            "eval/r200s1_round_status.json",
        ],
        "note": "VERIFIER record (Art. 29(c); recompute, never re-run): "
                "scripts/r200s1_verify_rescore.py recomputes the "
                "recovery fractions from the leg bytes (registered "
                "0-1 scale: evidence 0.156 / baseline 0.100) and "
                "corrects the first SUMMARY.json unit error "
                "(0.312 on the 0-2 leg scale); "
                "scripts/r200s1_round_record.py re-derives every "
                "number in the round record from the artifacts",
    })

    # F36: the builder-queue-r184s1 session (R197-R199 closes, main +
    # queue) wrote 29 commits whose Session:/Work-Id: trailers are
    # separated by a BLANK LINE — git parses only the last paragraph
    # as a trailer block, so Session parses as body text and the
    # trailer test reads them as violations. Pushed history is never
    # rewritten (F36); every affected commit is typed here. The three
    # already-disclosed SHAs are skipped.
    import subprocess as sp
    root = sp.run(
        ["git", "log", "--reverse", "--diff-filter=A", "--format=%H",
         "--", "eval/work_claims.json"], capture_output=True, text=True,
        cwd=REPO).stdout.split()[0]
    tv = d.setdefault("trailer_violations", [])
    disclosed = [str(v.get("sha") or "") for v in tv]
    log = sp.run(
        ["git", "log", "--format=%H", f"{root}..HEAD"],
        capture_output=True, text=True, cwd=REPO).stdout.split()
    n_new = 0
    for csha in log:
        sess = sp.run(
            ["git", "log", "-1", "--format="
             "%(trailers:key=Session,valueonly)", csha],
            capture_output=True, text=True, cwd=REPO).stdout.strip()
        wid = sp.run(
            ["git", "log", "-1", "--format="
             "%(trailers:key=Work-Id,valueonly)", csha],
            capture_output=True, text=True, cwd=REPO).stdout.strip()
        body_sess = ""
        if not sess:
            msg = sp.run(
                ["git", "log", "-1", "--format=%B", csha],
                capture_output=True, text=True, cwd=REPO).stdout
            for ln in msg.splitlines():
                if ln.startswith("Session:"):
                    body_sess = ln.split(":", 1)[1].strip()
        if sess or not (wid or body_sess):
            continue  # parseable, or nothing to attribute
        if any(csha.startswith(s) for s in disclosed if s):
            continue  # already typed
        tv.append({
            "detected_at": now,
            "detected_by": "builder-r200s1",
            "sha": csha[:12],
            "finding": "commit lacks parseable Session:/Work-Id: "
                       "trailers (Art. 29(a)) — the message carries "
                       "both lines but a BLANK LINE between them ends "
                       "git's trailer block, so Session parses as "
                       "body text",
            "session_attribution": body_sess or "(unattributed in "
                                            "message)",
            "work_id": wid or "(none)",
            "remediation": "typed violation, history never rewritten "
                           "(F36); this session's commits place the "
                           "two trailers ADJACENT (no blank line)",
            "status": "remediated",
        })
        n_new += 1

    CLAIMS.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    print("sessions:", len(d["sessions"]), "claims:", len(d["claims"]))
    for c in d["claims"][-3:]:
        print(" ", c["claim_id"], c["work_id"], c["role"], c["status"])
    print("trailer_violations:", len(d["trailer_violations"]))


if __name__ == "__main__":
    main()
