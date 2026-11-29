#!/usr/bin/env python3
"""R205S1: register session builder-r205s1 + EXECUTOR claim c-0324 for
the medical-device simulator + holdout-lane build (owner R205 D1+D3;
D2/D4/D5 typed BLOCKED — see the claim note).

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
doc["sessions"]["builder-r205s1"] = {
    "registered_at": now, "role": "BUILDER",
    "note": ("medical-device simulator + holdout-lane build; successor "
             "checkout of the R204s2 verifier session (sandbox recycle; "
             "local was at d5672107d = remote queue tip, verified)")}

doc["claims"].append({
    "claim_id": "c-0324",
    "work_id": "r205s1-stent-simulator-and-holdout-lane",
    "role": "EXECUTOR",
    "kind": "task",
    "status": "OPEN",
    "session_id": "builder-r205s1",
    "claimed_at": now,
    "registered_at": now,
    "lease_expiry": "2026-11-30T23:59:00Z",
    "base_sha": base,
    "artifact_paths": [
        "scripts/r205s1_stent_sim.py",
        "scripts/r205s1_holdout_loader.py",
        "tests/test_r205s1_stent_sim.py",
        "eval/r205s1_stent_sim_validation.json",
        "eval/r205s1_round_status.json",
    ],
    "note": ("Owner R205 five directions. TYPED PRE-WORK FINDINGS "
             "(verified from remote bytes at d5672107d, Art. 7): "
             "(1) BOTH referenced dataset files are ABSENT from every "
             "remote branch (incl. runtime-state), the full git object "
             "history, and the filesystem — eval/r204_medical_device_"
             "dev_set.json and eval/r204_medical_device_holdout_set.json "
             "have NEVER existed; the brief's SHAs "
             "(ad19cdaa99d6.../d987c9f06a...) reference files that are "
             "not in the repo. The auditor's own opening line ('Let me "
             "finish authoring both datasets') records the authoring as "
             "begun-not-landed. (2) The domain redirected from the "
             "verified insulin/simglucose pre-registration to "
             "drug-eluting coronary stents WITHOUT amending the "
             "pre-registration record — executed as specified, typed as "
             "an owner-side redirect. LAWFUL WORK THIS ROUND: D1 build "
             "the stent release/tissue simulator (burst + diffusion "
             "release kinetics, tissue concentration vs time/depth, "
             "therapeutic-window scoring, <5s CPU; controls-validated on "
             "physics-informed mechanics fixtures — Art. 22 fixtures "
             "prove mechanics only, no DEV-set acceptance claim). D3 "
             "build the holdout loader with SHA-256 validation and "
             "fail-closed typed states, fixture-tested mechanics-only. "
             "D2 (DEV run), D4 (holdout gate), D5 (rediscovery) are "
             "TYPED BLOCKED: no DEV set exists to generate against, the "
             "holdout is auditor-custodied (Art. 28 addendum — the "
             "builder must not author it), and one-shot discipline "
             "forbids consuming the holdout before the gate is lawful. "
             "The D3 kill condition (missing file) FIRES on current "
             "bytes; the loader is still built so the lane is ready the "
             "moment the datasets land."),
})

with open(PATH, "w", encoding="utf-8") as fh:
    json.dump(doc, fh, indent=1, ensure_ascii=False)
    fh.write("\n")
with open(REPO + "/eval/claim_next_id.txt", "w") as fh:
    fh.write("c-0325\n")
print(f"registered builder-r205s1 + claim c-0324 (EXECUTOR) at base {base}")
