#!/usr/bin/env python3
"""r211s1_patent_corpus.py — D1(a)+(b): build the insulin-delivery
patent corpus from LIVE bytes (claim c-0330, r211s1-patent-corpus).

v2 — TYPED DESIGN CHANGE after the v1 catch: memory-candidate patent
numbers are EXCLUDED entirely. The v1 run live-fetched every
memory-proposed number and the pages came back as DIFFERENT
inventions (surgical needles, intraocular lenses, gangway
endframes) — LLM patent-number memory is unreliable and the live
fetch is what caught it. v2 admits ONLY numbers that appear in
live web-search result bytes (z-ai web_search, 22 queries over the
closed-loop / bolus / predictive-suspend / MPC / PID / CGM space)
— every corpus entry is then live-fetched from patents.google.com
(HTTP 200 + parseable title+abstract) and must PASS a domain
relevance filter on the LIVE title+abstract (insulin|glucose|
diabet|glyc|pancrea|bolus|hypoglyc). Anything that 404s, fails to
parse, or is off-topic is DROPPED with a typed reason — never
guessed, never padded.

Term-status is an ESTIMATE from live dates (US 20-year term),
typed as estimate, not legal status.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path("/home/z/my-project/discovery-evidence-fabric")
OUT = REPO / "eval" / "r211s1_patent_corpus"
SEARCH_DIR = Path("/tmp/patent_search")
QUERIES = [
    "closed-loop insulin delivery system patent US",
    "artificial pancreas insulin pump control algorithm patent US",
    "insulin bolus calculator patent US patent number",
    "predictive low glucose suspend insulin pump patent",
    "model predictive control insulin dosing patent US",
    "CGM continuous glucose monitor insulin feedback patent US",
    "PID closed loop insulin delivery patent number",
    "automated insulin delivery system patent US google patents",
    "insulin pump basal rate control patent",
    "glucose prediction model insulin dosing patent",
    "hypoglycemia prediction suspend insulin patent",
    "hybrid closed loop insulin patent US patent",
    "insulin sensitivity factor bolus patent US",
    "glucagon dual hormone artificial pancreas patent",
    "insulin titration algorithm patent US",
    "continuous subcutaneous insulin infusion patent US",
    "type 1 diabetes closed loop control patent number",
    "medtronic minimed closed loop insulin patent",
    "bolus calculator patent US patent number diabetes",
    "insulin pharmacokinetic model dosing patent US",
    "insulin pump safety occlusion detection patent US",
    "adaptive insulin dosing feedback control patent US",
]

URL_RE = re.compile(
    r"patents\.google\.com/patent/(US\d{5,}[A-Z]\d{0,1})/en")
NAME_RE = re.compile(
    r'"name": *"(US\d{5,}[A-Z]\d{0,1})\s*[–\-]\s*([^"]{5,200})"')
REL_RE = re.compile(
    r"insulin|glucose|diabet|glyc|pancrea|bolus|hypoglyc", re.I)
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) "
                         "AppleWebKit/537.36 (KHTML, like Gecko)"}


def collect_candidates() -> tuple[dict[str, str], dict[str, list[int]]]:
    """Numbers + titles from the live search bytes; every candidate
    carries the queries it came from (provenance custody)."""
    cand: dict[str, str] = {}
    src: dict[str, list[int]] = {}
    for f in sorted(SEARCH_DIR.glob("q*.json")):
        try:
            qn = int(f.stem[1:])
        except ValueError:
            continue
        raw = f.read_text(encoding="utf-8", errors="replace")
        for m in NAME_RE.finditer(raw):
            cand.setdefault(m.group(1), html.unescape(m.group(2)))
            src.setdefault(m.group(1), []).append(qn)
        for m in URL_RE.finditer(raw):
            cand.setdefault(m.group(1), "")
            src.setdefault(m.group(1), []).append(qn)
    for k in src:
        src[k] = sorted(set(src[k]))
    return cand, src


def fetch_patent(num: str) -> dict | None:
    """Live-fetch the Google Patents page; None = drop (typed)."""
    url = f"https://patents.google.com/patent/{num}/en"
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=40) as r:
            if r.status != 200:
                return None
            page = r.read().decode("utf-8", errors="replace")
    except Exception:
        return None

    def meta(n: str) -> str | None:
        m = re.search(rf'<meta name="{n}" content="([^"]*)"', page)
        return html.unescape(m.group(1)) if m else None

    title = meta("DC.title") or meta("citation_title")
    abstract = meta("description") or meta("DC.description")
    if not title or not abstract or len(abstract) < 80:
        return None
    return {
        "patent_number": num,
        "title": title.strip()[:400],
        "abstract": abstract.strip()[:2600],
        "url": url,
        "grant_or_publication_date": meta(
            "citation_patent_publication_date"),
        "filing_date": meta("citation_patent_filing_date"),
        "fetched": "live-google-patents",
    }


def term_estimate(date: str | None, num: str) -> str:
    if date and re.match(r"\d{4}", date):
        y = int(date[:4])
        return ("ESTIMATE expired (20y term from a filing on or "
                f"before {y}+20)" if y <= 2005 else
                f"ESTIMATE possibly in force (publication {y})")
    return "ESTIMATE unknown-era; status not asserted"


def main() -> int:
    OUT.mkdir(exist_ok=True, parents=True)
    cand, src = collect_candidates()
    print(f"search-derived US candidates: {len(cand)}")
    # provenance custody: commit the raw search bytes
    (OUT / "search_bytes").mkdir(exist_ok=True)
    for f in sorted(SEARCH_DIR.glob("q*.json")):
        shutil.copy(f, OUT / "search_bytes" / f.name)
    corpus: dict[str, dict] = {}
    dropped: list[dict] = []
    for num in sorted(cand):
        rec = fetch_patent(num)
        if rec is None:
            dropped.append({"patent_number": num,
                            "from_queries": src[num],
                            "why_dropped":
                                "fetch failed or title/abstract "
                                "unparseable"})
            print(f"  DROP(fetch) {num}")
            continue
        if not (REL_RE.search(rec["title"] or "")
                or REL_RE.search(rec["abstract"] or "")):
            dropped.append({"patent_number": num,
                            "from_queries": src[num],
                            "live_title": rec["title"][:120],
                            "why_dropped":
                                "off-topic per live title+abstract "
                                "(domain relevance filter)"})
            print(f"  DROP(topic) {num} :: {rec['title'][:60]}")
            continue
        rec["from_queries"] = src[num]
        rec["term_status_estimate"] = term_estimate(
            rec["grant_or_publication_date"], num)
        corpus[num] = rec
        print(f"  OK   {num} :: {rec['title'][:66]}")
        time.sleep(1.0)
    doc = {
        "record": "R211S1_PATENT_CORPUS/2.0.0",
        "claim": "c-0330",
        "domain": ("artificial pancreas / insulin delivery "
                   "(simglucose is the validated simulator, owner "
                   "clause b)"),
        "provenance": (
            "candidates ONLY from live z-ai web_search result bytes "
            "(22 queries, raw bytes committed under search_bytes/); "
            "every entry live-fetched from patents.google.com (HTTP "
            "200 + parseable title+abstract) and domain-relevance "
            "filtered on the LIVE title+abstract. Memory-candidate "
            "numbers are EXCLUDED (v1 typed finding: live fetches of "
            "memory-proposed numbers returned different inventions — "
            "number memory is unreliable; see dropped_candidates in "
            "git history). No fabricated numbers, no reconstructed "
            "abstracts."),
        "n_patents": len(corpus),
        "queries": QUERIES,
        "patents": sorted(corpus.values(),
                          key=lambda r: r["patent_number"]),
        "dropped_candidates": dropped,
        "v1_typed_finding": (
            "v1 admitted 25 memory-candidate numbers; live fetches "
            "of 22 of them succeeded technically but returned "
            "unrelated inventions (surgical needles, intraocular "
            "lenses, arterial spin labeling, gangway endframes) — "
            "caught by the live fetch + relevance filter, none "
            "entered this corpus"),
    }
    (OUT / "corpus.json").write_text(
        json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(f"corpus: {len(corpus)} verified patents, "
          f"{len(dropped)} dropped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
