#!/usr/bin/env python3
"""R204S2: register session builder-r204s2 + the VERIFIER claim c-0323
(claim-before-work, Art. 29(b)) — the independent verification of the
R204S1 audit-response lane (c-0321/c-0322, EXECUTOR+VERIFIER both
builder-r204s1 — self-verification; this session provides the INDEPENDENT
recompute the auditor's D1-D5 accept criteria need).
"""
import datetime, json, subprocess

REPO = "/home/z/my-project/discovery-evidence-fabric"
PATH = REPO + "/eval/work_claims.json"
now = datetime.datetime.now(datetime.timezone.utc).strftime(
    "%Y-%m-%dT%H:%M:%SZ")
base = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                      text=True, cwd=REPO).stdout.strip()[:9]

doc = json.load(open(PATH))
doc.setdefault("sessions", {})
doc["sessions"]["builder-r204s2"] = {
    "registered_at": now, "role": "BUILDER/VERIFIER",
    "note": ("independent verifier session for the R204S1 audit-response "
             "lane; sandbox-recycled successor checkout (local was stale "
             "at b1647c096; ff'd to fc4b6090e)")}

doc["claims"].append({
    "claim_id": "c-0323",
    "work_id": "r204s2-independent-verify-r204s1",
    "role": "VERIFIER",
    "kind": "verification",
    "status": "OPEN",
    "session_id": "builder-r204s2",
    "claimed_at": now,
    "registered_at": now,
    "lease_expiry": "2026-11-30T23:59:00Z",
    "base_sha": base,
    "artifact_paths": [
        "eval/r204s2_verification_record.json",
        "scripts/r204s2_verify.py",
    ],
    "note": ("INDEPENDENT VERIFICATION of the R204S1 audit response "
             "(c-0321 EXECUTOR and c-0322 VERIFIER were both "
             "builder-r204s1 — the self-verification gap this claim "
             "closes): D1 refs (recompute from ls-remote), D2 coder "
             "report vs committed bytes, D3 tie-evidence numbers "
             "recomputed from the 24 item JSONs, D4 the simglucose "
             "control scalars re-executed (deterministic recompute, "
             "NOT a generation run — no candidates, controls only), "
             "D5 ledger SHAs vs git. Art. 29(c): VERIFIER never "
             "re-runs generation; every number recomputed from "
             "committed bytes at fc4b6090e."),
})

with open(PATH, "w", encoding="utf-8") as fh:
    json.dump(doc, fh, indent=1, ensure_ascii=False)
    fh.write("\n")
with open(REPO + "/eval/claim_next_id.txt", "w") as fh:
    fh.write("c-0324\n")
print(f"registered builder-r204s2 + claim c-0323 (VERIFIER) at base {base}")
