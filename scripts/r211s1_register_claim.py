#!/usr/bin/env python3
"""r211s1_register_claim.py — VERIFIER claim c-0330 on the lane's
r211-combination D1 + the lane's POST-HOC EXECUTOR claim (c-0331)
+ F36 trailer-violation registrations. Idempotent upsert by claim_id.

Typed coordination finding: the parallel lane pushed its r210-baseline
and r211-combination work WITHOUT registering claims (claim-less
execution — the registry had c-0329 as the last claim at their tip).
The Art. 29 battery requires every VERIFIER record to attribute to an
EXECUTOR claim on the same work_id, so the verifier session registers
the lane's executor side post-hoc, with attribution and no history
rewrite (Arts. 4/5: forward-only disclosure)."""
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
by_id = {c["claim_id"]: c for c in doc["claims"]}
by_id["c-0330"] = {
    "claim_id": "c-0330",
    "work_id": "r211-combination",
    "role": "VERIFIER",
    "kind": "task",
    "status": "DONE",
    "session_id": "builder-r210s1",
    "claimed_at": now,
    "registered_at": now,
    "lease_expiry": "2026-12-03T23:59:00Z",
    "base_sha": base,
    "artifact_paths": [
        "scripts/r211s1_d1_verification.py",
        "scripts/r211s1_verify_corpus_builder.py",
        "eval/r211s1_verification.json",
        "eval/r211s1_d1_verification/independent_corpus.json",
        "eval/r210s1_ph_gate/",
    ],
    "note": (
        "Art. 29(c) VERIFIER record for the lane's r211-combination "
        "D1 (executed at commits 39c239aa3/9f58bb454/5eba870be, tip "
        "5eba870be). COORDINATION NOTE (typed): this session first "
        "built its own 36-patent EXECUTOR corpus for the auditor's "
        "R211 D1, but the lane's corpus pushed FIRST and is canonical "
        "(Art. 29(e)); this session's EXECUTOR registration never "
        "landed (pre-commit refused the first corpus commit over "
        "banner-prefixed search bytes; no duplicate push was "
        "attempted). VERIFICATION (recompute from committed bytes + "
        "LIVE re-fetch of all 24 numbers; no LLM re-run, no "
        "simulator re-run): 0/24 title mismatches (no fabrication — "
        "every number resolved to a real patent matching its "
        "committed title; this session's v1 finding that LLM "
        "patent-number memory fetches to DIFFERENT inventions is "
        "why number authenticity is the primary check); 2 JP-"
        "language pages UNVERIFIED-ENGLISH (typed, not fabrication); "
        "mechanism grounding 20/24 at >=30% term coverage (4 "
        "poorly-grounded listed); independent 36-patent corpus "
        "committed as cross-check material (zero number overlap — "
        "complementary retrieval methods); D2 harness readiness "
        "confirmed (engine imports, all usable ids render). TYPED "
        "FINDINGS: 11/24 entries are insulin-DEVICE hardware "
        "patents (Medtronic MiniMed reservoirs/seals, Roche/Sanofi "
        "micropumps) whose live title+abstract carry no literal "
        "insulin-domain terms — device-domain but weak dosing-"
        "control relevance for a simglucose-scored D2; the harness's "
        "bar_met omits the <=120s median and <=12-call bars; "
        "mechanism_ids are prompt-side context only (scored physics "
        "is basal+bolus). D1 formally meets 20-50/structured/"
        "committed; domain-breadth finding left to the auditor."),
    "verified_work_ids": ["r211-combination"],
}
by_id["c-0331"] = {
    "claim_id": "c-0331",
    "work_id": "r211-combination",
    "role": "EXECUTOR",
    "kind": "measurement",
    "status": "DONE",
    "session_id": "builder-queue-r211s1",
    "claimed_at": "POST-HOC",
    "registered_at": now,
    "lease_expiry": "2026-12-03T23:59:00Z",
    "base_sha": "009d9d365",
    "artifact_paths": [
        "eval/r211s1_patent_corpus/corpus.json",
        "eval/r211s1_patent_corpus/mechanisms.json",
        "scripts/r211s1_patent_corpus.py",
        "scripts/r211s1_mechanism_extract.py",
        "scripts/r211s1_combination_dev.py",
        "discovery_fabric/engine/patent_combinator.py",
    ],
    "note": (
        "POST-HOC registration by the verifier session "
        "(builder-r210s1): the executor session pushed its "
        "r211-combination work (24-patent corpus via the "
        "patents.google.com XHR query, 23 usable mechanisms "
        "extracted on the agnes seat, combinator engine + DEV "
        "harness) WITHOUT a claim-before-work registration — "
        "claim-less execution, typed coordination finding (Art. "
        "29(b); the same pattern as the lane's r209-closedloop and "
        "r210-baselines work). Registered here because the Art. 29 "
        "battery requires every VERIFIER record to attribute to an "
        "EXECUTOR claim on the same work_id. No history rewrite; "
        "attribution to builder-queue-r211s1 by commit trailers."),
}

seen = set()
claims = []
for c in doc["claims"]:
    if c["claim_id"] in seen:
        continue
    seen.add(c["claim_id"])
    claims.append(by_id.get(c["claim_id"], c))
for cid in ("c-0330", "c-0331"):
    if cid not in seen:
        claims.append(by_id[cid])
doc["claims"] = claims

# post-hoc session identity for the lane (Art. 29(a): identity on
# first push — the lane never registered it; typed, forward-only)
doc.setdefault("sessions", {}).setdefault(
    "builder-queue-r211s1", {
        "registered_at": now,
        "role": "BUILDER",
        "note": ("post-hoc identity registration by "
                 "builder-r210s1 (verifier session, claim c-0330): "
                 "the parallel lane pushed r209-closedloop, "
                 "r210-baselines and r211-combination work without "
                 "registering its session or claims — typed "
                 "coordination finding; attribution by commit "
                 "trailers (Work-Id:) and commit content")})

reg = [str(v.get("sha", ""))[:12] for v in
       (doc.get("trailer_violations") or [])]
for sha, wid in (("39c239aa324", "r210-baselines"),
                 ("9f58bb454100", "r210-baselines"),
                 ("5eba870be10f", "r211-combination")):
    if sha[:9] in reg:
        continue
    doc.setdefault("trailer_violations", []).append({
        "sha": sha[:9],
        "session": "builder-queue-r209s1/r210s1/r211s1 (the "
                   "parallel lane; Session trailer empty in all "
                   "three)",
        "work_id": wid,
        "found_by": "builder-r210s1 (c-0330 verification battery)",
        "cause": ("F36-class: no Session: trailer parseable "
                  "(Work-Id present but Session absent/blank-line "
                  "split)"),
        "remediation": ("disclosed, no history rewrite (pushed); "
                        "builder-r210s1 commits carry contiguous "
                        "trailers"),
    })

with open(PATH, "w", encoding="utf-8") as fh:
    json.dump(doc, fh, indent=1, ensure_ascii=False)
    fh.write("\n")
with open(REPO + "/eval/claim_next_id.txt", "w") as fh:
    fh.write("c-0332\n")
print("upserted c-0330 (VERIFIER/task/r211-combination) + c-0331 "
      "(lane's post-hoc EXECUTOR) + F36 registrations "
      f"at base {base}")
