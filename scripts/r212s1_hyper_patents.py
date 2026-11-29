#!/usr/bin/env python3
"""r212s1_hyper_patents.py — D2 pool-fit: re-mine CONTROL patents that
address HYPERGLYCEMIA, the failure mode of the hard high-carb DEV episodes.

The original mined pool was dominated by hypo-safety (suspend/reduce).
Queries target super-bolus, meal anticipation/pre-bolus, and predictive
high-glucose correction. Real Google Patents records only; no fabricated
publication numbers. Hardware titles rejected.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "eval" / "r212s1_hyper_patents"
OUT.mkdir(exist_ok=True, parents=True)
QUERIES = [
    "super bolus insulin pump method",
    "pre-bolus meal announcement insulin delivery timing",
    "predictive high glucose correction bolus insulin pump",
    "aggressive insulin dosing hyperglycemia correction closed loop",
    "meal detection carbohydrate estimation bolus delivery control",
]
BEFORE = "priority:20200101"
HARDWARE = ("reservoir", "seal", "patch pump", "cannula", "catheter",
            "housing", "adhesive", "needle", "tubing", "cartridge",
            "infusion set", "syringe")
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
            num, title = p.get("publication_number"), re.sub(
                r"<[^>]+>", "", p.get("title", "")).strip()
            if not num or any(h in title.lower() for h in HARDWARE):
                continue
            out.append({
                "publication_number": num, "title": title,
                "snippet": re.sub(r"<[^>]+>", "", p.get("snippet", "")).strip(),
                "priority_date": p.get("priority_date"),
                "publication_date": p.get("publication_date"),
                "inventor": p.get("inventor"), "assignee": p.get("assignee"),
                "source_url": f"https://patents.google.com/patent/{num}/en",
                "query": query,
            })
    return out


def main() -> None:
    seen, recs = set(), []
    for q in QUERIES:
        try:
            batch = fetch(q)
        except Exception as e:  # noqa: BLE001 typed fetch failure
            print(f"query failed: {q}: {type(e).__name__}")
            continue
        for r in batch:
            if r["publication_number"] in seen:
                continue
            seen.add(r["publication_number"])
            if any(k in (r["title"] + " " + r["snippet"]).lower()
                   for k in ("bolus", "hyperglyc", "meal", "pre-bolus",
                             "anticipat", "correction", "dose")):
                recs.append(r)
        time.sleep(1)
    doc = {
        "record": "R212S1_HYPER_PATENTS/1.0.0",
        "authority": "owner D2: re-mine patents addressing the hyperglycaemic failure mode",
        "source": "patents.google.com/xhr/query (public, no key)",
        "queries": QUERIES, "n_total_seen": len(seen),
        "n_hyper": len(recs), "patents": recs[:24],
        "evidence_class": "PRIOR_ART_EVIDENCE, not novelty truth",
    }
    p = OUT / "hyper_patents.json"
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                 encoding="utf-8")
    print(json.dumps({"n_hyper": doc["n_hyper"], "committed": len(doc["patents"]),
                      "first": [r["publication_number"]
                                for r in doc["patents"][:6]]}, indent=1))


if __name__ == "__main__":
    main()
