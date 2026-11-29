#!/usr/bin/env python3
"""r210s1_register_claim.py — register session builder-r210s1 +
EXECUTOR claim c-0329 for the ph_min prediction-horizon gate round
(owner R210 D1: the last untested lever, compute-matched).

Claim-before-work (Art. 29(b)): this push is the lock.
"""
import datetime
import json
import subprocess

REPO = "/home/z/my-project/discovery-evidence-fabric"
PATH = REPO + "/eval/work_claims.json"
now = datetime.datetime.now(datetime.timezone.utc).strftime(
    "%Y-%m-%dT%H:%M:%SZ")
base = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                      text=True, cwd=REPO).stdout.strip()[:9]

doc = json.load(open(PATH))
doc.setdefault("sessions", {})
doc["sessions"]["builder-r210s1"] = {
    "registered_at": now, "role": "BUILDER",
    "note": ("the ph_min prediction-horizon gate round (owner R210 "
             "verdict: every generation mechanism measured no-edge — "
             "2-param 13/24, controller 15/24, closed-loop 12/24, "
             "prose 0/24; ph_min is the single untested lever); "
             "successor session of builder-r208s1")}

doc["claims"].append({
    "claim_id": "c-0329",
    "work_id": "r210s1-ph-min-gate",
    "role": "EXECUTOR",
    "kind": "measurement",
    "status": "OPEN",
    "session_id": "builder-r210s1",
    "claimed_at": now,
    "registered_at": now,
    "lease_expiry": "2026-12-02T23:59:00Z",
    "base_sha": base,
    "artifact_paths": [
        "scripts/r210s1_ph_gate.py",
        "eval/r210s1_ph_gate/SUMMARY.json",
        "eval/r210s1_status.json",
    ],
    "note": ("Owner R210 D1: run the ONE untested lever — the ph_min "
             "PREDICTION HORIZON the owner's R208 D2 naming specified "
             "but the canonical controller instrument omitted. Full "
             "controller space WITH ph_min (basal, bolus, kp, ki, "
             "ph_min, bolus lead; kd/target optional per the "
             "evaluator schema), BOTH arms best-of-8 from ONE call "
             "each (same seat, same schema, same facts), 8 simulator "
             "evals per arm per episode, NO harness grid (owner "
             "clause c: shortfalls typed, never padded). ACCEPT: "
             ">=17/24 diverse wins, 0 NaN, median <=120s / <=12 calls; "
             "main=queue. KILL (the expected outcome given "
             "closed-loop=12/24): if no edge, the ceiling is "
             "comprehensively confirmed across every lever — STOP "
             "prompt/space tuning, escalate to the owner, no further "
             "tuning round. D2: holdout stays SEALED (7b946b80); "
             "nothing requested. Engine basis: the sign-fixed "
             "evaluator (feedback_basal + ph_min, battery "
             "tests/test_r208s1_controller_art19.py 8/8) at the base "
             "tip; the alternative instrument preserved at "
             "eval/r208s1_probe/ is the template. Sandbox-restore "
             "recovery typed in the round status (R149-era snapshot "
             "again; orphans archived, vault restored from the "
             "brief, deps reinstalled)."),
})

with open(PATH, "w", encoding="utf-8") as fh:
    json.dump(doc, fh, indent=1, ensure_ascii=False)
    fh.write("\n")
with open(REPO + "/eval/claim_next_id.txt", "w") as fh:
    fh.write("c-0330\n")
print(f"registered builder-r210s1 + claim c-0329 (EXECUTOR) at base {base}")
