#!/usr/bin/env python3
"""r200s1_redisclose.py — re-type the full blank-line trailer set.

The rebase resolution started from the peer's registry base, which
carried only the pre-existing 44 disclosures; my 26 disclosures from
the pre-rebase commit were computed against a DIFFERENT base and only
partially re-applied. This script re-derives the complete set the way
r200s1_claims_update.py did (scan HEAD history for commits with no
parseable Session trailer, skip already-disclosed), so the registry
matches the tree it ships in."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REG = REPO / "eval" / "work_claims.json"
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

d = json.loads(REG.read_text(encoding="utf-8"))
tv = d.setdefault("trailer_violations", [])
disclosed = [str(v.get("sha") or "") for v in tv]

root = subprocess.run(
    ["git", "log", "--reverse", "--diff-filter=A", "--format=%H",
     "--", "eval/work_claims.json"], capture_output=True, text=True,
    cwd=REPO).stdout.split()[0]
log = subprocess.run(
    ["git", "log", "--format=%H", f"{root}..HEAD"],
    capture_output=True, text=True, cwd=REPO).stdout.split()

n = 0
for csha in log:
    sess = subprocess.run(
        ["git", "log", "-1", "--format=%(trailers:key=Session,valueonly)",
         csha], capture_output=True, text=True, cwd=REPO).stdout.strip()
    if sess:
        continue
    wid = subprocess.run(
        ["git", "log", "-1", "--format=%(trailers:key=Work-Id,valueonly)",
         csha], capture_output=True, text=True, cwd=REPO).stdout.strip()
    body_sess = ""
    msg = subprocess.run(
        ["git", "log", "-1", "--format=%B", csha],
        capture_output=True, text=True, cwd=REPO).stdout
    for ln in msg.splitlines():
        if ln.startswith("Session:"):
            body_sess = ln.split(":", 1)[1].strip()
    if not (wid or body_sess):
        continue
    if any(csha.startswith(s) for s in disclosed if s):
        continue
    tv.append({
        "detected_at": now,
        "detected_by": "builder-r200s1",
        "sha": csha[:12],
        "finding": "commit lacks parseable Session:/Work-Id: trailers "
                   "(Art. 29(a)) — the message carries both lines but a "
                   "BLANK LINE between them ends git's trailer block, "
                   "so Session parses as body text",
        "session_attribution": body_sess or "(unattributed in message)",
        "work_id": wid or "(none)",
        "remediation": "typed violation, history never rewritten "
                       "(F36); re-typed on rebase against this tree",
        "status": "remediated",
    })
    n += 1

REG.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n",
               encoding="utf-8")
print(f"re-typed {n}; total trailer_violations: {len(tv)}")
