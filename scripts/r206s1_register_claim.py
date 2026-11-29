#!/usr/bin/env python3
"""R206S1: register session builder-r206s1 + EXECUTOR claim c-0325 for
the simglucose domain landing + DEV gate round (owner R206 D1+D2, D4
fallback, D3 typed blocked).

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
doc["sessions"]["builder-r206s1"] = {
    "registered_at": now, "role": "BUILDER",
    "note": ("simglucose domain landing + DEV gate round; successor "
             "session of builder-r205s1 (same operator lineage)")}

doc["claims"].append({
    "claim_id": "c-0325",
    "work_id": "r206s1-simglucose-dev-gate",
    "role": "EXECUTOR",
    "kind": "measurement",
    "status": "OPEN",
    "session_id": "builder-r206s1",
    "claimed_at": now,
    "registered_at": now,
    "lease_expiry": "2026-12-01T23:59:00Z",
    "base_sha": base,
    "artifact_paths": [
        "eval/r204_medical_device_dev_set.json",
        "eval/r204_medical_device_holdout_sha.json",
        "discovery_fabric/engine/simglucose_evaluator.py",
        "tests/test_r206s1_simglucose_art19.py",
        "scripts/r206s1_dev_gate.py",
        "eval/r206s1_dev_gate/SUMMARY.json",
        "eval/r206s1_round_status.json",
    ],
    "note": ("Owner R206 (auditor corrections accepted: stent redirect "
             "RETRACTED, phantom SHAs retracted, simglucose "
             "pre-registration APPROVED). D1: land the approved domain "
             "+ datasets — tag archive/stent-lane-r205 and retire the "
             "bespoke stent artifacts (Art. 16 ledger, no history "
             "rewrite); materialize the DEV set from the auditor's "
             "episode spec (24 = adolescent#001-008 x S1/S2/S3, "
             "seed=1000+index, 24h horizon, 3-min CGM, committed with "
             "SHA 9bcf5615... for auditor verification); commit the "
             "holdout SHA-only file (327fda62..., plaintext stays in "
             "auditor custody — the auditor AUTHORED it, custody "
             "intact); fast-forward main to queue. D2: the DEV gate-4 "
             "measurement — LLM dosing policies (basal_U_per_h, "
             "bolus_U_per_10g, optional CGM-feedback gains) vs "
             "compute-matched single-shot baseline (same generator "
             "agnes-3.0-flash, same call budget), simglucose-judged "
             "objective TIR-0.5hypo-0.25hyper-2.0severe, wins = "
             "candidate scalar > baseline scalar, accept >=17/24, "
             ">=90% completion, median <=120s/<=12 calls per episode, "
             "0 simulator NaN. D4 fallback (only if D2 <17/24): "
             "diversified policy search at matched budget. D3 TYPED "
             "BLOCKED: holdout plaintext is auditor-custodied, "
             "released only at the one-shot run after DEV passes. "
             "Art. 9: objective weights carry the prereg's labelled "
             "ASSUMPTION class. Art. 10/11: simglucose is the physics "
             "verifier; no LLM judges its own family. One generation "
             "per episode draw; byte-resumable instrument."),
})

with open(PATH, "w", encoding="utf-8") as fh:
    json.dump(doc, fh, indent=1, ensure_ascii=False)
    fh.write("\n")
with open(REPO + "/eval/claim_next_id.txt", "w") as fh:
    fh.write("c-0326\n")
print(f"registered builder-r206s1 + claim c-0325 (EXECUTOR) at base {base}")
