#!/usr/bin/env python3
"""r211s1_mechanism_extract.py — D1(c): LLM mechanism extraction from the
committed real patent corpus, as structured JSON with source grounding.

Each extracted record carries the source publication_number and the exact
snippet the model saw (Art. 1/8: no fabricated mechanism, evidence is the
source span, not the model's paraphrase). One LLM call per 12 patents.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
from r186s1_ablation_run import agnes, env_keys  # noqa: E402

CORPUS = REPO / "eval" / "r211s1_patent_corpus" / "corpus.json"
OUT = REPO / "eval" / "r211s1_patent_corpus" / "mechanisms.json"


def extract(batch: list, keys: dict) -> list:
    prompt = (
        "You are a patent mechanism extractor. For EACH patent below, "
        "extract ONLY the core mechanism that is ACTUALLY described in "
        "the snippet. Output a JSON list with one object per patent, "
        "each with: publication_number (copy exactly), mechanism_name, "
        "physical_principle, parameters (list of short strings), "
        "constraints (list of short strings). Do not add mechanisms not "
        "present in the snippet. Answer ONLY JSON.\n\n"
        + "\n\n".join(
            f"{i+1}. {r['publication_number']} | {r['title']}\n"
            f"SNIPPET: {r['snippet'][:700]}"
            for i, r in enumerate(batch))
    )
    raw = agnes(prompt, keys, what="r211 mechanism extraction")
    m = re.search(r"\[[\s\S]*\]|\{[\s\S]*\}", raw or "")
    if not m:
        raise SystemExit("typed extraction failure: no JSON")
    doc = json.loads(m.group(0))
    return doc if isinstance(doc, list) else doc.get("mechanisms", [])


def main() -> None:
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    pats = corpus["patents"]
    keys = env_keys()
    out = []
    for start in range(0, len(pats), 12):
        batch = pats[start:start + 12]
        got = extract(batch, keys)
        by_id = {str(r.get("publication_number")): r for r in got}
        for p in batch:
            r = by_id.get(p["publication_number"], {})
            out.append({
                "publication_number": p["publication_number"],
                "source_snippet": p["snippet"],
                "source_url": p["source_url"],
                "mechanism_name": str(r.get("mechanism_name") or
                                      "EXTRACTION_MISSING"),
                "physical_principle": str(r.get("physical_principle") or ""),
                "parameters": r.get("parameters") or [],
                "constraints": r.get("constraints") or [],
            })
        print(f"extracted {min(start+12, len(pats))}/{len(pats)}", flush=True)
    doc = {
        "record": "R211S1_MECHANISM_EXTRACT/1.0.0",
        "source_corpus_sha256": __import__("hashlib").sha256(
            CORPUS.read_bytes()).hexdigest(),
        "n": len(out),
        "extraction_failures": sum(1 for r in out
                                   if r["mechanism_name"] == "EXTRACTION_MISSING"),
        "mechanisms": out,
    }
    OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    print(json.dumps({"n": len(out), "failures": doc["extraction_failures"]},
                     indent=1))


if __name__ == "__main__":
    main()
