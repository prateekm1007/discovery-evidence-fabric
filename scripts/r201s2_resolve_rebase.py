#!/usr/bin/env python3
"""Resolve the rebase conflict on the claim registry (Art. 29 same-work_id
non-ff rule: rebase only disjoint work — the registry and counter are the
shared files; the merge takes BOTH sessions' entries).

Conflict shape:
  - eval/claim_next_id.txt: HEAD (remote heal) c-0315 vs mine c-0316.
    My claim takes c-0315, so the counter after BOTH entries is c-0316.
  - eval/work_claims.json: both sides appended entries at the list tail
    and both added a sessions entry. Resolution: remote entries + my
    c-0315 EXECUTOR entry + my session block; verify no duplicate ids,
    no duplicate OPEN EXECUTOR per work_id.
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAIMS = REPO / "eval" / "work_claims.json"
COUNTER = REPO / "eval" / "claim_next_id.txt"


def reg_at(rev: str) -> dict:
    out = subprocess.run(["git", "show", f"{rev}:eval/work_claims.json"],
                         capture_output=True, text=True, cwd=REPO, check=True)
    return json.loads(out.stdout)


def main() -> int:
    base = reg_at("cf495ebb9")   # the remote heal (their final state)
    mine = reg_at("dfa985701")   # my unpushed claim commit

    # start from the remote state (it contains every landed claim)
    merged = json.loads(json.dumps(base))
    my_claims = [c for c in mine["claims"]
                 if c.get("session_id") == "builder-r201s2"]
    existing_ids = {c["claim_id"] for c in merged["claims"]}
    existing_work = {(c.get("work_id"), c.get("role"), c.get("status"))
                     for c in merged["claims"]}
    for c in my_claims:
        if c["claim_id"] in existing_ids:
            print(f"skip duplicate id {c['claim_id']}")
            continue
        key = (c.get("work_id"), c.get("role"), c.get("status"))
        if key in existing_work:
            print(f"skip duplicate work/role/status {key}")
            continue
        merged["claims"].append(c)
        print(f"appended {c['claim_id']} ({c.get('work_id')})")
    for sid, s in mine.get("sessions", {}).items():
        merged.setdefault("sessions", {}).setdefault(sid, s)

    from collections import Counter
    ids = [c["claim_id"] for c in merged["claims"]]
    dups = [k for k, v in Counter(ids).items() if v > 1]
    assert not dups, f"duplicate ids after merge: {dups}"

    CLAIMS.write_text(json.dumps(merged, indent=1, ensure_ascii=False)
                      + "\n", encoding="utf-8")
    COUNTER.write_text("c-0316\n", encoding="utf-8")
    print("registry merged: n_claims =", len(merged["claims"]),
          "| counter c-0316")
    return 0


if __name__ == "__main__":
    sys.exit(main())
