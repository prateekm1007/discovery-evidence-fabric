#!/usr/bin/env python3
"""r212s1_control_patents.py — D1: re-mine CONTROL-ALGORITHM patents.

The r211 corpus was 11/24 pump hardware, unscorable by a glucose-dynamics
simulator. This query set targets control mechanisms only: predictive low-
glucose suspend, MPC, adaptive basal, bolus calculator, Kalman filtering.
Hardware titles are deterministically rejected. Real records from Google
Patents; no fabricated publication numbers.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "eval" / "r212s1_control_patents"
OUT.mkdir(exist_ok=True, parents=True)
QUERIES = [
    "predictive low glucose suspend insulin delivery method",
    "model predictive control artificial pancreas insulin dosing",
    "adaptive basal insulin delivery control algorithm",
    "bolus calculator carbohydrate insulin dose determination",
    "Kalman filter glucose prediction insulin infusion control",
]
BEFORE = "priority:20200101"
HARDWARE = ("reservoir", "seal", "patch pump", "cannula", "catheter",
            "housing", "adhesive", "needle", "tubing", "cartridge",
            "infusion set", "wearable device", "syringe")
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120 Safari/537.36")


def fetch(query: str) -> list:
    inner = urllib.parse.quote(
        f"q={urllib.parse.quote(query)}&before={BEFORE}&num=100", safe="")
    url = "https://patents.google.com/xhr/query?url=" + inner + "&exp="
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        doc = json.loads(r.read().decode("utf-8", "replace"))
    out = []
    for cluster in (doc.get("results", {}).get("cluster") or []):
        for item in cluster.get("result") or []:
            p = item.get("patent") or {}
            num = p.get("publication_number")
            title = re.sub(r"<[^>]+>", "", p.get("title", "")).strip()
            if not num:
                continue
            out.append({
                "publication_number": num,
                "title": title,
                "snippet": re.sub(r"<[^>]+>", "", p.get("snippet", "")).strip(),
                "priority_date": p.get("priority_date"),
                "publication_date": p.get("publication_date"),
                "inventor": p.get("inventor"),
                "assignee": p.get("assignee"),
                "source_url": f"https://patents.google.com/patent/{num}/en",
            })
    return out


def classify(rec: dict) -> str:
    t = rec["title"].lower()
    s = (rec["snippet"] or "").lower()
    if any(h in t for h in HARDWARE):
        return "HARDWARE_REJECTED"
    if any(k in (t + " " + s) for k in (
            "predictive", "suspend", "model predictive", "mpc",
            "adaptive", "basal", "bolus calculator", "kalman",
            "controller", "control algorithm", "dose determination",
            "closed-loop", "feedback")):
        return "CONTROL"
    return "UNCLASSIFIED"


def main() -> None:
    seen, recs = set(), []
    for q in QUERIES:
        try:
            batch = fetch(q)
        except Exception as e:  # noqa: BLE001 typed
            print(f"query failed: {q}: {type(e).__name__}")
            continue
        for r in batch:
            if r["publication_number"] in seen:
                continue
            seen.add(r["publication_number"])
            r["query"] = q
            r["class"] = classify(r)
            if r["class"] == "CONTROL":
                recs.append(r)
        time.sleep(1)
    doc = {
        "record": "R212S1_CONTROL_PATENTS/1.0.0",
        "source": "patents.google.com/xhr/query (public, no key)",
        "queries": QUERIES,
        "hardware_filter": HARDWARE,
        "n_total_seen": len(seen),
        "n_control": len(recs),
        "patents": recs[:24],
        "evidence_class": "PRIOR_ART_EVIDENCE, not novelty truth",
    }
    p = OUT / "control_patents.json"
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                 encoding="utf-8")
    print(json.dumps({"n_control": doc["n_control"],
                      "committed": len(doc["patents"]),
                      "first": [r["publication_number"]
                                for r in doc["patents"][:6]]}, indent=1))


if __name__ == "__main__":
    main()
