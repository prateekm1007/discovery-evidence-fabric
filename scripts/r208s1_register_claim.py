#!/usr/bin/env python3
"""r208s1_register_claim.py — register session builder-r208s1 +
EXECUTOR claim c-0327 for the compute-matched DEV gate re-run round
(owner R208 D1+D2; D3 holdout stays sealed).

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
doc["sessions"]["builder-r208s1"] = {
    "registered_at": now, "role": "BUILDER",
    "note": ("compute-matched DEV gate re-run round (owner R208 "
             "verdict: the 20/24 was best-of-8 vs best-of-1, REJECTED "
             "per AM53); successor session of builder-r206s1")}

doc["claims"].append({
    "claim_id": "c-0327",
    "work_id": "r208s1-matched-dev-gate",
    "role": "EXECUTOR",
    "kind": "measurement",
    "status": "OPEN",
    "session_id": "builder-r208s1",
    "claimed_at": now,
    "registered_at": now,
    "lease_expiry": "2026-12-02T23:59:00Z",
    "base_sha": base,
    "artifact_paths": [
        "scripts/r208s1_matched_gate.py",
        "eval/r208s1_matched_gate/SUMMARY.json",
        "discovery_fabric/engine/simglucose_evaluator.py",
        "tests/test_r208s1_controller_art19.py",
        "eval/r208s1_status.json",
    ],
    "note": ("Owner R208. ACCEPTED the auditor verdict: the R207 20/24 "
             "is best-of-8 vs best-of-1 (candidate-budget advantage, "
             "AM53) — REJECTED; matched-budget negatives 5/24 and "
             "14/24 stand; no gate-4 claim. D1: re-run the DEV gate "
             "COMPUTE-MATCHED — BOTH arms return a best-of-8 policy "
             "set from ONE call each, simulator-selected (8 sim "
             "evals per arm per episode, same seat, same calls); the "
             "hardcoded deterministic grid fallback is REMOVED (owner "
             "clause c: the LLM generates the candidates, not the "
             "harness; shortfalls typed, never padded); accept "
             ">=17/24 diverse wins, completion >=0.90, 0 NaN, median "
             "<=120s / <=12 calls. D2 (if D1 shows no edge): extend "
             "the candidate space to the prereg's CGM-feedback "
             "dynamic controller (proportional/integral gains, "
             "prediction horizon, bolus timing), compute-matched "
             "best-of-8 both arms. D3: holdout stays SEALED "
             "(7b946b80, auditor custody); no release without a "
             "COMPUTE-MATCHED DEV pass. Sandbox-restore note: the "
             "working tree was recovered from an R149-era snapshot — "
             "orphaned untracked bytes archived to "
             "untracked_backup_r208/r149_snapshot_untracked.tar.gz "
             "(outside the repo), local reset to e4a3edb98, vault "
             "restored from the brief, simglucose 0.2.11 "
             "reinstalled — all typed in the round status."),
})

with open(PATH, "w", encoding="utf-8") as fh:
    json.dump(doc, fh, indent=1, ensure_ascii=False)
    fh.write("\n")
with open(REPO + "/eval/claim_next_id.txt", "w") as fh:
    fh.write("c-0328\n")
print(f"registered builder-r208s1 + claim c-0327 (EXECUTOR) at base {base}")
