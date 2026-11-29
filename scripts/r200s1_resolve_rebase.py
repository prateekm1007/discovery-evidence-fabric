#!/usr/bin/env python3
"""r200s1_resolve_rebase.py — resolve the queue rebase conflict.

The peer session (concurrent, same session name builder-r200s1, claim
c-0307 work r200s1-d1d2d3-brief-execution) registered their claim on
the queue tip; my completed work is DISJOINT (different work_id,
different artifact paths), so per Art. 29(e) I rebase and re-register
under fresh ids instead of clobbering.

Resolution:
  * work_claims.json = union: peer's claims + my close of c-0306 +
    my EXECUTOR/VERIFIER records re-ided c-0310/c-0311/c-0312 +
    a typed deviation record (I executed D1-D4 before pushing a claim,
    Art. 29(b) — the honest record).
  * claim_next_id.txt = c-0313 (peer advanced to c-0308; mine adds 3).
  * The commit trailer Work-Id moves to c-0310 (my lane's fresh id).
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REG = REPO / "eval" / "work_claims.json"
CNT = REPO / "eval" / "claim_next_id.txt"


def show(stage: str) -> dict:
    raw = subprocess.run(
        ["git", "show", f":{stage}:eval/work_claims.json"],
        capture_output=True, text=True, cwd=REPO).stdout
    return json.loads(raw)


def main() -> None:
    ours = show("2")    # queue tip + peer claim (the push is the mutex)
    mine = show("3")    # my completed lane (re-ided onto theirs)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    merged = ours  # start from the peer's authoritative tip
    ids = {c["claim_id"] for c in merged["claims"]}

    # 1. my close of c-0306 rides over the peer's OPEN copy (same work,
    #    the takeover completed in THIS tree's bytes)
    for c in merged["claims"]:
        if c.get("claim_id") == "c-0306" and c.get("status") == "OPEN":
            c.update(json.loads(json.dumps(
                next(x for x in mine["claims"]
                     if x["claim_id"] == "c-0306" and x["status"] == "DONE"))))
            c["close_note"] += (" | resolved on rebase: the concurrent "
                                "peer claim c-0307 (pushed first, the "
                                "mutex) preserved; this lane's DONE "
                                "close applies (disjoint work_id)")

    # 2. my executor + verifier records, re-ided
    remap = {"c-0307": "c-0310", "c-0308": "c-0311", "c-0309": "c-0312"}
    for c in mine["claims"]:
        if c["claim_id"] in remap:
            c = dict(c)
            c["claim_id"] = remap[c["claim_id"]]
            c["note"] = (c.get("note", "") +
                         " | re-ided on rebase: the concurrent peer "
                         "session's c-0307 (r200s1-d1d2d3-brief-"
                         "execution) won the id by push-mutex; this "
                         "lane's work is disjoint "
                         "(r200s1-d1-d4-owner-lanes)")
            if c["claim_id"] not in ids:
                merged["claims"].append(c)
                ids.add(c["claim_id"])

    # 3. typed deviation: executed before claim push (Art. 29(b))
    #    F42 schema: wrong=MISSING + correct_lease + status=remediated.
    merged.setdefault("claim_lease_violations", []).append({
        "detected_at": now,
        "detected_by": "builder-r200s1 (self-caught, Art. 5)",
        "claim_id": "c-0310",
        "finding": "the work's live claim was MISSING at execution time "
                   "(Art. 29(b) claim-before-work): the R200 D1-D4 "
                   "lanes ran before any claim for "
                   "r200s1-d1-d4-owner-lanes was pushed (the "
                   "concurrent peer's c-0307 landed mid-execution at "
                   "03:25Z and names DIFFERENT work)",
        "wrong": "MISSING",
        "correct_lease": "c-0307 (peer, work "
                         "r200s1-d1d2d3-brief-execution — the "
                         "mutex-winning push this lane rebases onto)",
        "status": "remediated",
        "remediation": "the completed bytes are registered under fresh "
                       "ids (c-0310 EXECUTOR, c-0311/c-0312 VERIFIER) "
                       "on top of the peer's claim (Art. 29(e): rebase "
                       "disjoint work, never clobber); duplication "
                       "risk nil — disjoint artifact_paths, verified",
    })
    # 4. the peer's own claim commit has the same blank-line trailer
    #    bug — typed (F36), history never rewritten.
    tv = merged.setdefault("trailer_violations", [])
    if not any(str(v.get("sha", "")).startswith("51c301036")
               for v in tv):
        tv.append({
            "detected_at": now,
            "detected_by": "builder-r200s1",
            "sha": "51c301036eb0d3636f2da42c48ec0298fc003bb5",
            "finding": "commit lacks parseable Session:/Work-Id: "
                       "trailers (Art. 29(a)) — blank line between the "
                       "two trailer lines ends git's trailer block",
            "session_attribution": "builder-r200s1 (R200 claim)",
            "work_id": "c-0307",
            "remediation": "typed violation, history never rewritten "
                           "(F36)",
            "status": "remediated",
        })
    # session note update
    merged["sessions"]["builder-r200s1"] = {
        "registered": now,
        "role": "EXECUTOR (disjoint lane from the concurrent "
                "c-0307 claim; re-ided c-0310..c-0312)",
        "note": "R200 D1-D4 owner lanes; claim-before-work deviation "
                "typed (self-caught)",
    }

    REG.write_text(json.dumps(merged, indent=1, ensure_ascii=False)
                   + "\n", encoding="utf-8")
    CNT.write_text("c-0313\n")
    subprocess.run(["git", "add", "eval/work_claims.json",
                    "eval/claim_next_id.txt"], cwd=REPO)
    print("resolved: claims", len(merged["claims"]),
          "counter -> c-0313")


if __name__ == "__main__":
    main()
