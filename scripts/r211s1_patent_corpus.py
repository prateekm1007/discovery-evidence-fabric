#!/usr/bin/env python3
"""r211s1_patent_corpus.py — D1 foundation for combinatorial recombination.

Real patent records fetched from Google Patents' public XHR query endpoint
(no key, no fabrication). Domain: closed-loop insulin delivery / analyte
sensing + fluid dispensing (simglucose is the validated CPU simulator).

Each record carries publication number, title, snippet, priority/filing/
grant/publication dates, inventor and assignee as returned by the source;
the source URL is recorded for re-verification (Art. 8: patent evidence is
not patent truth — these are evidence objects, not novelty determinations).
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "eval" / "r211s1_patent_corpus"
OUT.mkdir(exist_ok=True, parents=True)
QUERY = "insulin pump glucose sensor closed-loop delivery"
BEFORE = "priority:20200101"
TARGET = 24
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120 Safari/537.36")


def fetch_page(page: int) -> list:
    inner = urllib.parse.quote(
        f"q={urllib.parse.quote(QUERY)}&before={BEFORE}&num=100&page={page}",
        safe="")
    url = "https://patents.google.com/xhr/query?url=" + inner + "&exp="
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        doc = json.loads(r.read().decode("utf-8", "replace"))
    out = []
    for cluster in (doc.get("results", {}).get("cluster") or []):
        for item in cluster.get("result") or []:
            p = item.get("patent") or {}
            if not p.get("publication_number"):
                continue
            out.append({
                "publication_number": p["publication_number"],
                "title": re.sub(r"<[^>]+>", "", p.get("title", "")).strip(),
                "snippet": re.sub(r"<[^>]+>", "", p.get("snippet", "")).strip(),
                "priority_date": p.get("priority_date"),
                "filing_date": p.get("filing_date"),
                "grant_date": p.get("grant_date"),
                "publication_date": p.get("publication_date"),
                "inventor": p.get("inventor"),
                "assignee": p.get("assignee"),
                "source_url": f"https://patents.google.com/patent/{p['publication_number']}/en",
            })
    return out


def main() -> None:
    seen, records = set(), []
    for page in range(0, 3):
        try:
            batch = fetch_page(page)
        except Exception as e:  # noqa: BLE001 typed fetch failure
            print(f"page {page} fetch failed: {type(e).__name__}: {e}")
            continue
        for rec in batch:
            if rec["publication_number"] in seen:
                continue
            seen.add(rec["publication_number"])
            records.append(rec)
        if len(records) >= TARGET:
            break
        time.sleep(1)
    records = records[:TARGET]
    doc = {
        "record": "R211S1_PATENT_CORPUS/1.0.0",
        "domain": "closed-loop insulin delivery (simglucose CPU simulator)",
        "query": QUERY, "before": BEFORE,
        "source": "patents.google.com/xhr/query (public, no key)",
        "n": len(records),
        "epistemic_class": "PRIOR_ART_EVIDENCE (provenance), not a novelty verdict",
        "patents": records,
    }
    p = OUT / "corpus.json"
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                 encoding="utf-8")
    print(json.dumps({"n": len(records),
                      "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                      "first": [r["publication_number"] for r in records[:5]],
                      "last": [r["publication_number"] for r in records[-3:]]},
                     indent=1))


if __name__ == "__main__":
    main()
