#!/usr/bin/env python3
"""r210s1_poll.py — running tally of the ph_min gate from the item
bytes (byte-resume-safe; read-only)."""
import json
from pathlib import Path

OUT = Path("/home/z/my-project/discovery-evidence-fabric/"
           "eval/r210s1_ph_gate")
w = l = t = inc = 0
for p in sorted(OUT.glob("item_*.json")):
    v = json.loads(p.read_text(encoding="utf-8")).get("verdict")
    if v == "WIN":
        w += 1
    elif v == "LOSS":
        l += 1
    elif v == "TIE":
        t += 1
    else:
        inc += 1
print(f"tally: {w}W/{l}L/{t}T (+{inc} incomplete) of "
      f"{w + l + t + inc}/24")
