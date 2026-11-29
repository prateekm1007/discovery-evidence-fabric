#!/usr/bin/env python3
"""Re-id the unpushed r201s2 claim c-0314 -> c-0315 after the parallel
session's registry heal (cf495ebb9) took c-0314 for their VERIFIER
record. My claim commit was NEVER PUSHED (push rejected non-ff), so the
re-id is a pre-push fix on my own unpushed bytes — no history rewrite
(F36). One id per entry (the registry convention the heal itself cites).
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAIMS = REPO / "eval" / "work_claims.json"
OLD, NEW = "c-0314", "c-0315"


def main() -> int:
    d = json.loads(CLAIMS.read_text(encoding="utf-8"))
    claims = d["claims"]
    mine = [c for c in claims if c["claim_id"] == OLD
            and c.get("work_id") == "r201s2-d3-physics-binding-and-gpt-transport"]
    if not mine:
        print("my claim not found under c-0314 — nothing to re-id")
        return 1
    if any(c["claim_id"] == NEW for c in claims):
        print(f"{NEW} already taken — abort")
        return 1
    mine[0]["claim_id"] = NEW
    CLAIMS.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    # counter: remote is at c-0315; after taking c-0315 the next is c-0316
    (REPO / "eval" / "claim_next_id.txt").write_text(
        "c-0316\n", encoding="utf-8")
    r = subprocess.run(["git", "rev-parse", "--short=10", "HEAD"],
                       capture_output=True, text=True, cwd=REPO)
    print(f"re-ided my claim {OLD} -> {NEW}; counter -> c-0316; "
          f"HEAD={r.stdout.strip()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
