#!/usr/bin/env python3
"""Resolve the second claim-id collision (the same class as r201s2's):
the parallel session's close (7cccf558a) re-ided their VERIFIER record
to c-0318 while my claim sat unpushed (push rejected non-ff). My claim
commit f3910be9e6 was NEVER PUSHED, so the re-id to c-0319 is a
pre-push fix on my own unpushed bytes (no history rewrite, F36).
Merge rule (Art. 29(e)): take the remote registry as base, append my
c-0319 EXECUTOR entry + session block; counter -> c-0320.
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAIMS = REPO / "eval" / "work_claims.json"
OLD, NEW = "c-0318", "c-0319"


def main() -> int:
    remote = subprocess.run(
        ["git", "show", "origin/queue/dev12_r7:eval/work_claims.json"],
        capture_output=True, text=True, cwd=REPO, check=True).stdout
    base = json.loads(remote)

    mine = json.loads(CLAIMS.read_text(encoding="utf-8"))
    my_claims = [c for c in mine["claims"]
                 if c.get("session_id") == "builder-r203s1"]
    assert my_claims and my_claims[0]["claim_id"] == OLD

    from collections import Counter
    ids = [c["claim_id"] for c in base["claims"]]
    assert NEW not in ids, "c-0319 already taken remotely — re-check"
    dups = [k for k, v in Counter(ids).items() if v > 1]
    assert not dups, f"remote dups: {dups}"

    my_claims[0]["claim_id"] = NEW
    base["claims"].append(my_claims[0])
    for sid, s in mine.get("sessions", {}).items():
        base.setdefault("sessions", {}).setdefault(sid, s)

    CLAIMS.write_text(json.dumps(base, indent=1, ensure_ascii=False)
                      + "\n", encoding="utf-8")
    (REPO / "eval" / "claim_next_id.txt").write_text(
        "c-0320\n", encoding="utf-8")
    print(f"re-ided my claim {OLD} -> {NEW}; registry merged on remote "
          f"base; counter -> c-0320")
    return 0


if __name__ == "__main__":
    sys.exit(main())
