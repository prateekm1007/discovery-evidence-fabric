"""discovery_fabric/engine/run.py — D6 conductor. Orchestration ONLY.

Executes the D8 loop (15 stages; R515 removed the IMPROVE linear
placeholder — the kill-point operation lives post-rank, see below):

  PROBLEM -> RETRIEVE -> FREEZE -> PREMISE_GATE -> SYNTHESIZE
          -> VERIFY -> MECHANISM_SPACE -> COLLISION -> PHYSICS
          -> ATTACK -> CONTRADICTION -> KILLER_EXPERIMENT
          -> ADJUDICATION -> CLASSIFY -> NEXT_BEST_ACTION -> RANK

Post-rank, and ONLY when gauntlet kill evidence exists, the
Directive-1 pipeline invokes the IMPROVE operation
(improve_stage.run_improve, the single canonical mutation
implementation) through the same env.run_stage protocol.

No business logic lives here. Every stage persists its envelope snapshot to
the run directory (no manual file editing between stages — D8). Stage failures
are recorded explicitly; dependent downstream stages record
SKIPPED_UPSTREAM_FAILURE; the run always terminates with an honest
final_state.json (never a fabricated green path — Art. IV/VI).

Cemetery UPDATE (append-only negative knowledge) runs at conductor level
after the loop if and only if the final status is a KILL/REJECT with a
recorded reason (D9 output: cemetery updates).
"""
from __future__ import annotations

import argparse
import json
import hashlib
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .candidate import Candidate, StageFailure, canonical_json, sha256_obj, utc_now
from . import adapters as _adapters
from .adapters import ADAPTERS, STAGE_ORDER
from . import stage_entry  # R399 W2: the one shared entry-justification helper
from . import call_context as _cctx  # R451-C1.3-3: run-level call provenance

REPO_ROOT = Path(__file__).resolve().parents[2]
# Stages whose failure is FATAL to the run (nothing downstream is meaningful)
# vs stages that fail explicit but allow the loop to continue.
# R394 s6: PREMISE_GATE is fatal — a malformed/false premise makes every
# downstream stage meaningless, and burning candidate-generation compute
# after detection is forbidden by directive.
FATAL_STAGES = {"SYNTHESIZE", "PREMISE_GATE"}

# If a stage failed, which later stages are meaningless without it?
DOWNSTREAM_BLOCKERS = {
    # R397: PHYSICS is in every downstream set — after a premise
    # fatality or synthesis failure the physics stage must record
    # SKIPPED_UPSTREAM_FAILURE like every other discovery stage (it
    # has no mechanism to evaluate; executing it after a fatality
    # recorded a misleading OK — found live by the R396 P3 probe
    # against the local instance, fixed with a pinned test).
    "PREMISE_GATE": {"SYNTHESIZE", "VERIFY", "MECHANISM_SPACE", "COLLISION", "PHYSICS", "ATTACK", "CONTRADICTION",
                     "KILLER_EXPERIMENT", "ADJUDICATION",
                     "CLASSIFY",
                     "NEXT_BEST_ACTION", "RANK"},
    "SYNTHESIZE": {"VERIFY", "MECHANISM_SPACE",
                   "COLLISION", "PHYSICS", "ATTACK", "CONTRADICTION",
                   "KILLER_EXPERIMENT", "ADJUDICATION",
                   "CLASSIFY", "NEXT_BEST_ACTION", "RANK"},
    # R401: MECHANISM_SPACE consumes the frozen evidence � a retrieval
    # failure leaves it nothing to structure (SKIPPED_UPSTREAM_FAILURE,
    # the recorded refusal � never OK-on-empty-input)
    "RETRIEVE": {"FREEZE", "VERIFY", "SYNTHESIZE", "MECHANISM_SPACE"},

}


#: R515: stage_IMPROVE.json statuses that prove the kill-point
#: mutation spend already happened (any of them). The resume guard
#: consults exactly this set — never a subset, never an inference.
IMPROVE_EXECUTED_STATUSES = frozenset({
    "CHILDREN_ADMITTED", "NO_CHILD_ADMITTED", "NO_KILL_EVIDENCE",
    "IMPROVEMENT_BLOCKED_TRANSPORT", "DISABLED_BY_OPERATOR"})


def improve_kill_point_resume_state(out_dir: Any) -> tuple:
    """R515: the kill-point resume predicate (a pure predicate over
    run-dir bytes, extracted for testability — not a framework).

    Returns (already_done, status): already_done True iff
    stage_IMPROVE.json carries an executed outcome — the mutation
    spend is never re-burned (R401 resume discipline, Art. X: the
    record on disk is the authority). Missing/corrupt/unparseable
    file, or a non-executed status (e.g. DEFERRED_TO_KILL_POINT or a
    stage_IMPROVE_FAILURE record), returns (False, status-or-None):
    re-execution is safe because no executed outcome exists on disk.
    Never raises (fail-open to re-execution, disclosed by the
    caller-visible status).
    """
    try:
        raw = (Path(out_dir) / "stage_IMPROVE.json").read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001 — missing/unreadable: not done
        return (False, None)
    try:
        status = (json.loads(raw) or {}).get("status")
    except Exception:  # noqa: BLE001 — corrupt record: not done
        return (False, None)
    return (status in IMPROVE_EXECUTED_STATUSES, status)


def _cemetery_sandbox_path(out_dir: Any) -> Path:
    """Dry-run cemetery sandbox path (fail-closed): the sandbox file
    must resolve INSIDE the run out-dir. A path escaping the run
    directory raises ValueError (the run is refused — never writes
    outside). Resolved (symlinks/.. eliminated) before the
    containment check, so traversal cannot sneak past it."""
    base = Path(out_dir).resolve()
    box = base / "cemetery" / "CEMETERY.json"
    try:
        box.relative_to(base)
    except ValueError:
        raise ValueError(
            "dry-run cemetery sandbox escapes the run directory "
            f"(out={out_dir}) — run refused (fail closed)")
    return box


def ms_pool_admission_split(ms_candidates: Any) -> tuple:
    """R139 DIR-3 (the auditor's lifecycle-enforcement mandate): split
    the mechanism-space candidates at the ACTUAL ENGINE BOUNDARY — the
    gauntlet pool build. Returns (admissible, ungrounded).

    The R138 lifecycle labels were ADDED in adapters.py but this file
    appended EVERY retained candidate to the post-rank pool regardless
    of discovery_admissible — the admission rule existed as a label,
    not as a gate. Now:
      - a candidate joins the AUTOMATIC gauntlet (collision -> spec ->
        physics -> attack -> rank -> package) only when its lifecycle
        says EVIDENCE_GROUNDED_CANDIDATE / discovery_admissible=True;
      - everything else is the UNGROUNDED tier: RETAINED (the creative
        work is never discarded — the R138 directive), flagged
        enrichment_required, and routed to the enrichment executor;
      - legacy envelopes that predate the lifecycle fields (no
        discovery_admissible key) are treated as UNGROUNDED — an
        unlabeled candidate is NOT an admissible candidate (fail
        closed, Art. 3).

    This function IS the production gate (the engine loop calls it;
    tests call the same function — functional coverage of the real
    boundary, not source-text patterns)."""
    admissible, ungrounded = [], []
    for c in (ms_candidates or []):
        if not isinstance(c, dict) or not c.get("candidate_id"):
            continue
        _lc = str(c.get("candidate_lifecycle") or "")
        if (c.get("discovery_admissible") is True
                and (_lc == "EVIDENCE_GROUNDED_CANDIDATE"
                     # the enrichment path's grounded variant — the
                     # full provenance trail rides the candidate
                     or _lc == "EVIDENCE_GROUNDED_CANDIDATE_ENRICHED")):
            admissible.append(c)
        else:
            c.setdefault("enrichment_required", True)
            c.setdefault("candidate_lifecycle", "UNGROUNDED_HYPOTHESIS")
            c.setdefault("discovery_admissible", False)
            ungrounded.append(c)
    return admissible, ungrounded


def _verbatim_quote_anchors(items: List[Dict[str, Any]],
                            mech_text: str,
                            n_words: int = 8,
                            max_quotes: int = 2) -> List[Dict[str, Any]]:
    """R142 DIR-3 (the quote-anchored re-generation): extract VERBATIM
    >=n-word spans from the retrieved records that TOPICALLY overlap
    the hypothesis's mechanism terms — the anchor the regeneration
    step must reproduce word-for-word so the canonical verbatim
    binding can fire (the measured v3 cause: paraphrase-only
    hypotheses never contain an 8-word verbatim span, so the
    binding instrument cannot fire; re-verifying the SAME text can
    never fix that — the TEXT must be re-generated from the quote).

    Normalization-identical with mechanism_space's binding gram
    search (lowercase [a-z0-9]+ tokens), but the span is SLICED FROM
    THE RAW record text (character offsets over the raw string) so
    the emitted quote is a genuine verbatim substring. Quotes are
    ranked by content-word overlap with the hypothesis (topical
    anchor, never a random span)."""
    import re as _re
    toks_m = [t for t in _re.findall(r"[a-z0-9]+",
                                     str(mech_text or "").lower())]
    if len(toks_m) < 3:
        return []
    stop = {"the", "a", "an", "of", "to", "and", "in", "on", "for",
            "with", "by", "from", "at", "is", "are", "be", "was",
            "were", "that", "this", "it", "as", "or", "can", "will",
            "when", "into", "than", "then", "its", "their"}
    mech_set = set(toks_m) - stop
    if not mech_set:
        return []
    quotes = []
    for it in (items or []):
        if not isinstance(it, dict):
            continue
        raw = " ".join(str(it.get(k) or "") for k in
                       ("title", "abstract", "text", "content",
                        "summary", "_record_text")).strip()
        if not raw:
            continue
        # token -> (start, end) character offsets over the RAW text
        spans = [(m.group(), m.start(), m.end())
                 for m in _re.finditer(r"[A-Za-z0-9]+", raw)]
        toks = [s[0].lower() for s in spans]
        if len(toks) < n_words:
            continue
        best = None
        for i in range(len(toks) - n_words + 1):
            gram = toks[i:i + n_words]
            overlap = len(set(gram) - stop & mech_set)
            # topical overlap (content words shared with the
            # hypothesis); require at least 2 shared content words
            if overlap >= 2 and (best is None or overlap > best[0]):
                best = (overlap, i)
        if best is None:
            continue
        i = best[1]
        quote = raw[spans[i][1]:spans[i + n_words - 1][2]]
        quotes.append({
            "record_id": str(it.get("id") or it.get("item_id") or ""),
            "quote": quote, "overlap": best[0]})
    quotes.sort(key=lambda q: -q["overlap"])
    return quotes[:max_quotes]


def _quote_present(text: str, quote: str, n_words: int = 8) -> bool:
    """The regeneration's compliance check: the anchor quote's
    normalized n-gram appears verbatim in the regenerated text."""
    import re as _re
    def grams(s: str) -> set:
        t = [x for x in _re.findall(r"[a-z0-9]+", s.lower())]
        return set(" ".join(t[i:i + n_words])
                   for i in range(max(0, len(t) - n_words + 1)))
    return " ".join(_re.findall(r"[a-z0-9]+", quote.lower())) in grams(text)


def _frozen_fallback_items(frozen_items: List[Dict[str, Any]],
                           mech: str, cap: int = 5) -> List[Dict[str, Any]]:
    """R143S2 DIR-4 (the quote-anchored broadening, measured cause (a)):
    the fresh enrichment retrieval returned ZERO records for 5 of 7
    attempts in the r142 attempt-1 ledger ("no retrievable records"
    typed) — the deterministic keyword index cannot see these
    mechanisms. The run's FROZEN evidence is the quote source of last
    resort: it is already in custody (identity-true by construction —
    a binding to it resolves against the gate's own set), its text is
    what the canonical verifier reads, and selecting from it needs no
    retrieval at all. Deterministic term-overlap selection (the
    mechanism's content words vs the record text, top-cap, score>0
    only); the same lean-item shape the rest of the chain consumes.
    No new framework (Art. 29): _verbatim_quote_anchors,
    verify_mechanism_support and the R139 resolver are reused as-is."""
    stop = {"the", "and", "for", "with", "that", "this", "from", "into",
            "when", "then", "than", "thus", "such", "each", "any", "all",
            "can", "may", "will", "are", "were", "has", "have", "its",
            "their", "between", "which", "where", "while", "under",
            "over", "after", "before", "during", "without", "within"}
    words = [w for w in
             "".join(ch if ch.isalnum() else " " for ch in mech.lower()
                     ).split()
             if len(w) > 3 and w not in stop]
    if not words:
        return []
    scored = []
    for it in (frozen_items or []):
        if not isinstance(it, dict) or not it.get("id"):
            continue
        f = it.get("fields") or {}
        _t = str((f.get("system") or {}).get("value")
                 or it.get("title") or "")
        _a = str((f.get("abstract") or {}).get("value")
                 or it.get("abstract") or "")
        _rt = f"{_t}. {_a}".strip() or str(it.get("_record_text") or "")
        if not _rt:
            continue
        low = _rt.lower()
        score = sum(1 for w in set(words) if w in low)
        if score > 0:
            scored.append((score, it, _t, _a, _rt))
    scored.sort(key=lambda x: -x[0])
    items = []
    for _score, it, _t, _a, _rt in scored[:cap]:
        items.append({
            "id": it.get("id"),
            "item_id": it.get("id"),
            "content_hash": it.get("content_hash"),
            "fields": {"system": {"value": _t},
                       "abstract": {"value": _a},
                       "mechanism": {"value": _rt},
                       "observed_effect": {"value": _a}},
            "source": it.get("source") or it.get("id"),
            "_record_text": _rt})
    return items


def enrich_ungrounded_hypotheses(problem: Any, ungrounded: List[Dict],
                                 out_dir: Path,
                                 max_enrich: int = 3,
                                 frozen_items: List[Dict] = None
                                 ) -> Dict[str, Any]:
    """R139 DIR-3: the REAL enrichment execution path for ungrounded
    hypotheses — through the EXISTING retrieval and verification
    machinery (no new framework, Art. 29 duplication ban):

      for each hypothesis (bounded by max_enrich — wall-clock honest):
        1. retrieve_fresh_evidence(problem, {"mechanism": <the
           hypothesis's own mechanism terms>}) — the same deterministic
           keyword-form retrieval the evolution channel uses;
        2. build the structured items from the NEW records (the same
           lean-item construction: the record's OWN id + content_hash —
           R139 DIR-2 identity discipline);
        3. verify_mechanism_support (THE canonical instrument) on the
           hypothesis against the NEW items;
        4. resolve the binding identity (the R139 resolver) — R142S1
           FAIL-CLOSED FIX (the FALSE_ID bad admission): the resolver
           runs against the RUN'S FROZEN EVIDENCE SET (frozen_items —
           the set the acceptance recompute uses), NEVER against the
           enrichment's own fresh retrieval items (new_items are an
           unfrozen snapshot; a binding that resolves only against
           them is identity-false against the run's frozen evidence —
           the R142 yield run admitted exactly such a candidate:
           europepmc:29937599, absent from the frozen set). The
           verification (step 3) still reads the new items' text; the
           IDENTITY gate reads the frozen set. A binding absent from
           the frozen set is refused (FALSE_ID_FROZEN, typed) and the
           hypothesis stays HELD_UNGROUNDED — 0 bad admissions;
        5. outcomes:
           - ENRICHED_GROUNDED: the hypothesis grounds on the new
             evidence -> it JOINS the pool (full provenance trail:
             query, retrieved record ids, hashes, support state);
           - STILL_UNGROUNDED / RETRIEVAL_FAILED: the hypothesis stays
             explicitly HELD — recorded in ENRICHMENT_LEDGER.json with
             its typed outcome, never discarded, never treated as
             verified.

    Every step's outcome is recorded per hypothesis (zero silent
    failures — the R139 directions' acceptance)."""
    ledger: Dict[str, Any] = {
        "record": "ENRICHMENT_LEDGER/1.0.0",
        "note": ("the R139 enrichment path: ungrounded hypotheses are "
                 "RETRIED against fresh retrieval of their own "
                 "mechanism terms; grounded-on-enrichment joins the "
                 "pool with its provenance; otherwise explicitly HELD"),
        "attempts": []}
    enriched: List[Dict[str, Any]] = []
    if not ungrounded:
        ledger["n_attempts"] = 0
        return {"ledger": ledger, "enriched": enriched}
    from . import evolution as _ev
    from .mechanism_space import verify_mechanism_support as _verify
    from .adapters import _resolve_binding_identity as _resolve
    import datetime as _dt
    for c in (ungrounded or [])[:max(0, max_enrich)]:
        mech = str(c.get("mechanism") or "")[:400]
        cid = str(c.get("candidate_id"))
        attempt: Dict[str, Any] = {
            "candidate_id": cid,
            "mechanism": mech[:160],
            "hypothesis_lifecycle_before": c.get(
                "candidate_lifecycle")}
        try:
            # R141 DIR-4 (the live-path yield fix): the raw mechanism
            # prose alone starved the deterministic keyword-form
            # retrieval (the v2 desal enrichment attempts returned ZERO
            # records — "no retrievable records" typed). The query now
            # carries the problem's failure_mode + domain terms FIRST
            # and the mechanism terms after (the R142 measured reorder:
            # attempt-1's queries were dominated by the mechanism's
            # abstract operator slugs within the [:6] truncation —
            # Europe PMC returned NO_RESULTS for jargon like "same
            # three arm differential observability anchor"; the
            # concrete domain vocabulary is what the index actually
            # carries). Still deterministic, no new framework.
            _ctx = " ".join(
                str(problem.get(k) or "") for k in
                ("failure_mode", "domain")).strip()
            fresh = _ev.retrieve_fresh_evidence(
                problem, {"mechanism": f"{_ctx} {mech}".strip()},
                snapshot_version="enrichment")
            attempt["retrieval_status"] = fresh.get("status")
            attempt["retrieval_query"] = fresh.get("query")
            attempt["n_retrieved"] = fresh.get("n_items") or 0
            new_items = []
            for rec in (fresh.get("items") or [])[:5]:
                if not isinstance(rec, dict) or not rec.get("id"):
                    continue
                _t = str(rec.get("title") or "")
                _a = str(rec.get("abstract") or "")
                _rt = f"{_t}. {_a}".strip()
                new_items.append({
                    "id": rec.get("id"),
                    "item_id": rec.get("id"),
                    "content_hash": rec.get("content_hash"),
                    "fields": {"system": {"value": _t},
                               "abstract": {"value": _a},
                               "mechanism": {"value": _rt},
                               "observed_effect": {"value": _a}},
                    "source": rec.get("source") or rec.get("id"),
                    "_record_text": _rt})
            if not new_items:
                # R143S2 DIR-4 broadening (measured cause (a)): the
                # fresh retrieval starved — fall back to the run's
                # FROZEN evidence as the quote source (identity-true by
                # construction; typed in the ledger, never silent).
                fb = _frozen_fallback_items(frozen_items, mech) \
                    if frozen_items else []
                if fb:
                    new_items = fb
                    attempt["quote_source"] = "frozen_evidence_fallback"
                    attempt["n_frozen_fallback_items"] = len(fb)
                else:
                    attempt["outcome"] = (
                        "STILL_UNGROUNDED (no retrievable records)")
                    c["enrichment_outcome"] = attempt["outcome"]
                    c["candidate_lifecycle"] = "HELD_UNGROUNDED"
            if new_items:
                attempt["n_structured_new_items"] = len(new_items)
                # R142S1 CUSTODY JOIN (the structural consequence of
                # merging the twin's FALSE_ID_FROZEN gate with the
                # enrichment path): the identity gate resolves against
                # the run's evidence custody — fresh records that stay
                # outside it make EVERY enrichment binding identity-
                # false by construction (the yield bar unreachable).
                # The lawful path (Art. XLIV: new evidence -> new
                # snapshot -> new freeze, never a silent merge): the
                # fresh items JOIN the run's evidence custody as a
                # typed, hash-pinned snapshot — persisted as
                # ENRICHMENT_SNAPSHOT.json (ids + content_hashes +
                # snapshot_hash) AND appended to the custody list the
                # gate reads (frozen_items is the caller's live list
                # reference). A binding naming a record absent from
                # custody is STILL refused (the twin's false-id hole
                # stays closed); a binding naming a custody-joined
                # snapshot record resolves identity-true from committed
                # bytes (the acceptance recompute walks the snapshot).
                _snap_path = Path(out_dir) / "ENRICHMENT_SNAPSHOT.json"
                _snap = {"record": "ENRICHMENT_SNAPSHOT/1.0.0",
                         "snapshot_version": fresh.get(
                             "snapshot_version", "enrichment"),
                         "retrieved_at": fresh.get("retrieved_at"),
                         "query": fresh.get("query"),
                         "items": [{"id": it["id"],
                                    "content_hash": it["content_hash"],
                                    "title": (it["fields"]["system"]
                                              or {}).get("value"),
                                    "abstract": (it["fields"]["abstract"]
                                                 or {}).get("value")}
                                   for it in new_items]}
                _snap["snapshot_hash"] = hashlib.sha256(json.dumps(
                    _snap["items"], sort_keys=True).encode(
                        "utf-8")).hexdigest()
                _existing = []
                if _snap_path.exists():
                    try:
                        _existing = (json.loads(
                            _snap_path.read_text(encoding="utf-8"))
                            .get("items") or [])
                    except Exception:
                        _existing = []
                _have = {str(x.get("id")) for x in _existing}
                _added = [it for it in _snap["items"]
                          if str(it.get("id")) not in _have]
                if _added:
                    _snap["items"] = _existing + _added
                    _snap["snapshot_hash"] = hashlib.sha256(json.dumps(
                        _snap["items"], sort_keys=True).encode(
                            "utf-8")).hexdigest()
                    try:
                        _snap_path.write_text(
                            json.dumps(_snap, indent=1) + "\n",
                            encoding="utf-8")
                    except Exception:
                        pass
                if frozen_items is not None:
                    _custody_ids = {str(x.get("id"))
                                    for x in frozen_items if
                                    isinstance(x, dict)}
                    for it in new_items:
                        if str(it.get("id")) not in _custody_ids:
                            frozen_items.append(dict(it))
                attempt["custody_join"] = {
                    "snapshot_hash_16": _snap["snapshot_hash"][:16],
                    "n_items_in_snapshot": len(_snap["items"]),
                    "n_new_this_attempt": len(_added)}
                # R142 DIR-3 (the quote-anchored re-generation — the
                # typed v3 next-capability): re-verifying the SAME
                # paraphrase text can never fire the verbatim binding
                # (the measured cause). The candidate's mechanism is
                # RE-GENERATED from verbatim quotes of the fresh
                # records (one bounded LLM call, the revise-pass
                # precedent, Art. LI); the regeneration must reproduce
                # the quote VERBATIM (the compliance check below) or
                # the outcome is typed STILL_UNGROUNDED — fail closed,
                # never admitted on an unanchored paraphrase.
                quotes = _verbatim_quote_anchors(new_items, mech)
                attempt["quote_anchors"] = [
                    {"record_id": q["record_id"], "quote": q["quote"]}
                    for q in quotes]
                regen_ok, regen_text = False, None
                if quotes:
                    from . import mechanism_space as _ms_r
                    _qlines = "\n".join(
                        f'  [{q["record_id"]}] "{q["quote"]}"'
                        for q in quotes)
                    _rmeta = _ms_r.llm_generate(
                        "Restate the following engineering mechanism "
                        "hypothesis so that the quoted phrase appears "
                        "VERBATIM (word for word) inside your restated "
                        "text. Do not add any claim that is not already "
                        "in the mechanism or in the quoted record text. "
                        "Keep it under 120 words. Output ONLY the "
                        "restated mechanism text.\n\n"
                        f"MECHANISM HYPOTHESIS: {mech}\n\n"
                        f"VERBATIM QUOTES FROM THE EVIDENCE RECORDS:\n"
                        f"{_qlines}\n",
                        system=("You are a rigorous mechanism engineer. "
                                "Every claim must derive from the given "
                                "evidence."),
                        purpose="enrichment_regenerate", max_tokens=400)
                    attempt["regeneration"] = {
                        "ok": bool(_rmeta.get("ok")),
                        "provider": _rmeta.get("provider"),
                        "model": _rmeta.get("model")}
                    if _rmeta.get("ok"):
                        _cand_text = str(_rmeta.get("content") or "")
                        if _quote_present(_cand_text,
                                          quotes[0]["quote"]):
                            regen_ok, regen_text = True, _cand_text
                        else:
                            attempt["regeneration"][
                                "quote_present"] = False
                            attempt["regeneration"]["note"] = (
                                "the regenerated text does not contain "
                                "the anchor verbatim — fail closed")
                    else:
                        attempt["regeneration"]["error"] = str(
                            _rmeta.get("error"))[:200]
                else:
                    attempt["regeneration"] = {
                        "ok": False,
                        "note": "no topical verbatim anchor found in "
                                "the retrieved records"}
                if regen_ok:
                    attempt["mechanism_pre_enrichment"] = mech[:160]
                    c_regen = dict(c)
                    c_regen["mechanism"] = regen_text
                else:
                    c_regen = c
                v = _verify(c_regen, new_items, problem)
                b = v.get("evidence_binding") or {}
                # R142S1 fail-closed: the IDENTITY gate reads the FROZEN
                # set (the acceptance recompute's authority), never the
                # unfrozen fresh retrieval snapshot
                _identity_pool = frozen_items if frozen_items is not None \
                    else new_items
                ok, reason, resolved = _resolve(
                    b, _identity_pool)
                if frozen_items is not None and not ok and str(reason).startswith("FALSE_ID"):
                    reason = ("FALSE_ID_FROZEN (the binding names no record in the run's FROZEN evidence set; it resolved only against the unfrozen enrichment snapshot)")
                # R143S2 DIR-4 broadening (measured cause (b)): 2 of 7
                # attempt-1 enrichment outcomes died at
                # MALFORMED_BINDING (missing evidence_id or span) AFTER
                # the support was verified PARTIALLY_SUPPORTED and the
                # quote compliance PROVED the span verbatim in the
                # regenerated text. The verbatim-compliant quote anchor
                # IS the binding: evidence_id = the anchor's record, span
                # = the anchor's quote (proven verbatim by the
                # compliance check), content_hash = the record's hash.
                # The repair is typed; without a verified quote the
                # refusal stands (fail closed, unchanged).
                if (not ok and str(reason).startswith("MALFORMED_BINDING")
                        and quotes):
                    _q0 = quotes[0]
                    _it = next((x for x in new_items
                                if str(x.get("id"))
                                == str(_q0.get("record_id"))), None)
                    if _it is not None:
                        _rb = {"evidence_id": _it.get("id"),
                               "span": _q0.get("quote"),
                               "content_hash": _it.get("content_hash")}
                        ok, reason, resolved = _resolve(
                            _rb, _identity_pool)
                        if ok:
                            b = _rb
                            # the SAVED support object must carry the
                            # repaired binding too — the acceptance
                            # recompute re-resolves
                            # mechanism_support.evidence_binding from
                            # the candidate record; leaving v's
                            # malformed binding there re-types the
                            # identity-true candidate as bad at
                            # acceptance time (the measured desal
                            # dac04a51047f case, r143 yield run 1)
                            v["evidence_binding"] = _rb
                            attempt["binding_repair"] = {
                                "from": "verbatim_quote_anchor",
                                "record_id": _it.get("id")}
                attempt["support_state"] = v.get(
                    "mechanism_support_state")
                attempt["identity_resolution"] = reason
                attempt["binding"] = {
                    "evidence_id": (resolved or {}).get("id"),
                    "content_hash": (resolved or {}).get("content_hash"),
                    "span": b.get("span")}
                if ok and v.get("mechanism_support_state") in (
                        "SUPPORTED", "PARTIALLY_SUPPORTED"):
                    attempt["outcome"] = "ENRICHED_GROUNDED"
                    c["enrichment_outcome"] = "ENRICHED_GROUNDED"
                    c["candidate_lifecycle"] = (
                        "EVIDENCE_GROUNDED_CANDIDATE_ENRICHED")
                    c["discovery_admissible"] = True
                    c["enrichment_required"] = False
                    if regen_ok:
                        # the verified REGENERATED text is what joins;
                        # the original paraphrase stays for provenance
                        c["mechanism"] = regen_text
                        c["mechanism_pre_enrichment"] = mech
                        c["regeneration_provenance"] = {
                            "quote_anchor": quotes[0]["quote"],
                            "record_id": quotes[0]["record_id"],
                            "provider": (attempt.get("regeneration")
                                         or {}).get("provider"),
                            "model": (attempt.get("regeneration")
                                      or {}).get("model")}
                    c["mechanism_support"] = v
                    c["admission_basis"] = {
                        "support_state": v.get("mechanism_support_state"),
                        "binding": attempt["binding"],
                        "identity_resolution": reason,
                        "rule": "R139_ENRICHMENT_ADMISSION"}
                    enriched.append(c)
                else:
                    attempt["outcome"] = (
                        f"STILL_UNGROUNDED ({reason[:80]})")
                    c["enrichment_outcome"] = attempt["outcome"]
                    c["candidate_lifecycle"] = "HELD_UNGROUNDED"
        except Exception as exc:  # noqa: BLE001 — typed, never silent
            attempt["outcome"] = (
                f"RETRIEVAL_FAILED ({type(exc).__name__}: "
                f"{exc}"[:160] + ")")
            attempt["failure_class"] = "INFRASTRUCTURE (typed, Art. 15)"
            c["enrichment_outcome"] = attempt["outcome"]
            c["candidate_lifecycle"] = "HELD_UNGROUNDED"
        attempt["at"] = _dt.datetime.now(
            _dt.timezone.utc).isoformat(timespec="seconds")
        ledger["attempts"].append(attempt)
    ledger["n_attempts"] = len(ledger["attempts"])
    ledger["n_enriched_grounded"] = len(enriched)
    ledger["n_held"] = (ledger["n_attempts"] - len(enriched))
    try:
        (Path(out_dir) / "ENRICHMENT_LEDGER.json").write_text(
            json.dumps(ledger, indent=1) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001 — persistence best-effort, typed
        ledger["persist_error"] = True
    return {"ledger": ledger, "enriched": enriched}


class EngineRun:
    def __init__(self, problem: Dict[str, Any], out_dir: str,
                 credentials_path: Optional[str] = None,
                 disabled_stages: Optional[List[str]] = None,
                 run_id: Optional[str] = None,
                 with_package: bool = True,
                 package_number: Optional[str] = None,
                 package_registry_path: Optional[str] = None,
                 resume: bool = False,
                 event_callback: Optional[Callable] = None,
                 session_id: Optional[str] = None,
                 stage_gate: Optional[Callable] = None,
                 dry_run: bool = False,
                 fixture_transport: Optional[Any] = None,
                 fixture_evidence: Optional[List[Dict[str, Any]]] = None):
        # R431: optional journal callback — called (stage, envelope)
        # each time a stage envelope is persisted (the moment the
        # operation occurs). No engine-side journal dependency.
        # R446-C1 (conversational orchestration directive §5/§6/§8):
        # optional adaptive stage gate — called BEFORE each stage with
        # (stage, envelope_snapshot, nba_record). Returns None → RUN
        # (the constitutionally-default path), or a typed policy
        # decision {decision: RUN|SKIP|DEFER|BLOCK|STOP, reason,
        # next_action, skip_class, prerequisite_evidence}. The gate
        # makes conditional computation POSSIBLE; it never removes an
        # epistemic control (the policy layer refuses only compute the
        # recorded state makes redundant — every refusal is persisted
        # as a typed stage entry, Art. XXV). Absent gate → behavior
        # byte-identical to the pre-R446 conductor (all existing
        # batteries pinned on that invariant).
        self.stage_gate = stage_gate
        # CEO A1: there is NO default package number. Production numbers are
        # allocated ATOMICALLY from PACKAGE_ID_REGISTRY.json only after the
        # survivor gate passes. `package_number` exists solely as an explicit
        # test/sandbox override; `package_registry_path` redirects the
        # registry for the same reason (canonical state is never touched by
        # tests, Art. IX).
        self.problem = problem
        self.problem_id = problem.get("problem_id", "custom")
        self.run_id = run_id or f"engrun:{self.problem_id}:{utc_now()[:19]}"
        # R451-C1.3-3: the owning session (the production worker passes
        # the ts_ session id; CLI investigations honestly record None —
        # the session field EXISTS on every ledger line either way, and
        # the hard invariant is run_owned_call => run_id != null).
        self.session_id = session_id
        self.out = Path(out_dir)
        self.out.mkdir(parents=True, exist_ok=True)
        self.disabled = set(disabled_stages or [])
        self.env = Candidate(problem=problem, problem_id=self.problem_id)
        self.failed_stages: Dict[str, str] = {}
        # call-time module-attribute access: tests can no-op the credential
        # loader by patching adapters.load_credentials (a from-import binding
        # would bypass the patch and leak live .env.keys into offline runs)
        self.credentials_loaded = _adapters.load_credentials(credentials_path)
        self.package_registry_path = package_registry_path
        self._spec: Optional[Dict[str, Any]] = None
        self._eng: Optional[Dict[str, Any]] = None
        # R455-LEAN-1 §2: the pre-retrieval capability gate's typed
        # refusal record (None = the gate did not fire — the run is
        # either capable, gate-UNKNOWN fail-open, or already past
        # RETRIEVE on resume).
        self._capability_blocked: Optional[Dict[str, Any]] = None
        # Resume support: continue a killed/interrupted REAL run from the
        # last persisted envelope snapshot. Completed stages are NOT re-run
        # (their recorded envelope + stage_log entries are restored); the
        # resume fact is recorded in the run manifest for honesty.
        self.resume = resume
        self.resumed_from_stage: Optional[str] = None
        # Dry-run fixture mode (final-stretch directive, ONE cliff):
        # explicit opt-in ONLY. Fixture args without dry_run=True are
        # refused at construction (a fixture transport can never
        # activate on the LIVE path). dry_run=True is recorded in the
        # manifest and every dry-run artifact carries DRY_RUN_FIXTURE
        # provenance with r506_eligible=False.
        if (fixture_transport is not None or fixture_evidence
                is not None) and not dry_run:
            raise ValueError(
                "fixture_transport/fixture_evidence require "
                "dry_run=True (fixture transport cannot activate in "
                "LIVE)")
        if dry_run and fixture_transport is None:
            raise ValueError(
                "dry_run=True requires fixture_transport (a dry run "
                "without fixtures is not a dry run — stages would "
                "call live providers)")
        self.dry_run = bool(dry_run)
        self.fixture_transport = fixture_transport
        if self.dry_run and fixture_evidence:
            self.env.evidence = [dict(e) for e in fixture_evidence]
        # Monotonic tail timing (post-rank pipeline + evolution):
        # additive performance measurement for the dry-run funnel
        # (provenance timestamps untouched).
        self._tail_durations: Dict[str, float] = {}
        # CEO Directive 1: the survivor -> package pipeline is AUTOMATIC in
        # production mode. A normal successful survivor ALWAYS produces
        # INVENTION_SPECIFICATION -> ENGINEERING_SPECIFICATION ->
        # DECISIVE_EXPERIMENT -> BUYER_PACKAGE -> DISCOVERY_RELEASE.
        # Tests may pass with_package=False to disable explicitly; the CLI
        # exposes this ONLY as --no-package (never as an opt-in).
        self.with_package = with_package
        self.package_number = package_number
        self.rehearsal = False   # tests/rehearsal drivers set True explicitly
        self.package_report: Optional[Dict[str, Any]] = None
        self.release: Optional[Dict[str, Any]] = None
        self.package_failure: Optional[str] = None
        # R444-D: the Article LII experiment contract + its status,
        # attached to the run's final state by
        # _evolution_final_status when the presentation status is
        # decided (persisted in the lineage record — the contract is a
        # record, never an assertion)
        self._experiment_contract: Optional[Dict[str, Any]] = None
        # R399 W2.5: stages skipped by the blocker cascade — a skipped
        # stage blocks its own downstream set exactly like a failed one
        # (the audit's measured defect: OK-on-empty-input downstream
        # stages after an upstream skip)
        self._skipped_stages: set = set()
        self.event_callback = event_callback

    @classmethod
    def from_run_dir(cls, run_dir: str, **overrides) -> "EngineRun":
        """Reconstruct a resumable run from its persisted artifacts. The
        problem, disabled set and run_id come from the recorded run; the
        caller may only override transport-level options."""
        d = Path(run_dir)
        problem = json.loads((d / "problem.json").read_text(encoding="utf-8"))
        manifest = {}
        if (d / "run_manifest.json").exists():
            manifest = json.loads((d / "run_manifest.json").read_text(encoding="utf-8"))
        run_id = manifest.get("run_id") or problem.get("problem_id", "run")
        disabled = manifest.get("disabled_stages", [])
        kwargs = dict(problem=problem, out_dir=str(d), run_id=run_id,
                      disabled_stages=disabled,
                      with_package=manifest.get("with_package", True),
                      package_number=manifest.get("package_number"),
                      package_registry_path=manifest.get(
                          "package_registry_path"),
                      session_id=manifest.get("session_id"),
                      resume=True)
        kwargs.update({k: v for k, v in overrides.items()
                       if v is not None})
        return cls(**kwargs)

    # ------------------------------------------------------------------
    def _persisted_skip(self, key: str) -> bool:
        """R401B B8 resume-path correctness: a mechanism-space
        candidate whose cheap-screen/top-N skip was already persisted
        in a previous (interrupted) execution of this run stays skipped
        — the record on disk is the authority (Art. X)."""
        return (self.out / f"PACKAGE_SKIPPED_CHEAP_SCREEN_{key}.json"
                ).exists() or \
            (self.out / f"PACKAGE_SKIPPED_TOPN_{key}.json").exists()

    def _persist(self, name: str, obj: Any):
        # R484 (the measured attempt-4 class): the run dir is now read
        # CONCURRENTLY by the worker's durable checkpoint snapshots —
        # a plain write_text leaves a torn file visible to a snapshot
        # that lands mid-write. Stage into a .tmp sibling and
        # os.replace (atomic within one filesystem) so every reader —
        # snapshot, resume, evidence pack — sees whole files only.
        p = self.out / name
        tmp = p.parent / (p.name + ".tmp")
        tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False,
                                  default=str),
                       encoding="utf-8")
        os.replace(tmp, p)

    def _persist_envelope(self, stage: str):
        self._persist(f"envelope_{stage}.json", self.env.to_dict())
        # R431: the persisted append-only scientific event journal —
        # the event lands the moment the envelope does (the operation
        # itself). Opt-in callback; the engine has no journal
        # dependency (worker constructs the writer).
        if self.event_callback:
            try:
                self.event_callback(stage, self.env.to_dict())
            except Exception:  # noqa: BLE001 — journaling is fail-open
                pass

    # ------------------------------------------------------------------
    def run(self) -> Dict[str, Any]:
        # R6 A2 (owner round 2026-11-12): the per-problem call governor
        # scope starts HERE — one EngineRun is one problem's measured
        # attempt; its provider attempts are capped (<=12 healthy logical
        # calls + <=6 retries, typed stops, logged). The LLM-economy
        # counters are fresh per run; the on-disk cache store persists.
        from . import llm_economy as _econ
        _econ.reset_run_counters(f"engine:{self.run_id}")
        # OWNER AUDIT ROUND 2026-11-13, DIRECTIVE 4: the per-stage
        # call counters reset with the governor (one EngineRun = one
        # problem's measured demand, per stage).
        from . import mechanism_space as _ms_r
        _ms_r.reset_stage_calls()
        if not self.resume:
            self._persist("problem.json", self.problem)
        manifest: Dict[str, Any] = {
            "run_id": self.run_id,
            # R451-C1.3-3: the run's owning session travels in the
            # manifest (resume re-binds the SAME run identity + session)
            "session_id": self.session_id,
            "engine": "discovery_fabric.engine",
            "stage_order": [s for s in STAGE_ORDER if s not in self.disabled],
            "disabled_stages": sorted(self.disabled),
            "with_package": self.with_package,
            "package_number": self.package_number,
            "package_registry_path": self.package_registry_path,
            "credentials_loaded": self.credentials_loaded,
            "resumed": bool(self.resume),
            "started_at": utc_now(),
            "dry_run": self.dry_run,
            "dry_run_provenance": ("DRY_RUN_FIXTURE" if self.dry_run
                                   else None),
            "fixture_bundle": (getattr(self.fixture_transport,
                                       "bundle_id", None)
                               if self.dry_run else None),
        }
        # R510 consumption contract (§3): a problem carrying a reality
        # block binds its knowledge references into the run's own input
        # manifest (verbatim custody, never re-derived). Runs without
        # the block carry no knowledge keys at all.
        _rc_block = (self.problem or {}).get("reality_constraints") \
            if isinstance(self.problem, dict) else None
        if isinstance(_rc_block, dict):
            manifest["knowledge_consumed"] = {
                k: _rc_block.get(k) for k in
                ("trigger_event_id", "knowledge_record_id",
                 "knowledge_artifact_sha256", "parent_run_id",
                 "parent_problem_sha256", "branch")}
        # R451-C1.3-3: bind the run-level call context for the WHOLE
        # run — every LLM call made by any stage (mechanism_space,
        # evolution, adversarial, bridge) inherits the run identity
        # through the contextvar, so the routing ledger lines carry
        # run_id/session_id/engine_stage and run_owned_call =>
        # run_id != null holds by construction. The context is unbound
        # on exit (a worker process may run several investigations).
        from . import call_context as _cctx
        _ctx_token = _cctx.bind_run(self.run_id,
                                    session_id=self.session_id)
        _fx_token = None
        if self.dry_run and self.fixture_transport is not None:
            _fx_token = _cctx.bind_fixture(self.fixture_transport)
        _cem_restored = None
        if self.dry_run:
            # Cemetery sandbox (fail-closed): dry-run cemetery writes
            # are isolated to the run directory (see
            # _cemetery_sandbox_path — escape refuses the run, a
            # sandbox that cannot be established refuses the run
            # rather than letting cemetery writes reach production
            # state (Art. IX)).
            _cem_box = _cemetery_sandbox_path(self.out)
            try:
                from orchestrator import mechanism_cemetery as _mc
            except Exception as _cem_exc:
                raise ValueError(
                    "dry-run cemetery sandbox unavailable "
                    f"({_cem_exc}) — run refused rather than "
                    "writing cemetery state to production "
                    "(fail closed)")
            _cem_restored = _mc.CEMETERY_PATH
            _mc.CEMETERY_PATH = _cem_box
        try:
            result = self._run_inner(manifest)
        finally:
            if _fx_token is not None:
                _cctx.unbind_fixture(_fx_token)
            if _cem_restored is not None:
                # Restore LOUDLY: a sandbox redirect leaking into
                # subsequent LIVE execution would corrupt production
                # cemetery state — silence here is forbidden (Art. IX).
                from orchestrator import mechanism_cemetery as _mc2
                _mc2.CEMETERY_PATH = _cem_restored
            _cctx.unbind(_ctx_token)
        self._write_reality_consumption()
        self._write_search_consumption()
        self._write_dry_run_records()
        return result

    def _write_reality_consumption(self):
        """R510 consumption receipt (§11): a run whose problem carries a
        reality_constraints block writes CONSUMPTION.json from its OWN
        executed state (problem + manifest + mechanism-space envelope
        as persisted by this run). Gated on the block's presence AND
        non-rehearsal runs (rehearsal drivers must never produce
        learning receipts). Artifact-byte verification is NOT done
        here (bytes unavailable in-run; recorded CARRIED) — the
        launcher verifies against its resolver afterwards. A receipt
        failure never fails the run: it is recorded as
        CONSUMPTION_ERROR.json, typed and visible."""
        block = (self.problem or {}).get("reality_constraints")
        if not isinstance(block, dict) or self.rehearsal:
            return
        try:
            from .reality_ingestion import record_child_consumption as _rcc
            _rcc(str(self.out),
                 block.get("trigger_event_id"),
                 block.get("parent_run_id"),
                 block.get("knowledge_record_id"),
                 block.get("knowledge_artifact_sha256", "NOT_SUPPLIED"),
                 block.get("parent_problem_sha256"))
        except Exception as exc:  # noqa: BLE001 — visible, never fatal
            try:
                self._persist(
                    "CONSUMPTION_ERROR.json",
                    {"error": "%s: %s" % (type(exc).__name__,
                                          str(exc)[:200]),
                     "trigger_event_id": block.get("trigger_event_id")})
            except Exception:
                pass

    def _write_search_consumption(self):
        """SEARCH_CONSUMPTION record (§4): a run whose problem carries
        a reality_constraints block AND whose MECHANISM_SPACE stage
        executed writes SEARCH_CONSUMPTION.json from the stage's OWN
        persisted envelope (envelope_MECHANISM_SPACE.json as written
        by this run — never re-derived, never synthesized). Binds
        child_run_id, parent event, knowledge id + artifact hash,
        consumed-constraint hash, stage name, operator/configuration
        used, timestamp, and the canonical search-state hash. Gated
        on block presence AND non-rehearsal AND an executed
        mechanism space (SKIPPED/DISABLED/absent stages write
        nothing — UNPROVEN, never forged). A record failure never
        fails the run: SEARCH_CONSUMPTION_ERROR.json, typed."""
        block = (self.problem or {}).get("reality_constraints")
        if not isinstance(block, dict) or self.rehearsal:
            return
        try:
            ms_path = self.out / "envelope_MECHANISM_SPACE.json"
            if not ms_path.exists():
                return
            env = json.loads(ms_path.read_text(encoding="utf-8"))
            space = (env.get("mechanism_space") or {})
            if not isinstance(space, dict) or not space.get("state"):
                return
            try:
                from .reality_ingestion import (
                    record_search_consumption as _rsc)
            except Exception:
                from discovery_fabric.engine.reality_ingestion import (
                    record_search_consumption as _rsc)
            _rsc(str(self.out), dict(block), dict(space))
        except Exception as exc:  # noqa: BLE001 — visible, never fatal
            try:
                self._persist(
                    "SEARCH_CONSUMPTION_ERROR.json",
                    {"error": "%s: %s" % (type(exc).__name__,
                                          str(exc)[:200]),
                      "trigger_event_id": block.get("trigger_event_id")})
            except Exception:
                pass

    def _write_dry_run_records(self):
        """Dry-run portfolio + funnel (ONE cliff): gated on dry_run.
        Built from this run's OWN persisted artifacts (never
        re-derived inputs, never live evidence). Failures recorded
        as DRY_RUN_RECORDS_ERROR.json, never fatal, never touching
        live records."""
        if not self.dry_run:
            return
        try:
            from . import dry_run as _dr
            _bundle = getattr(self.fixture_transport, "bundle_id",
                              "dry-run-bundle/1")
            _bundle_ident = ""
            try:
                _bundle_ident = (
                    self.fixture_transport.input_identity()
                    if self.fixture_transport is not None else "")
            except Exception:
                _bundle_ident = ""
            portfolio = _dr.build_portfolio(
                str(self.out), dict(self.problem or {}), self.run_id,
                _bundle, _bundle_ident)
            self._persist("CANDIDATE_PORTFOLIO.json", portfolio)
            funnel = _dr.build_funnel(
                str(self.out), list(self.env.stage_log),
                self.fixture_transport.telemetry()
                if self.fixture_transport is not None else {},
                portfolio, self.run_id, _bundle,
                problem=dict(self.problem or {}),
                bundle_identity=_bundle_ident,
                final_status=str((self.env.epistemic_state or {}).get(
                    "final_status", "")
                    if isinstance(self.env.epistemic_state, dict)
                    else self.env.epistemic_state or ""),
                tail=dict(self._tail_durations))
            self._persist("DRY_RUN_FUNNEL.json", funnel)
        except Exception as exc:  # noqa: BLE001 — visible, never fatal
            try:
                self._persist(
                    "DRY_RUN_RECORDS_ERROR.json",
                    {"error": "%s: %s" % (type(exc).__name__,
                                          str(exc)[:200]),
                     "run_id": self.run_id})
            except Exception:
                pass

    def _run_inner(self, manifest: Dict[str, Any]) -> Dict[str, Any]:

        # ---------------- resume: restore completed stages ---------------
        done_stages: set = set()
        if self.resume:
            restored = self._restore_progress()
            if restored:
                self.resumed_from_stage = restored
                manifest["resumed_from_stage"] = restored
                done_stages = {
                    e["stage"] for e in self.env.stage_log
                    if e.get("status") in ("OK", "DISABLED_BY_CONFIG",
                                           "SKIPPED_UPSTREAM_FAILURE")}
                # R399 W2.5 (resume path): previously-skipped stages keep
                # cascading after a restart — a stage skipped before the
                # crash must not let its downstream stages execute OK on
                # the empty envelope after resume (the same measured
                # defect, restart flavor)
                self._skipped_stages |= {
                    e["stage"] for e in self.env.stage_log
                    if e.get("status") == "SKIPPED_UPSTREAM_FAILURE"}

        for stage in STAGE_ORDER:
            if stage in self.disabled:
                if stage in done_stages:
                    continue
                self.env.stage_log.append({
                    "stage": stage, "capability_id": ADAPTERS[stage].capability_id,
                    "status": "DISABLED_BY_CONFIG", "candidate_delta": [],
                    "delta_real": False, "started_at": utc_now(),
                    "finished_at": utc_now()})
                continue
            if stage in done_stages:
                continue
            skipped = self._blocked_by(stage)
            if skipped:
                # R399 W2.5 skip cascade: a skipped stage is registered so
                # everything downstream of IT is also skipped (a stage
                # that never ran is as dead as one that failed — the
                # audit measured COLLISION..RANK executing OK on empty
                # inputs after an upstream RETRIEVE failure had already
                # skipped SYNTHESIZE/VERIFY). The entry carries the
                # shared entry-justification block (R399: every stage
                # answers WHY it consumed compute — or honestly didn't).
                self._skipped_stages.add(stage)
                self.env.stage_log.append({
                    "stage": stage, "capability_id": ADAPTERS[stage].capability_id,
                    "status": "SKIPPED_UPSTREAM_FAILURE",
                    "upstream_failure": skipped, "candidate_delta": [],
                    "delta_real": False, "started_at": utc_now(),
                    "finished_at": utc_now(),
                    "entry": stage_entry.justify(
                        stage, self.env, self.failed_stages,
                        self._skipped_stages)})
                self._persist_envelope(stage)
                continue

            adapter = ADAPTERS[stage]
            # R455-LEAN-1 §2: the pre-retrieval capability gate — NO
            # REASONING, NO SPEND. Fires before the RETRIEVE fan-out when
            # the synthesis route is GUARANTEED degraded (no reachable
            # rung declares STRONG; at least one degraded rung exists):
            # the run then records BLOCKED / CAPABILITY_INSUFFICIENT
            # having spent ZERO retrieval source calls, and stays
            # resumable on a capable route (Art. LXI — an infrastructure
            # class state, never a scientific verdict).
            if stage == "RETRIEVE":
                _cap_gate = self._pre_retrieval_capability_gate()
                if _cap_gate.get("state") == "DEGRADED_ONLY":
                    self._capability_blocked = _cap_gate
                    self._persist("CAPABILITY_GATE.json", {
                        "stage": "CAPABILITY_GATE",
                        "gate": "R455-LEAN-1 §2",
                        "status": "BLOCKED",
                        "blocked_class": "CAPABILITY",
                        "reason": ("the synthesis route can only serve "
                                   "the STRONG request via "
                                   "CHEAP_EMERGENCY_FALLBACK — retrieval "
                                   "and downstream compute refused "
                                   "BEFORE spending (R455-LEAN-1: no "
                                   "reasoning, no spend); infrastructure "
                                   "class, resumable on a capable route, "
                                   "never a scientific rejection "
                                   "(Art. LXI)"),
                        "capability_route": _cap_gate,
                        "resumable": True,
                        "recorded_at": utc_now(),
                    })
                    self.env.stage_log.append({
                        "stage": stage,
                        "capability_id": ADAPTERS[stage].capability_id,
                        "status": "SKIPPED_ADMISSION",
                        "skip_reason":
                            "SYNTHESIS_CAPABILITY_INSUFFICIENT_PRE_"
                            "RETRIEVAL: the synthesis route can only "
                            "serve STRONG via CHEAP_EMERGENCY_FALLBACK "
                            "— retrieval fan-out refused before "
                            "spending (R455-LEAN-1 §2; Art. LXI: "
                            "infrastructure class, resumable)",
                        "skip_class": "BLOCKED",
                        "capability_gate": _cap_gate,
                        "candidate_delta": [],
                        "delta_real": False,
                        "started_at": utc_now(),
                        "finished_at": utc_now()})
                    self._skipped_stages.add(stage)
                    for later in STAGE_ORDER[
                            STAGE_ORDER.index(stage) + 1:]:
                        if later in self.disabled or later in done_stages:
                            continue
                        self._skipped_stages.add(later)
                        self.env.stage_log.append({
                            "stage": later,
                            "capability_id":
                                ADAPTERS[later].capability_id,
                            "status": "SKIPPED_ADMISSION",
                            "skip_reason": (
                                "not reached: the pre-retrieval "
                                "capability gate blocked this run "
                                "(see the RETRIEVE entry and "
                                "CAPABILITY_GATE.json — R455-LEAN-1 "
                                "§2)"),
                            "skip_class": "NOT_REACHED",
                            "candidate_delta": [],
                            "delta_real": False,
                            "started_at": utc_now(),
                            "finished_at": utc_now()})
                    break
            # R399 entry justification, stamped BEFORE execution: the
            # stamp is computed from the same state the conductor's own
            # decision used (failed/skipped sets + the envelope) — the
            # helper records, the conductor decides (one shared helper,
            # no new governance subsystem).
            _entry_block = stage_entry.justify(
                stage, self.env, self.failed_stages,
                self._skipped_stages)
            # R446-C1: the adaptive stage gate (conversational
            # orchestration directive §5/§6/§8). Called BEFORE the
            # admission check's own effects and BEFORE execution, with
            # the CURRENT recorded envelope — the decision can only
            # rest on state that is already persisted (never on
            # inference about what the stage would produce). A None
            # return means RUN. A gate failure is treated as RUN
            # (fail-open for the POLICY layer — the epistemic chain is
            # never held hostage by the orchestration layer; the
            # failure is disclosed on the entry).
            _gate_decision = None
            if self.stage_gate is not None:
                try:
                    _gate_decision = self.stage_gate(
                        stage, self.env, getattr(self, "_nba_record", None))
                except Exception as _gate_exc:  # noqa: BLE001
                    _entry_block["stage_gate_error"] = (
                        f"{type(_gate_exc).__name__}: {_gate_exc}"[:200])
                    _gate_decision = None
            if _gate_decision is not None and \
                    isinstance(_gate_decision, dict) and \
                    _gate_decision.get("decision") in (
                        "SKIP", "DEFER", "BLOCK", "STOP"):
                _gd = _gate_decision
                _status = {
                    "SKIP": "SKIPPED_POLICY_LOW_VALUE"
                            if _gd.get("skip_class") != "NOT_REQUIRED"
                            else "SKIPPED_POLICY_NOT_REQUIRED",
                    "DEFER": "DEFERRED_POLICY",
                    "BLOCK": "BLOCKED_POLICY",
                    "STOP": "STOPPED_POLICY",
                }[_gd["decision"]]
                self._skipped_stages.add(stage)
                self.env.stage_log.append({
                    "stage": stage,
                    "capability_id": ADAPTERS[stage].capability_id,
                    "status": _status,
                    "decision": _gd["decision"],
                    "skip_reason": _gd.get("reason"),
                    "skip_class": _gd.get("skip_class"),
                    "next_action": _gd.get("next_action"),
                    "prerequisite_evidence": _gd.get(
                        "prerequisite_evidence"),
                    "policy_version": _gd.get("policy_version"),
                    "candidate_delta": [],
                    "delta_real": False,
                    "started_at": utc_now(),
                    "finished_at": utc_now(),
                    "entry": _entry_block})
                self._persist_envelope(stage)
                if _gd["decision"] == "STOP":
                    # a STOP halts the loop: everything downstream is
                    # NOT_REACHED (recorded typed entries, never
                    # silently absent — the same discipline as the
                    # premise fatality cascade)
                    self.failed_stages[stage] = (
                        f"POLICY_STOP: {_gd.get('reason')}")
                    for later in STAGE_ORDER[
                            STAGE_ORDER.index(stage) + 1:]:
                        if later in self.disabled or later in done_stages:
                            continue
                        self._skipped_stages.add(later)
                        self.env.stage_log.append({
                            "stage": later,
                            "capability_id":
                                ADAPTERS[later].capability_id,
                            "status": "SKIPPED_POLICY_NOT_REACHED",
                            "decision": "STOP",
                            "skip_reason": (
                                f"upstream policy STOP at {stage}: "
                                f"{str(_gd.get('reason'))[:200]}"),
                            "skip_class": "NOT_REACHED",
                            "candidate_delta": [],
                            "delta_real": False,
                            "started_at": utc_now(),
                            "finished_at": utc_now()})
                        self._persist_envelope(later)
                    break
                continue
            if _entry_block.get("entry_status") == "SKIPPED":
                # R453-LEAN-CORE adaptive admission: the stage is NOT
                # allowed to consume compute (no retained candidate, or
                # SYNTHESIZE did not run at the requested capability).
                # The skip is registered so everything downstream of it
                # is dead compute too (the R399 W2.5 rule), the typed
                # skip_reason travels on the entry, and the stage never
                # executes (the mandate: stop spending intelligence on
                # empty stages). A skip is a RECORDED refusal — never
                # an absence claim (Art. XXV).
                self._skipped_stages.add(stage)
                self.env.stage_log.append({
                    "stage": stage,
                    "capability_id": ADAPTERS[stage].capability_id,
                    "status": "SKIPPED_ADMISSION",
                    "skip_reason": _entry_block.get("skip_reason"),
                    "entry": _entry_block,
                    "candidate_delta": [],
                    "delta_real": False,
                    "started_at": utc_now(),
                    "finished_at": utc_now()})
                # R455-LEAN-1 §3: no envelope for an admission skip.
                # The skip line above IS the record (the stage ledger);
                # a full `envelope_<STAGE>.json` — a snapshot of the
                # unchanged problem block duplicated per skipped stage —
                # added zero information (the audited run wrote 9 of
                # them; each carried the full problem text and
                # `candidate_id: ""`). The skip line stays; the
                # envelope does not (Art. XXV: the refusal is still
                # recorded — only the duplication is removed).
                continue
            try:
                # R451-C1.3-3: the CURRENT conductor stage rides the call
                # context so ledger lines carry engine_stage in addition
                # to the call-site purpose
                _cctx.set_stage(stage)
                entry = self.env.run_stage(
                    stage, adapter.capability_id, adapter.module_path,
                    adapter.canonical_fn, adapter.execute, self.env,
                    {"run_id": self.run_id, "problem_id": self.problem_id,
                     "out_dir": str(self.out)})
                entry["entry"] = _entry_block
                self._persist(f"stage_{stage}.json", entry.get("result_meta", {}))
                # R394 s6: conductor-level premise fatality. The stage is
                # a deterministic instrument that ALWAYS executes; the
                # DECISION to halt the loop is orchestration. A malformed
                # premise is registered as an explicit failed stage so
                # downstream stages record SKIPPED_UPSTREAM_FAILURE and
                # the final state is MALFORMED_OR_FALSE_PREMISE (never a
                # burned-synthesis silent reject).
                if entry.get("result_meta", {}).get(
                        "premise_verdict") == "MALFORMED_OR_FALSE_PREMISE":
                    verdict = self.env.premise_gate or {}
                    self.failed_stages["PREMISE_GATE"] = (
                        f"MALFORMED_OR_FALSE_PREMISE: "
                        f"{verdict.get('explanation', '')}")
                    self._persist("stage_PREMISE_GATE_FAILURE.json",
                                  {"stage": "PREMISE_GATE",
                                   "verdict": verdict})
            except StageFailure as sf:
                self.failed_stages[stage] = sf.error
                # R399: the failed stage's entry also carries its entry
                # justification (it WAS allowed to consume compute — the
                # record says why)
                if self.env.stage_log and \
                        self.env.stage_log[-1].get("stage") == stage:
                    self.env.stage_log[-1]["entry"] = _entry_block
                self._persist(f"stage_{stage}_FAILURE.json",
                              {"stage": stage, "error": sf.error})
            self._persist_envelope(stage)

        # ---- R141 DIR-4: the enrichment executor on the LIVE mech path
        # (the auditor's R141 finding: the executor was wired only at
        # the post-rank pool gate, which the mech-path runs never reach
        # — ungrounded hypotheses starved instead of enriching). Here,
        # immediately after MECHANISM_SPACE persisted its envelope, the
        # SAME executor (the existing retrieval + canonical verification
        # + the identity resolver — no new framework, Art. 29) retries
        # each retained ungrounded hypothesis against fresh retrieval of
        # its own mechanism terms; ENRICHED_GROUNDED joins the space
        # (full provenance), otherwise the hypothesis stays explicitly
        # HELD with its typed outcome. Fail-closed is untouched: a
        # candidate joins ONLY through the same identity-true admission
        # bar (the resolver runs inside the enrichment), and an
        # enrichment failure is recorded, never fatal.
        self._enrich_ungrounded_mech_path()

        # ---- Critique -> revise (Art. LI, one bounded pass) ----------
        # A candidate the gauntlet killed is NEVER silently dropped and
        # never presented as the invention. It gets ONE revision pass:
        # the kill reasons + the frozen record text are fed back; the
        # revised candidate is re-attacked. Revision outcome is recorded
        # in REVISE_LEDGER.json; a survived revision replaces the killed
        # candidate in the record (and only then is released).
        self._maybe_revise_killed_candidate()

        # ---- R6 ANSWER COMPOSER (owner directive 2026-11-11, item 3) --
        # ONE LLM call writes the full engineer-facing answer from
        # constraints + variables + top candidates + packet +
        # verification; the deterministic answer-shape contract is
        # applied to the composed text (ONE repair retry). Disableable
        # via disabled_stages=["COMPOSE"] (the ablation arm). The
        # superseded field-concatenation extraction stays as the honest
        # fallback when COMPOSE is disabled or failed (Art. LXIV: the
        # replacement states what happens to the superseded path).
        self._maybe_compose_answer()

        final = self._final_state()
        self._persist("final_state.json", final)
        # R6 A1/A2: the run's LLM-economy record (cache hits/writes, stage
        # memo hits, governor tally incl. typed stops, breaker states) is
        # persisted beside the final state and travels on the manifest —
        # every saved call and every typed stop is measurable per run
        # (Art. XXV: measured, disclosed).
        from . import llm_economy as _econ
        _econ_snap = _econ.snapshot()
        self._persist("LLM_ECONOMY.json", _econ_snap)
        manifest["llm_economy"] = _econ_snap
        # OWNER AUDIT ROUND 2026-11-13, DIRECTIVE 4: the per-stage
        # healthy-call report (logical/served/failed per purpose) rides
        # beside the economy record — the round table's measured demand
        # per stage, the basis for the call-cap decision. Observation
        # only: it gates nothing (Art. LXXVII).
        from . import mechanism_space as _ms_sp
        _stage_calls = _ms_sp.stage_calls_snapshot()
        self._persist("STAGE_CALLS.json", _stage_calls)
        manifest["stage_calls"] = _stage_calls
        # the PRE-evolution final state is preserved for the cemetery
        # decision (Art. X: GEN-1's own verdict is the negative-knowledge
        # event; the evolution outcome below is the product-level state)
        final_pre_evolution = dict(final)

        # ------------- Directive 1: AUTOMATIC post-RANK pipeline ----------
        # Only a SURVIVOR is promotable; every failure is explicit and the
        # discovery loop artifacts are already on disk (Art. V: fail closed
        # without becoming a universal rejector).
        # R394 s6: a premise-rejected run has no survivor by construction.
        if self.with_package and "SYNTHESIZE" not in self.failed_stages \
                and "PREMISE_GATE" not in self.failed_stages:
            # R453-LEAN-CORE: the survivor/package tail (including the
            # exploration grid's LLM generation) is admitted only when
            # SYNTHESIZE ran at the requested capability — on a
            # capability-insufficient path the tail would burn LLM
            # calls on a pseudo-invention that was never promoted (the
            # audit's empty-path finding). The grid's OWN unverified-
            # evidence gate still governs the verified-but-rejected
            # shape (E16-F unchanged — the mandate does not touch it);
            # only the degraded-synthesis shape is blocked here.
            from . import stage_entry as _se_lean
            _cap = _se_lean.synthesis_capability_state(self.env)
            if self._capability_blocked is not None:
                # R455-LEAN-1 §2: the pre-retrieval gate already refused
                # the run — no synthesis envelope exists to re-measure,
                # so R453's own check reads UNKNOWN here and the tail
                # must be refused by the gate's recorded decision
                # (zero LLM calls, zero retrieval, zero artifacts).
                self._persist("POST_RANK_PIPELINE_SKIPPED.json", {
                    "stage": "POST_RANK_PIPELINE",
                    "status": "SKIPPED_ADMISSION",
                    "skip_reason": ("SYNTHESIS_CAPABILITY_INSUFFICIENT_"
                                    "PRE_RETRIEVAL"),
                    "capability_gate": self._capability_blocked,
                    "consequence": ("no engineering/package/grid compute "
                                    "was spent — the pre-retrieval "
                                    "capability gate refused the run "
                                    "before any spend (R455-LEAN-1 §2; "
                                    "Art. LXI: resumable infrastructure "
                                    "class)")})
            elif _cap["state"] == "CAPABILITY_INSUFFICIENT":
                self._persist("POST_RANK_PIPELINE_SKIPPED.json", {
                    "stage": "POST_RANK_PIPELINE",
                    "status": "SKIPPED_ADMISSION",
                    "skip_reason": "SYNTHESIS_CAPABILITY_INSUFFICIENT",
                    "capability": _cap,
                    "consequence": ("no engineering/package/grid compute "
                                    "was spent on a degraded synthesis "
                                    "(R453-LEAN-CORE); the run's final "
                                    "state comes from the standard "
                                    "classifiers (ADJUDICATION/CLASSIFY)")})
            else:
                import time as _time
                _tail_t0 = _time.perf_counter()
                self._post_rank_pipeline(run_ctx={"run_id": self.run_id})
                self._tail_durations["post_rank_pipeline_s"] = (
                    _time.perf_counter() - _tail_t0)

        # ------------- R416: the causal evolution pipeline -----------------
        # Product contract (honest-causes-evolution-v1): every valid
        # query ends with at least one invention architecture. Entered
        # ONLY when the standard path produced no package (SYNTHESIZE
        # failed, or the gauntlet/adjudication rejected everything)
        # AND the premise is coherent. A premise-incoherent problem has
        # nothing to invent (honest MALFORMED_OR_FALSE_PREMISE stands).
        # GEN-1's rejection is still recorded as negative knowledge
        # below (the cemetery decision uses final_pre_evolution).
        # R446-C1: a POLICY_STOP run does NOT enter evolution — the
        # R416 "every valid query ends with an architecture" contract
        # applies to VALID queries; a query whose problem existence
        # could not be established from the frozen evidence is exactly
        # the Art. XX case where generating a baseline architecture
        # would optimize an unverified problem. The stop is recorded,
        # the lineage records the honest reason.
        _policy_stopped = any(
            str(v).startswith("POLICY_STOP:")
            for v in self.failed_stages.values())
        if _policy_stopped:
            self._persist("INVENTION_LINEAGE.json", {
                "schema": "INVENTION_LINEAGE/1.0.0",
                "run_id": self.run_id,
                "status": "SKIPPED_POLICY_STOP",
                "skip_reason": "the stage policy stopped the run before "
                               "candidate generation (problem existence "
                               "unestablished) — no architecture is owed "
                               "for an unverified problem (Art. XX; "
                               "directive §5)",
                "n_generations": 0,
            })
        if "PREMISE_GATE" not in self.failed_stages \
                and not _policy_stopped:
            from . import evolution as _ev
            standard_path_packaged = bool(
                self.package_report and self.package_report.get("complete"))
            if not standard_path_packaged and _ev.evolution_enabled():
                # R453-LEAN-CORE: the evolution layer (the DIRECTIONAL
                # hypothesis call, the causal-delta generation — the
                # RANK-tagged STRONG call the audit measured burning on
                # an empty set) is admitted only when the run has
                # something to evolve or a synthesis that hard-failed
                # on transport (the R416 mandatory-fallback contract:
                # a working transport still owes the query its
                # baseline architecture; a dead one records the
                # transport failure honestly). The two blocked shapes:
                #   SYNTHESIS_CAPABILITY_INSUFFICIENT — a degraded
                #     pseudo-invention is not something to evolve;
                #   synthesis SUCCEEDED but nothing was retained —
                #     the assay-A shape (the directional call on an
                #     empty set, the audit's measured waste).
                # The mandate: RANK must not call an LLM when
                # n_candidates==0.
                from . import stage_entry as _se_lean
                _cap = _se_lean.synthesis_capability_state(self.env)
                _facts = _se_lean.retained_candidate_facts(self.env)
                _synthesis_succeeded = bool(
                    (self.env.mechanism_map or {}).get("intervention"))
                _blocked_reason = None
                if _cap["state"] == "CAPABILITY_INSUFFICIENT":
                    _blocked_reason = "SYNTHESIS_CAPABILITY_INSUFFICIENT"
                elif self._capability_blocked is not None:
                    # R455-LEAN-1 §2: the pre-retrieval gate refused the
                    # run — evolution on a guaranteed-degraded route is
                    # exactly the pseudo-invention spend R453 refuses.
                    _blocked_reason = ("SYNTHESIS_CAPABILITY_INSUFFICIENT_"
                                       "PRE_RETRIEVAL")
                elif _synthesis_succeeded and not _facts["retained"]:
                    _blocked_reason = "NO_RETAINED_CANDIDATE"
                if _blocked_reason is not None:
                    self._persist("INVENTION_LINEAGE.json", {
                        "schema": "INVENTION_LINEAGE/1.0.0",
                        "run_id": self.run_id,
                        "status": "SKIPPED_ADMISSION",
                        "skip_reason": _blocked_reason,
                        "capability": _cap,
                        "retention": _facts,
                        "n_generations": 0,
                        "consequence": (
                            "the evolution layer spent ZERO LLM calls — "
                            "nothing was retained to evolve (the audit's "
                            "empty-path finding: the directional STRONG "
                            "call on an empty set); the standard path's "
                            "final state stands (R453-LEAN-CORE)"),
                    })
                else:
                    try:
                        import time as _time2
                        _evo_t0 = _time2.perf_counter()
                        _cctx.set_stage("POST_RANK_EVOLUTION")
                        evolution_summary = self._evolution_pipeline(
                            {"run_id": self.run_id}, final)
                        self._tail_durations["evolution_s"] = (
                            _time2.perf_counter() - _evo_t0)
                        if evolution_summary and \
                                evolution_summary.get("final_state"):
                            _evo_final = evolution_summary["final_state"]
                            if (final_pre_evolution.get("final_status")
                                    == "MECHANISM_STARVED"):
                                # R514 (Art. LXXXIV): a starved run stays
                                # MECHANISM_STARVED — the evolution layer
                                # records its lineage but cannot promote
                                # a starved run to an invention-bearing
                                # terminal (final_state.json already
                                # holds the starvation terminal from the
                                # standard path above; the cemetery
                                # decision uses final_pre_evolution for
                                # the same reason).
                                _evo_final = None
                            if _evo_final is not None:
                                final = dict(_evo_final)
                                self._persist("final_state.json", final)
                    except Exception as exc:  # noqa: BLE001 — recorded honest
                        self._persist("INVENTION_LINEAGE.json", {
                            "schema": "INVENTION_LINEAGE/1.0.0",
                            "run_id": self.run_id,
                            "status": "EVOLUTION_PIPELINE_ERROR",
                            "error": f"{type(exc).__name__}: {exc}"[:400],
                            "consequence": ("the run's epistemic record stands "
                                            "as completed by the standard "
                                            "path; the evolution layer failed "
                                            "and is disclosed, never hidden "
                                            "(Art. XV)"),
                        })
            elif not _ev.evolution_enabled():
                self._persist("INVENTION_LINEAGE.json", {
                    "schema": "INVENTION_LINEAGE/1.0.0",
                    "run_id": self.run_id,
                    "status": "DISABLED_BY_OPERATOR",
                    "reason": "ENGINE_EVOLUTION=0 (explicit operator "
                              "override; recorded, never silent)",
                })

        # ------------- Directive 2: canonical DISCOVERY_RELEASE -----------
        # ALWAYS written — a run that never reached a survivor still gets an
        # honest release record with status != RELEASED (Art. XXV).
        from .release import build_discovery_release, write_discovery_release
        self.release = build_discovery_release(
            self.out, run_id=self.run_id, problem_id=self.problem_id,
            env=self.env,
            spec=self._spec, eng=self._eng,
            package_report=self.package_report,
            failure_reason=self.package_failure,
            disabled_by_config=not self.with_package)
        write_discovery_release(self.out, self.release)
        self._persist("RELEASE_PROOF.json", {
            "release_id": self.release["release_id"],
            "status": self.release["status"],
            "hashes_present": {
                k: bool(self.release.get(k)) for k in (
                    "evidence_hash", "candidate_hash",
                    "invention_spec_hash", "engineering_spec_hash",
                    "dossier_manifest_hash", "buyer_package_hash")},
            "generated_at": utc_now()})

        manifest.update({
            "finished_at": utc_now(),
            "failed_stages": self.failed_stages,
            "final_status": final.get("final_status"),
            "final_envelope_hash": self.env.envelope_hash(),
        })
        self._persist("run_manifest.json", manifest)
        # R451-C1.3-3: the run's OWN routing ledger, isolated BY RUN ID
        # from the append-only global ledger (no time-window inference,
        # no ledger-tail assumption) and persisted INTO the run dir —
        # the run is self-contained transport evidence: every LLM call
        # this investigation made, with provider/model/attempt/task/
        # cost basis/account domain/failure class/fallback chain, the
        # capability states, and the task-degradation records.
        try:
            from .model_routing import ledger_for_run
            run_lines = ledger_for_run(self.run_id)
            self._persist("ROUTING_LEDGER_RUN.json", {
                "run_id": self.run_id,
                "session_id": self.session_id,
                "isolation_rule": ("run_id equality on the append-only "
                                   "routing ledger — no time window, no "
                                   "ledger tail (R451-C1.3-3)"),
                "line_count": len(run_lines),
                "run_owned_call_lines": sum(
                    1 for l in run_lines
                    if l.get("call_class") == "RUN_OWNED"),
                "capability_probe_lines": sum(
                    1 for l in run_lines
                    if l.get("call_class") == "CAPABILITY_PROBE"),
                "paid_cost_class_lines": sum(
                    1 for l in run_lines
                    if (l.get("cost_class") or "") not in (
                        "ZERO_PAID_COST_SELF_HOSTED", None)),
                "lines": run_lines,
            })
        except Exception:  # noqa: BLE001 — disclosed via absence
            pass
        self._persist("candidate_envelope.json", self.env.to_dict())
        # R541: the ranked-package chain — every admissible ranked
        # survivor gets its OWN complete candidate-bound technology
        # package (the contract's "ranked technology packages", not one
        # package relabeled per survivor). This compiles the candidate
        # packages BEFORE the ranked result set is derived, so the
        # durable RANKED_DISCOVERY_RESULTS.json carries the FINAL
        # per-candidate package identity (the authority, Art. X — no
        # session-only enrichment layered on a stale run artifact).
        #
        # R399 W2.1 gate: a SCIENTIFICALLY REJECTED run generates NO
        # package artifacts (no staging, no DOWNLOAD, no ZIP) — the
        # refusal is recorded, never silent; the expensive packaging
        # compute is reserved for non-rejected candidates, and a
        # scientific verdict is never "recovered" into a package.
        if (self.env.epistemic_state or {}).get("final_status") == \
                "REJECTED":
            self._persist(
                "RANKED_PACKAGE_SKIPPED_SCIENTIFICALLY_REJECTED.json", {
                    "stage": "RANKED_PACKAGE_COMPILATION",
                    "entry_status": "SKIPPED",
                    "prerequisite": "CANDIDATE_NOT_SCIENTIFICALLY_REJECTED",
                    "skip_reason": (
                        "R399 W2.1: scientifically rejected run — no "
                        "candidate-bound ranked packages compiled "
                        "(recorded refusal, never absence)"),
                })
        else:
            try:
                self._compile_ranked_packages()
            except Exception as exc:  # noqa: BLE001 — the ranked record is
                self._persist("RANKED_PACKAGE_FAILED.json", {  # recorded, never silent
                    "stage": "RANKED_PACKAGE_COMPILATION",
                    "error": f"{type(exc).__name__}: {exc}",
                    "consequence": ("no ranked packages compiled; the ranked "
                                    "result set records ABSENT_NOT_COMPILED "
                                    "for every survivor — the run is NOT a "
                                    "finished discovery (honest, Art. XXV)")})
        # R540/R541: the ranked result set — the contract's
        # machine-readable "ranked technology packages" shape. Derived
        # from THIS run's own persisted artifacts (the selection record,
        # the per-candidate spec trios, the candidate-bound package
        # records, the final state). It binds each ranked survivor to
        # its OWN package identity (PROVEN from the on-disk ZIP), never
        # a borrowed #1 package. A diagnostic-only run records
        # diagnostic_only=true, not a fake finished discovery.
        try:
            from . import ranked_result_set as _rrs
            _rrs.persist_ranked_result_set(self.out, manifest)
        except Exception:  # noqa: BLE001 — the ranked record is
            pass            # additive; a failure never blocks the run
        # R542: the COMPLETION CONTRACT — the authoritative finished-
        # discovery verifier at the end of the real run path. It reads
        # the durable run record and answers: is this a finished
        # discovery? if not, exactly which contract component is
        # missing, is it recoverable by an existing engine path, did
        # the engine attempt that recovery, and what typed terminal
        # state remains. A bounded automatic recovery runs here for
        # the ONE tail-recoverable component (a survivor whose
        # candidate-bound package failed to compile -> the engine's
        # own package compiler retry, at most once). Mechanism /
        # adversarial / experiment recovery happened inside the run
        # (evolution / IMPROVE kill-point / experiment selector) and
        # its attempt evidence is read from the artifacts already on
        # disk. Typed constitutional blockers are never converted.
        try:
            from . import completion_contract as _cc
            _cc_record = _cc.persist_completion_contract(
                self.out, manifest,
                package_retry=self._ranked_package_retry)
            _cc_states = _cc.completion_states(_cc_record)
        except Exception as exc:  # noqa: BLE001 — disclosed, the run's
            self._persist("COMPLETION_CONTRACT_FAILED.json", {  # own earlier records stand
                "stage": "COMPLETION_CONTRACT",
                "error": f"{type(exc).__name__}: {exc}",
                "consequence": ("no completion contract record; the run "
                                "is NOT presented as a finished "
                                "discovery (fail closed, Art. XXV)")})
            _cc_states = None
        # R544: the durable final-state completion_states field is the
        # contract's OWN projection — re-persisted here AFTER the
        # contract step (post-retry truth), so no stale pre-contract
        # value can survive on the record and disagree with
        # COMPLETION_CONTRACT.json. When the contract step itself
        # failed, the field is an explicit contract-unavailable false
        # (fail closed), never the old optimistic rule.
        try:
            _final_doc = self._read_json("final_state.json") or {}
            if _cc_states is None:
                from . import completion_contract as _cc2
                _final_doc["completion_states"] = {
                    "PIPELINE_COMPLETED": True,
                    "DISCOVERY_COMPLETED": False,
                    "TECHNOLOGY_PACKAGE_COMPLETED": False,
                    "FINISHED_DISCOVERY": False,
                    "typed_terminal_state":
                        "COMPLETION_CONTRACT_UNAVAILABLE",
                    "missing_components": list(_cc2.COMPONENTS),
                    "authority": ("COMPLETION_CONTRACT.json via "
                                  "completion_contract (R544: one "
                                  "authority — the contract step failed, "
                                  "so finished is false)"),
                }
            else:
                _final_doc["completion_states"] = dict(_cc_states)
            self._persist("final_state.json", _final_doc)
        except Exception:  # noqa: BLE001 — the contract record stands;
            pass           # final_state keeps its earlier (honest,
                           # pre-contract) completion_states value
        # Cemetery records RESEARCH kills only. An infrastructure failure
        # (e.g. missing LLM credential) is not negative knowledge about the
        # mechanism (Art. XXV: unknown/failed-run is not a failure lesson).
        # R394 s6: a premise reject is not negative knowledge EITHER — the
        # premise was malformed before any mechanism existed to kill; it
        # teaches nothing about a mechanism class.
        # R416: the decision uses the PRE-evolution final state — GEN-1's
        # own adjudicated rejection is the negative-knowledge event; the
        # evolution outcome (EVOLVED_INVENTION_CANDIDATE etc.) is the
        # product-level state, not a retraction of the kill.
        research_reject = (
            final_pre_evolution.get("final_status") == "REJECTED"
            and "SYNTHESIZE" not in self.failed_stages
            and "PREMISE_GATE" not in self.failed_stages)
        if research_reject:
            self._cemetery_update(final_pre_evolution)
        else:
            self._persist("cemetery_update.json",
                          {"appended": False,
                           "reason": "not a research kill (infrastructure "
                                     "failure or non-reject outcome); cemetery "
                                     "preserved untouched"})
        return manifest

    # ------------------------------------------------------------------
    def _restore_progress(self) -> Optional[str]:
        """Restore envelope + stage_log from the LAST persisted OK stage
        snapshot. Returns the stage name restored from, or None. A failed
        tail stage is retried (the operator reruns after fixing the
        environment); only OK stages count as done (Art. XXIV: the
        persisted artifact is the authority, not the narrative)."""
        last_ok: Optional[str] = None
        for stage in STAGE_ORDER:
            p = self.out / f"envelope_{stage}.json"
            if not p.exists():
                continue
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 — corrupt snapshot = redo stage
                continue
            entries = d.get("stage_log") or []
            ok_here = any(e.get("stage") == stage and e.get("status") == "OK"
                          for e in entries)
            if ok_here:
                last_ok = stage
        if last_ok is None:
            return None
        d = json.loads((self.out / f"envelope_{last_ok}.json").read_text(encoding="utf-8"))
        self.env = Candidate.from_dict(d)
        return last_ok

    # ------------------------------------------------------------------
    def _post_rank_pipeline(self, run_ctx: Dict[str, Any]) -> None:
        """SURVIVOR -> INVENTION_SPECIFICATION -> ENGINEERING_SPECIFICATION
        -> ADVERSARIAL ENGINEERING ATTACK -> REPAIR (V2) -> STRONGEST-
        SURVIVOR SELECTION -> BUYER PACKAGE -> QUALITY GATE.

        E15-E: when >= 2 providers are configured, independent invention
        candidates join the candidate set with explicit disagreement
        objects (never forced to consensus).
        E15-F: every candidate is attacked on the ten engineering targets;
        KILL verdicts remove the candidate BEFORE any document is made.

        (R414 fix: this method reads ENGINE_CAD_PROVIDER / ENGINE_CAD_LLM
        from the environment, but `import os as _os` existed only in the
        OTHER env-reading methods — the CAD pass raised
        NameError: name '_os' and the run proceeded WITHOUT its 3D
        section. Caught live by the R414 acceptance run's honest
        degradation ledger; the fix is the import, nothing else.)
        E15-G: REPAIR verdicts mutate the engineering artifact itself
        (V2 + ledger); cosmetic changes do not pass.
        E15-H: only the strongest survivor reaches full dossier
        generation; discovery quality comes before document production.
        E15-B: the rendered package must pass the substantive quality gate
        (FAIL blocks the release; CONDITIONAL releases with recorded
        deficient areas).

        Rehearsal flag is False here: this runs only on a real loop
        envelope. Any failure records an explicit FAILED state in the run
        directory; it never fabricates a package."""
        import os as _os
        import time as _ptime
        # R511 measurement-only attribution (NO semantic change): phase
        # wall times + per-candidate gauntlet rows for the runtime
        # attribution report. Additive sidecar only (POST_RANK_
        # ATTRIBUTION.json); every persist is guarded so measurement
        # can never fail the run (Art. IX). Call-context phase labels
        # (POST_RANK_* namespace, never STAGE_ORDER names) make
        # post-rank LLM spend attributable in the routing ledger via
        # the existing R451-C1.3-3 mechanism — no ledger change.
        _pra: Dict[str, Any] = {"phase_s": {}, "candidates": [],
                                "pool": {}, "mutations": {}}
        _pra_t0: Dict[str, float] = {}

        def _pra_start(_k: str) -> None:
            _pra_t0[_k] = _ptime.perf_counter()

        def _pra_stop(_k: str) -> None:
            _t = _pra_t0.pop(_k, None)
            if _t is not None:
                _pra["phase_s"][_k] = _pra["phase_s"].get(_k, 0.0) + (
                    _ptime.perf_counter() - _t)

        def _pra_persist() -> None:
            try:
                self._persist("POST_RANK_ATTRIBUTION.json", {
                    "schema": "POST_RANK_ATTRIBUTION/1.0",
                    "run_id": self.run_id,
                    "phases": dict(_pra["phase_s"]),
                    "pool": dict(_pra["pool"]),
                    "candidates": list(_pra["candidates"]),
                    "mutations": dict(_pra["mutations"]),
                    "recorded_at": utc_now()})
            except Exception:
                pass

        _cctx.set_stage("POST_RANK")
        _pra_start("POST_RANK")
        # R440.1: `from .package_factory import generate_buyer_package` is
        # REMOVED — the old factory is retired from production (archived,
        # Art. LXIV); the canonical package compiler owns packaging.
        from .engineering_attack import (attack_engineering,
                                         repair_engineering,
                                         select_survivors)
        from .engineering_spec import build_engineering_spec
        from .experiment_selector import select_decisive_experiment
        from .invention_spec import build_invention_spec
        try:
            spec = build_invention_spec(self.env, run_ctx)
            self._spec = spec
            self._persist("INVENTION_SPECIFICATION.json", spec)
            self._naive_survivor = bool(
                (spec.get("_survivor_gate") or {}).get("survivor"))
            if not self._naive_survivor:
                # CEO E16-F: the discovery loop rejected the naive
                # candidate. The recorded EXPLORATION GRID (E16-E) now
                # generates the candidate set; every grid candidate faces
                # the SAME engineering attack -> repair -> selection ->
                # package -> E16-H release gate. The naive candidate stays
                # dead. Grid candidates carry the honest marker that
                # discovery-level verification did NOT run for them, so
                # the release gate holds them for human review at best
                # (never an automatic RELEASED without the full loop).
                self._persist("SURVIVOR_GATE.json", {
                    "stage": "SURVIVOR_GATE",
                    "final_status": (spec.get("_survivor_gate") or {})
                    .get("final_status"),
                    "resolution": "exploration grid advances candidates "
                                  "to the engineering gauntlet (E16-F); "
                                  "discovery-level verification was NOT "
                                  "re-run per grid candidate — recorded "
                                  "honestly",
                })

            # ---------- E15-E: multi-model ensemble (honest, non-fatal) --
            # R399 W2.3: expensive candidate generation requires >= 1
            # VERIFIED_EVIDENCE_ITEM (directive: "EVIDENCE VERIFICATION
            # FAILURE: Do not execute the diversity grid" — the same
            # gate applies to the ensemble, the other expensive
            # candidate generator). The shared entry-justification helper
            # stamps the decision; zero verified items -> SKIPPED with
            # the measured counts (never a silent code path).
            ensemble = None
            _cctx.set_stage("POST_RANK_ENSEMBLE")
            _pra_start("ENSEMBLE")
            _ens_entry = stage_entry.justify(
                "ENSEMBLE", self.env, self.failed_stages,
                self._skipped_stages)
            if _ens_entry["entry_status"] == "SKIPPED":
                ensemble = {
                    "ensemble": "MULTI_MODEL_DISAGREEMENT (E15-E)",
                    "status": "SKIPPED_EVIDENCE_VERIFICATION_FAILED",
                    "entry": _ens_entry,
                    "note": ("zero verified evidence items on the "
                             "envelope — ensemble candidates would be "
                             "generated from unverified evidence "
                             "(R399 W2.3); nothing was fabricated "
                             "(Art. XXV)"),
                }
            else:
                try:
                    from .ensemble import ensemble_synthesize
                    if self.env.evidence:
                        ensemble = ensemble_synthesize(self.problem,
                                                       self.env.evidence)
                    else:
                        ensemble = {
                            "ensemble": "MULTI_MODEL_DISAGREEMENT (E15-E)",
                            "status": "NO_EVIDENCE",
                            "entry": _ens_entry,
                            "note": "no custodied evidence on the envelope; "
                                    "no ensemble ran and no disagreement was "
                                    "fabricated (Art. XXV)"}
                except Exception as exc:  # noqa: BLE001 — recorded, non-fatal
                    ensemble = {"ensemble": "MULTI_MODEL_DISAGREEMENT (E15-E)",
                                "status": "ENSEMBLE_ERROR",
                                "entry": _ens_entry,
                                "error": f"{type(exc).__name__}: {exc}"}
            self._persist("ENSEMBLE_DISAGREEMENT.json", ensemble)
            _pra_stop("ENSEMBLE")
            _pra["pool"]["ensemble_members"] = len(
                (ensemble or {}).get("members") or [])
            _pra["pool"]["ensemble_status"] = (ensemble or {}).get("status")
            _cctx.set_stage("POST_RANK")
            if ensemble.get("disagreements"):
                spec = dict(spec,
                            _ensemble_disagreements=ensemble["disagreements"])
                self._spec = spec
                self._persist("INVENTION_SPECIFICATION.json", spec)

            # ---------- E15-H: the candidate set --------------------------
            # primary = the discovery-loop survivor; ensemble members join
            # as independent invention candidates (same problem, same
            # evidence, different model path).
            #
            # R376 (prior-art differentiation directive, defect class E):
            # a grid/ensemble candidate MUST NOT inherit the naive
            # candidate's collision results — measured defect
            # (M1_m1_t02_knee...): the CFRP grid candidate carried
            # 'data marketplace' patents found by the NAIVE candidate's
            # surveillance-system queries. Every non-primary candidate
            # now gets its OWN mechanism-centered collision run; on
            # failure the prior-art state is UNRESOLVED_INSUFFICIENT_
            # EVIDENCE with the error recorded — inherited art is never
            # silently reused and unknown is never converted (Art. XXV).
            _pra_start("POOL_BUILD")
            _cctx.set_stage("POST_RANK_POOL")

            def _collision_for_candidate(mm: Dict[str, Any]):
                """Returns (result_dict_or_None, error_string_or_None).
                ALWAYS a 2-tuple — a bare dict return would unpack its
                KEYS into (new_collision, coll_err) and crash every grid
                candidate (measured: GRID_ERROR TypeError on the first
                fresh medical run)."""
                try:
                    from .prior_art_v2_bridge import candidate_collision
                    _cc_t0 = _ptime.perf_counter()
                    _cc_res = candidate_collision(mm, self.problem)
                    _pra["phase_s"]["POOL_COLLISION"] = (
                        _pra["phase_s"].get("POOL_COLLISION", 0.0)
                        + (_ptime.perf_counter() - _cc_t0))
                    _pra["pool"]["pool_collision_runs"] = (
                        _pra["pool"].get("pool_collision_runs", 0) + 1)
                    return _cc_res, None
                except Exception as exc:  # noqa: BLE001 — honest record
                    return None, f"{type(exc).__name__}: {exc}"

            def _env_with_candidate(cand: Dict[str, Any]):
                d = self.env.to_dict()
                mm = dict(d.get("mechanism_map") or {})
                mm.update({
                    "mechanism": cand.get("mechanism", ""),
                    "intervention": cand.get("intervention", ""),
                    "expected_effect": cand.get("expected_effect", ""),
                    "falsification_test": cand.get("falsification_test", ""),
                    "mechanism_source_span":
                        cand.get("mechanism_source_span", ""),
                    "span_derivation": cand.get("span_derivation"),
                    "raw_candidate": cand})
                d["mechanism_map"] = mm
                new_collision, coll_err = _collision_for_candidate(mm)
                if new_collision is not None:
                    d["collision_results"] = new_collision["collision"]
                    d["prior_art"] = new_collision["prior_art"]
                else:
                    d["collision_results"] = {
                        "strategy": "mechanism-centered multi-query (R376)",
                        "collision_rerun_error": coll_err,
                        "novelty_risk": "UNRESOLVED_INSUFFICIENT_EVIDENCE",
                        "differentiation_resolution": {
                            "state": "UNRESOLVED_INSUFFICIENT_EVIDENCE",
                            "epistemic_class": "SEARCH_RESULT",
                            "reason": f"per-candidate collision re-run "
                                      f"failed: {coll_err}",
                            "constitutional_limitation":
                                "unknown stays unknown (Art. XXV)"},
                        "nearest_prior_art": [],
                    }
                    d["prior_art"] = {
                        "prior_art_status":
                            "UNRESOLVED_INSUFFICIENT_EVIDENCE",
                        "differentiation_resolution":
                            d["collision_results"][
                                "differentiation_resolution"],
                        "state_vocabulary": "collision_resolution R376"}
                return Candidate.from_dict(d)

            pool: List[Dict[str, Any]] = []
            if self._naive_survivor:
                pool.append({
                    "key": "primary",
                    "candidate_id": (self.env.candidate_id
                                     or f"primary:{self.run_id}"),
                    "env_view": self.env,
                    "spec": spec,
                    "origin": "DISCOVERY_LOOP_SURVIVOR"})
            for m in (ensemble or {}).get("members", []):
                cand = m.get("candidate") or {}
                if (m.get("status") == "OK"
                        and cand.get("intervention")):
                    pool.append({
                        "key": (m.get("role") or "member").lower(),
                        "candidate_id": cand["candidate_id"],
                        "env_view": _env_with_candidate(cand),
                        "spec": None,
                        "origin": f"ENSEMBLE_{m.get('role')}"
                                  f"({m.get('provider_id')})"})

            # ---- E16-E/E16-F: the exploration grid -----------------------
            # When the discovery loop rejected the naive candidate, the
            # recorded exploration angles x configured providers generate
            # the candidate set for the engineering gauntlet.
            # INFRASTRUCTURE EXCEPTION (Art. XXV, M1 campaign 2026-08-29):
            # when the naive candidate was never adjudicated — evaluator
            # transport failed (adjudication_blocked, final_status UNKNOWN)
            # — the grid is SKIPPED: generating unverified grid candidates
            # through the same endpoint that just failed the adjudication
            # burns transport windows without new evidence. The correct
            # next action is re-running the loop when transport recovers
            # (the run stays resumable). A SCIENTIFIC rejection (REJECTED)
            # still runs the grid unchanged.
            adjudication_blocked = bool(
                (self.env.epistemic_state or {}).get("adjudication_blocked"))
            grid_result = None
            _grid_status: Optional[str] = None
            _cctx.set_stage("POST_RANK_GRID")
            _pra_start("GRID")
            # R183 KILL SHIP: the typed router now sends EVERY problem
            # class to the CHEAP arm (problem_router/2.0.0, basis
            # eval/r183_kill_decision.json). The exploration grid is
            # DISABLED with a typed, persisted record carrying the
            # measured basis on both classes: mitigation 1/12 genuine
            # (r177s1), invention 4/12 CI-lower 0.138 with paired
            # collider delta 0.0 (r183). The skip label keeps its
            # historical string for byte compatibility; the verifier
            # legs are never disabled.
            from .problem_router import route_disabled_stages
            _route = route_disabled_stages(self.problem or {})
            if _route["route"] == "CHEAP_ARM" and \
                    "EXPLORATION_GRID" in _route["disabled_stages"]:
                # R206: the medical-device domain carries a physics
                # verifier (simglucose_evaluator/1.0.0, the auditor-
                # APPROVED preregistration); import it lazily here so
                # the evaluator sits in the production import closure
                # (MODULE_INVENTORY) and the domain is reachable from
                # the conductor. No behavior change for other classes.
                from . import simglucose_evaluator  # noqa: F401
                self._persist("EXPLORATION_GRID.json", {
                    "status": "SKIPPED_ROUTE_MITIGATION_CHEAP_ARM",
                    "route": _route,
                    "reason": (_route["basis"]
                               + "; the cheap arm (ensemble best-of-N + "
                                 "the composer validate-repair verifier) "
                                 "serves this problem class; every "
                                 "verifier leg stays on (the verifier is "
                                 "never a cost lever)"),
                })
                _grid_status = "SKIPPED_ROUTE_MITIGATION_CHEAP_ARM"
                _pra["pool"]["grid_status"] = \
                    "SKIPPED_ROUTE_MITIGATION_CHEAP_ARM"
                _cctx.set_stage("POST_RANK")
            if adjudication_blocked:
                self._persist("EXPLORATION_GRID.json", {
                    "status": "SKIPPED_ADJUDICATION_BLOCKED",
                    "reason": ("naive candidate was never adjudicated "
                               "(evaluator transport failure — Art. XXV); "
                               "the exploration grid would spend the same "
                               "degraded transport on candidates that "
                               "cannot be discovery-verified either. "
                               "Re-run the loop when transport recovers."),
                })
                _grid_status = "SKIPPED_ADJUDICATION_BLOCKED"
            if not self._naive_survivor and not adjudication_blocked:
                # R399 W2.3 (the directive's exact gate): the diversity
                # grid is expensive candidate generation — it requires
                # >= 1 VERIFIED_EVIDENCE_ITEM. A run that died of
                # evidence-verification failure must not pay for 4+ LLM
                # candidates that can never be discovery-verified on the
                # same unverified evidence (audit measurement: >=4
                # cand:DIV:* candidates on an evidence-dead run). The
                # shared helper stamps the decision with the measured
                # counts — a skip is a recorded refusal, never absence.
                # R178 DIR-3 SHIP: the ROUTE verdict outranks the
                # evidence gate for the RECORD (a mitigation problem's
                # grid record must be the typed route skip — the cheap
                # arm serves the class regardless of evidence state;
                # the R399 evidence skip remains for architecture-route
                # problems). The route skip record itself was already
                # persisted at the section head; nothing is generated
                # on either branch.
                _route_cheap = (_route["route"] == "CHEAP_ARM" and
                                "EXPLORATION_GRID" in
                                _route["disabled_stages"])
                _grid_entry = stage_entry.justify(
                    "EXPLORATION_GRID", self.env, self.failed_stages,
                    self._skipped_stages)
                if _route_cheap:
                    # R183: the grid is disabled on EVERY problem class by
                    # the kill decision. The route-skip record persisted at
                    # the section head is preserved; if the R399 evidence
                    # gate ALSO fires, merge its typed attribution into
                    # that record so the reason is never silently lost
                    # (Art. XXV: a skip is a recorded refusal, never
                    # absence; no grid candidates are generated on either
                    # branch).
                    _rec = json.loads(
                        (self.out / "EXPLORATION_GRID.json").read_text(
                            encoding="utf-8"))
                    _ve = stage_entry.verified_evidence_prerequisite(
                        self.env)
                    if not _ve["satisfied"]:
                        _rec["status"] = \
                            "SKIPPED_EVIDENCE_VERIFICATION_FAILED"
                        _rec["entry"] = _grid_entry
                        _rec["reason"] = (
                            _grid_entry.get("skip_reason")
                            + "; the naive candidate stays dead (its own "
                              "verification failed); no grid candidates "
                              "were generated on unverified evidence "
                              "(R399 W2.3); the grid is also disabled by "
                              "route on every problem class after the "
                              "R183 kill")
                        _rec["route_skip_status"] = \
                            "SKIPPED_ROUTE_MITIGATION_CHEAP_ARM"
                        _grid_status = \
                            "SKIPPED_EVIDENCE_VERIFICATION_FAILED"
                    else:
                        _grid_status = "SKIPPED_ROUTE_MITIGATION_CHEAP_ARM"
                    self._persist("EXPLORATION_GRID.json", _rec)
                elif _grid_entry["entry_status"] == "SKIPPED":
                    self._persist("EXPLORATION_GRID.json", {
                        "status": "SKIPPED_EVIDENCE_VERIFICATION_FAILED",
                        "entry": _grid_entry,
                        "reason": (_grid_entry.get("skip_reason")
                                   + "; the naive candidate stays dead "
                                     "(its own verification failed); no "
                                     "grid candidates were generated on "
                                     "unverified evidence (R399 W2.3)"),
                    })
                    _grid_status = "SKIPPED_EVIDENCE_VERIFICATION_FAILED"
                elif (_route["route"] == "CHEAP_ARM" and
                        "EXPLORATION_GRID" in _route["disabled_stages"]):
                    # R178 DIR-3 SHIP: the route split already
                    # persisted the typed skip record above; this arm
                    # generates nothing (the cheap arm serves this
                    # problem class) and falls through with the route
                    # status already stamped.
                    pass
                else:
                    try:
                        from .candidate_diversity import (generate_diverse_candidates,
                                                          measure_diversity)
                        grid_result = generate_diverse_candidates(
                            self.problem, self.env.evidence or [])
                        grid_result["entry"] = _grid_entry
                        self._persist("EXPLORATION_GRID.json", grid_result)
                        # R137 DIR-4B: grid candidates previously entered
                        # the engineering pool with ONLY the lexical
                        # span_derivation check as support evidence — the
                        # mechanism_space verification instrument (the
                        # same one every discovery-loop candidate faces)
                        # never ran on them. Fix: build the structured
                        # evidence view ONCE and run
                        # verify_mechanism_support per grid candidate.
                        # A lexical span score alone never establishes
                        # scientific support (the directions' exact
                        # constraint); each candidate now carries the
                        # canonical SUPPORTED/PARTIALLY_SUPPORTED/
                        # CONTESTED/NOT_ENOUGH_EVIDENCE verdict, and a
                        # CONTRADICTS verdict marks the candidate
                        # unverified-blocked (held for human review —
                        # the same honest marker the release gate
                        # already uses for unverified grid candidates).
                        _grid_structured = []
                        try:
                            from . import stage_entry as _se_grid
                            from . import mechanism_space as _ms_grid
                            _by_id = {str(it.get("id")): it
                                      for it in (self.env.evidence or [])}
                            for _cls in _se_grid.verified_evidence_items(self.env):
                                _rec = _by_id.get(str(_cls.get("source_id"))) or {}
                                if not _rec:
                                    continue
                                _t = str(_rec.get("title") or "")
                                _a = str(_rec.get("abstract") or "")
                                _rt = f"{_t}. {_a}".strip()
                                _grid_structured.append({
                                    # the REAL frozen record id — a
                                    # grid-sourced binding must name a
                                    # record the resolver can resolve;
                                    # the R138-era lean_ item_id alias
                                    # is RETIRED as an evidence_id
                                    # source (the DELETE LIST: the
                                    # producer never emits aliases;
                                    # item_id keeps the lean_ tag for
                                    # grid-view traceability only, and
                                    # the binding producer prefers "id")
                                    "id": str(_rec.get("id")),
                                    "item_id": f"lean_{_rec.get('id')}",
                                    "structured_hash": __import__("hashlib").sha256(
                                        _rt.encode("utf-8", "replace")).hexdigest(),
                                    "fields": {"system": {"value": _t},
                                               "abstract": {"value": _a},
                                               "mechanism": {"value": _rt},
                                               "observed_effect": {"value": _a}},
                                    "source": _rec.get("source") or _rec.get("id"),
                                    "relevance": _cls.get("relevance"),
                                    "_record_text": _rt})
                        except Exception as _exc:  # noqa: BLE001
                            # the structured view is best-effort; an
                            # empty view makes every candidate
                            # NOT_ENOUGH_EVIDENCE (honest, never a pass)
                            grid_result["verification_view_error"] = (
                                f"{type(_exc).__name__}: {_exc}")
                        _grid_verified = 0
                        _grid_blocked = 0
                        for c in grid_result.get("candidates", []):
                            f = c.get("fields") or {}
                            if not f.get("intervention"):
                                continue
                            grid_cand = {
                                "candidate_id": c["candidate_id"],
                                "mechanism": f.get("mechanism", ""),
                                "intervention": f.get("intervention", ""),
                                "expected_effect": f.get("expected_effect", ""),
                                "falsification_test":
                                    f.get("falsification_test", ""),
                                "mechanism_source_span":
                                    f.get("mechanism_source_span", ""),
                                "span_derivation": f.get("span_derivation"),
                                # R139 DIR-3 (the auditor's fix): the
                                # grid candidate's source_evidence cited
                                # self.env.evidence[0] — the FIRST
                                # frozen record, whatever it was, i.e.
                                # a citation of a record that may not
                                # support the mechanism at all. The
                                # citation now comes from the
                                # candidate's OWN verified binding
                                # (assigned below from the canonical
                                # verification); until the binding
                                # resolves this stays EMPTY — never a
                                # wrong record.
                                "source_evidence": {
                                    "source_id": "", "source_hash": ""},
                                "exploration_angle": c.get("angle"),
                                "exploration_provider": c.get("provider_id")}
                            # R137 DIR-4B: the canonical per-candidate
                            # discovery verification (the same instrument
                            # the lean path runs on ITS retained
                            # candidates — one authority, no second
                            # evaluator, Art. IV)
                            _sup = None
                            if _grid_structured:
                                try:
                                    from .mechanism_space import \
                                        verify_mechanism_support
                                    _sup = verify_mechanism_support(
                                        grid_cand, _grid_structured,
                                        self.problem)
                                    grid_cand["mechanism_support"] = _sup
                                    _state = _sup.get(
                                        "mechanism_support_state")
                                    # R139 DIR-3: the grid candidate's
                                    # source_evidence cites ITS OWN
                                    # resolved binding record (the
                                    # frozen record the support
                                    # verification actually matched) —
                                    # the identity resolution rules from
                                    # the lean path apply here too:
                                    # exactly-one record, span-in-record,
                                    # hash match; a non-resolving binding
                                    # leaves the citation EMPTY (never
                                    # evidence[0], never an alias).
                                    try:
                                        from .adapters import \
                                            _resolve_binding_identity
                                        _b = (_sup or {}).get(
                                            "evidence_binding") or {}
                                        _gok, _gr, _grec = \
                                            _resolve_binding_identity(
                                                _b, _grid_structured)
                                        if _gok and _grec:
                                            grid_cand["source_evidence"] = {
                                                "source_id": _grec["id"],
                                                "source_hash":
                                                    _grec["content_hash"]}
                                    except Exception:  # noqa: BLE001
                                        pass  # citation stays empty
                                    if _state in (
                                            "SUPPORTED",
                                            "PARTIALLY_SUPPORTED"):
                                        _grid_verified += 1
                                    elif _state == "CONTESTED":
                                        # a contradicting evidence item
                                        # blocks the candidate from the
                                        # automatic pool (held for human
                                        # review; never silently dropped)
                                        _grid_blocked += 1
                                        c["_verification_blocked"] = _state
                                    # NOT_ENOUGH_EVIDENCE: recorded on
                                    # the candidate, still enters the
                                    # pool explicitly UNVERIFIED (the
                                    # release gate holds it for human
                                    # review — unchanged discipline)
                                except Exception as _vexc:  # noqa: BLE001
                                    grid_cand["mechanism_support"] = {
                                        "mechanism_support_state":
                                            "VERIFICATION_ERROR",
                                        "error": f"{type(_vexc).__name__}: "
                                                 f"{_vexc}"[:200]}
                            if c.get("_verification_blocked"):
                                continue
                            # R401 resume-robustness: a grid candidate
                            # whose kill record already exists needs NO
                            # env_view (and NO re-burned per-candidate
                            # collision) — the gauntlet loop skips it at
                            # the persisted kill before touching the view
                            _dead_grid = (
                                self.out /
                                f"PACKAGE_FAILED_grid-{c.get('angle')}"
                                ".json").exists()
                            pool.append({
                                "key": f"grid-{c.get('angle')}",
                                "candidate_id": c["candidate_id"],
                                "env_view": None if _dead_grid else
                                _env_with_candidate(grid_cand),
                                "spec": None,
                                "origin": f"EXPLORATION_GRID_{c.get('angle')}"
                                          f"({c.get('provider_id')})",
                                "span_underived": bool(
                                    (f.get("span_derivation") or {})
                                    .get("underived")),
                                "mechanism_support_state": (
                                    (_sup or {}).get(
                                        "mechanism_support_state")
                                    if _sup else "UNVERIFIED_NO_VIEW"),
                                # R138 DIR-2: the grid rule now
                                # matches the lean path — a GROUNDED
                                # binding is REQUIRED; PARTIALLY_
                                # SUPPORTED alone (the R137 defect)
                                # no longer marks a candidate
                                # discovery_verified
                                "discovery_verified": bool(
                                    _sup and _sup.get(
                                        "mechanism_support_state") in (
                                        "SUPPORTED",
                                        "PARTIALLY_SUPPORTED")
                                    and (((_sup or {}).get(
                                        "evidence_binding") or {})
                                        .get("grounded")))})
                        grid_result["r137_verification"] = {
                            "n_candidates_with_intervention": (
                                _grid_verified + _grid_blocked
                                + sum(1 for c in grid_result.get(
                                    "candidates", [])
                                    if (c.get("fields") or {}).get(
                                        "intervention")
                                    and not c.get("_verification_blocked")
                                    and "mechanism_support" not in (
                                        c.get("fields") or {}))),
                            "n_verified": _grid_verified,
                            "n_contested_blocked": _grid_blocked,
                            "instrument": "mechanism_space."
                                          "verify_mechanism_support "
                                          "(the canonical instrument — "
                                          "one authority, no second "
                                          "evaluator)",
                            "note": ("grid candidates now carry the same "
                                     "per-candidate discovery verification "
                                     "as lean-path candidates; a lexical "
                                     "span score alone never establishes "
                                     "scientific support")}
                        self._persist("EXPLORATION_GRID.json", grid_result)
                    except Exception as exc:  # noqa: BLE001 — recorded, honest
                        import traceback as _tb
                        self._persist("EXPLORATION_GRID.json", {
                            "status": "GRID_ERROR",
                            "error": f"{type(exc).__name__}: {exc}",
                            "traceback": _tb.format_exc()[-2000:]})
                        grid_result = None
                        _grid_status = "GRID_ERROR"
            _pra_stop("GRID")
            if _grid_status is None and grid_result is not None:
                _grid_status = (grid_result.get("status") or "OK")
            _pra["pool"]["grid_candidates"] = len(
                (grid_result or {}).get("candidates") or [])
            _pra["pool"]["grid_status"] = _grid_status
            _cctx.set_stage("POST_RANK")

            # ---- R401: the structured mechanism space candidates ----
            # R139 DIR-3: the lifecycle gate at the ACTUAL engine
            # boundary. Only ADMISSIBLE candidates join the automatic
            # gauntlet pool; ungrounded hypotheses are RETAINED and
            # routed through the enrichment executor (the existing
            # retrieval + canonical verification), then either join
            # ENRICHED (with full provenance) or stay explicitly HELD —
            # never silently discarded, never treated as verified.
            ms = self.env.mechanism_space or {}
            _ms_adm, _ms_ungrounded = ms_pool_admission_split(
                ms.get("candidates") or [])
            if _ms_ungrounded:
                _enr = enrich_ungrounded_hypotheses(
                    self.problem, _ms_ungrounded, self.out,
                    frozen_items=self.env.evidence or [])
                _ms_adm.extend(_enr["enriched"])
                ms["enrichment_ledger"] = _enr["ledger"]
                self._persist("ENRICHMENT_LEDGER.json", _enr["ledger"])
                _pra["pool"]["enrichment"] = {
                    "n_ungrounded_held": len(_ms_ungrounded),
                    "n_enriched_grounded": len(_enr["enriched"]),
                    "n_attempts": (_enr["ledger"] or {}).get(
                        "n_attempts", 0)}
            _ms_seq: Dict[str, int] = {}
            for c in _ms_adm:
                if not c.get("candidate_id"):
                    continue
                op = c.get("transformation_operator", "OP")
                _ms_seq[op] = _ms_seq.get(op, 0) + 1
                # primary_source is a dict on the structured path but a
                # plain source-name string on the lean path (adapters
                # R453: rec source/id) — a string carries no
                # content_hash; unknown stays unknown (Art. XXV).
                _ms_primary_source = (
                    (c.get("evidence_bundle") or {}).get("primary_source"))
                _ms_source_hash = (
                    _ms_primary_source.get("content_hash", "")
                    if isinstance(_ms_primary_source, dict) else "")
                mech_cand = {
                    "candidate_id": c["candidate_id"],
                    "mechanism": c.get("mechanism", ""),
                    "intervention": c.get("intervention", ""),
                    "expected_effect": c.get("predicted_effect",
                                             c.get("expected_effect", "")),
                    "falsification_test": c.get(
                        "testable_prediction", ""),
                    "mechanism_source_span": c.get(
                        "mechanism_source_span", ""),
                    "source_evidence": {
                        "source_id": (c.get("evidence_bundle") or {})
                        .get("primary_item_id", ""),
                        "source_hash": _ms_source_hash},
                    "mechanism_support": c.get("mechanism_support"),
                    "mechanism_space_candidate": c,
                    "derivation_trace": c.get("derivation_trace"),
                }
                _mech_key = f"mech-{op}-{_ms_seq[op]}"
                _dead_mech = self._persisted_skip(_mech_key) or (
                    self.out / f"PACKAGE_FAILED_{_mech_key}.json"
                ).exists()
                # R401 resume-robustness: the per-candidate env (which
                # embeds its OWN collision run — minutes of network
                # work) is persisted once and REUSED on every resume;
                # the record on disk is the authority (Art. X)
                _env_file = self.out / f"ENVELOPE_{_mech_key}.json"
                if _dead_mech:
                    _mech_env = None
                elif _env_file.exists():
                    try:
                        _mech_env = Candidate.from_dict(
                            json.loads(_env_file.read_text(encoding="utf-8")))
                    except Exception:  # noqa: BLE001 — corrupt record
                        _mech_env = _env_with_candidate(mech_cand)
                        self._persist(f"ENVELOPE_{_mech_key}.json",
                                      _mech_env.to_dict())
                else:
                    _mech_env = _env_with_candidate(mech_cand)
                    self._persist(f"ENVELOPE_{_mech_key}.json",
                                  _mech_env.to_dict())
                pool.append({
                    "key": _mech_key,
                    "candidate_id": c["candidate_id"],
                    "env_view": _mech_env,
                    "spec": None,
                    "origin": f"MECHANISM_SPACE_{op}",
                    "mechanism_space_candidate": c,
                })

            # ---------- R401B B8: the CHEAP-FIRST scientific filter ----------
            # Mechanism-space candidates are screened BEFORE the
            # expensive gauntlet: representability (disclosure, never a
            # kill), declared-envelope constraint screen, baseline
            # direction screen, then TOP-N by cheap score. Screened-out
            # and deferred candidates keep their FULL structured record
            # on disk (learning-critical information, never lost).
            # Every skip carries the explicit reason.
            _pra_stop("POOL_BUILD")
            _cctx.set_stage("POST_RANK")
            _pra["pool"]["n_total"] = len(pool)
            _pra["pool"]["origins"] = {
                str(_o): sum(1 for _c in pool
                             if str(_c.get("origin", "")).startswith(_o))
                for _o in ("DISCOVERY_LOOP_SURVIVOR", "ENSEMBLE",
                           "EXPLORATION_GRID", "MECHANISM_SPACE")}
            ms_pool_keys = [c["key"] for c in pool
                            if c["key"].startswith("mech-")]
            if ms_pool_keys:
                from .cheap_screen import screen_candidate, rank_top_n
                screened = []
                for c in pool:
                    if not c["key"].startswith("mech-"):
                        continue
                    screen = screen_candidate(
                        c.get("mechanism_space_candidate") or {},
                        self.problem)
                    c["cheap_screen"] = screen
                    screened.append(screen)
                topn = rank_top_n(
                    screened, int(os.environ.get("R401_TOP_N", "6")))
                self._persist("CHEAP_SCREEN.json", {
                    "cheap_screen_version": "cheap_screen/1.0.0",
                    "policy": ("B8 ladder: structured mechanism -> "
                               "distinctness -> representability -> "
                               "cheap constraint screen -> baseline "
                               "screen -> top-N -> expensive "
                               "evaluation -> attack -> improvement -> "
                               "CAD/release; kills only on cheaply "
                               "decidable defects; UNDECIDED advances"),
                    "screens": screened,
                    "topn": {k: v for k, v in topn.items()
                             if k != "screens"},
                    "deferred": topn.get("deferred", [])})
                for c in pool:
                    if not c["key"].startswith("mech-"):
                        continue
                    screen = c["cheap_screen"]
                    cid = screen.get("candidate_id")
                    if screen["state"] == "SCREENED_OUT":
                        self._persist(
                            f"PACKAGE_SKIPPED_CHEAP_SCREEN_{c['key']}.json",
                            {"stage": "CHEAP_SCREEN",
                             "candidate_id": cid,
                             "reasons": screen["reasons"],
                             "checks": screen["checks"],
                             "structured_candidate": c.get(
                                 "mechanism_space_candidate"),
                             "note": ("the full structured record is "
                                      "preserved — learning-critical "
                                      "information stays available "
                                      "(B8)")})
                        continue
                    if cid in {d.get("candidate_id")
                               for d in topn.get("deferred", [])}:
                        d = next(x for x in topn.get("deferred", [])
                                 if x.get("candidate_id") == cid)
                        self._persist(
                            f"PACKAGE_SKIPPED_TOPN_{c['key']}.json",
                            {"stage": "TOPN",
                             "candidate_id": cid,
                             "cheap_score": screen["cheap_score"],
                             "rank": d.get("rank"),
                             "reason": d.get("skip_reason"),
                             "structured_candidate": c.get(
                                 "mechanism_space_candidate")})
                        continue

            # ---------- E15-F/E15-G: attack all, repair viable ------------
            evaluated: List[Dict[str, Any]] = []
            _cctx.set_stage("POST_RANK_GAUNTLET")
            _pra_start("GAUNTLET")
            # DIRECTIVE 3 (owner audit round 2026-11-12): BATCH THE
            # ATTACK ACROSS CANDIDATES IN ONE CALL. The independent
            # adversarial attack for every mech-/grid- candidate that
            # lacks a persisted record runs HERE, in ONE batched call
            # (independent_attack_batch — the same verdict contract,
            # grounding check, and record shape per candidate); the
            # loop below then REUSES the persisted per-candidate
            # records through its existing resume-cache path — the
            # gauntlet's per-candidate semantics are untouched, only
            # the transport is batched (Art. X: one transport shape).
            # FABRIC_ATTACK_BATCH=0 restores the per-candidate calls
            # for the ablation arm (explicit arm selection, default
            # batched).
            if os.environ.get("FABRIC_ATTACK_BATCH", "1") != "0":
                try:
                    _batch_pending = []
                    for c in pool:
                        _k = c["key"]
                        if not (_k.startswith("mech-")
                                or _k.startswith("grid-")):
                            continue
                        if (self.out /
                                f"INDEPENDENT_ATTACK_{_k}.json").exists():
                            continue
                        _ms_cand = (c.get("mechanism_space_candidate")
                                    or {})
                        _batch_pending.append((
                            c, _ms_cand if _ms_cand else {
                                "candidate_id": c["candidate_id"],
                                "mechanism": (c.get("env_view")
                                              .mechanism_map.get(
                                                  "mechanism", "")),
                                "intervention": (c.get("env_view")
                                                 .mechanism_map.get(
                                                     "intervention", "")),
                                "predicted_effect": (
                                    c.get("env_view").mechanism_map.get(
                                        "expected_effect", "")),
                                "testable_prediction": (
                                    c.get("env_view").mechanism_map.get(
                                        "falsification_test", "")),
                                "novel_design_variable": "",
                                "known_failure_modes": [],
                                "constraint_set": {}}))
                    if _batch_pending:
                        from .independent_attack import (
                            independent_attack_batch,
                            POST_RANK_ATTACK_PURPOSE as _BATCH_PURPOSE)
                        # R9 P0 item 4 (owner round 2026-11-13): the
                        # 1.0.0 defect — ALL distinct generator providers
                        # were collected but only _gens[0] reached the
                        # batch, so candidates produced by other
                        # generators inherited the wrong identity. v2
                        # receives the FULL generator set (the attacker
                        # is excluded from every one of them) and EACH
                        # candidate carries its OWN generator provenance
                        # (its independence is computed per candidate).
                        _gen_of = {}
                        for _c, _mc in _batch_pending:
                            _gp = (((_c.get("mechanism_space_candidate")
                                     or {}).get("derivation_trace") or {})
                                   .get("llm_provider")
                                   or _c.get("exploration_provider"))
                            _gen_of[str(_mc.get("candidate_id")
                                        or _c["candidate_id"])] = _gp
                        _mc_by_id = {
                            str(_mc.get("candidate_id")
                                or _c["candidate_id"]): _mc
                            for _c, _mc in _batch_pending}
                        for _cid, _gp in _gen_of.items():
                            if _gp and _cid in _mc_by_id:
                                _mc_by_id[_cid]["generator_provider"] = _gp
                        _gens = sorted({g for g in _gen_of.values() if g})
                        _t0b = _ptime.perf_counter()
                        _batch = independent_attack_batch(
                            [_mc for _c, _mc in _batch_pending],
                            self.problem, self.env.evidence or [],
                            _gens[0] if _gens else None,
                            attack_purpose=_BATCH_PURPOSE,
                            generator_providers=_gens)
                        for _c, _mc in _batch_pending:
                            _rec = (_batch.get("records") or {}).get(
                                str(_c["candidate_id"]))
                            if _rec is None:
                                continue
                            self._persist(
                                f"INDEPENDENT_ATTACK_{_c['key']}.json",
                                _rec)
                        _pra["phase_s"]["BATCH_INDEPENDENT_ATTACK"] = {
                            "wall_s": round(_ptime.perf_counter()
                                            - _t0b, 3),
                            "n_candidates": len(_batch_pending),
                            "n_unparsed": len(_batch.get("unparsed")
                                              or []),
                            "transport": (_batch.get("transport")
                                          or {}).get("attacker_provider")}
                except Exception as _bexc:  # noqa: BLE001 — the batch
                    # transport failure is NOT a kill path: the loop
                    # below falls back to the per-candidate calls
                    # (typed, never silent — the note rides the record)
                    print(f"[gauntlet] batch attack unavailable "
                          f"({_bexc}); per-candidate fallback",
                          file=sys.stderr)
            # R526 Q-B (behavior-neutral phase spans): gauntlet phase
            # entry, durably recorded on the proven model_routing ledger
            # channel (run-dir sidecars are demonstrably absent
            # branch-wide even on runs with proven post-rank work).
            # Pure telemetry appends; never raise, never branch logic.
            from .model_routing import record_phase_span as _rps
            _rps(session_id=self.session_id, run_id=self.run_id,
                 engine_stage="POST_RANK_GAUNTLET", phase="GAUNTLET",
                 event="enter", scope="top")
            for c in pool:
                key = c["key"]
                _ct0 = _ptime.perf_counter()
                _crow: Dict[str, Any] = {
                    "key": key,
                    "candidate_id": c.get("candidate_id"),
                    "origin": c.get("origin"),
                    "phase_s": {},
                    "outcome": None}
                # R526 Q-B: per-candidate gauntlet entry (candidate
                # identity preserved durably; the exit rides
                # _crow_finish below so every path is covered).
                _rps(session_id=self.session_id, run_id=self.run_id,
                     engine_stage="POST_RANK_GAUNTLET", phase="GAUNTLET",
                     event="candidate_enter", scope="child",
                     candidate_id=c.get("candidate_id"),
                     candidate_key=key)

                def _crow_finish(_outcome: str) -> None:
                    _crow["outcome"] = _outcome
                    _crow["wall_s"] = _ptime.perf_counter() - _ct0
                    _pra["candidates"].append(_crow)
                    # R526 Q-B: per-candidate gauntlet exit (same
                    # identity as the entry above; wall reuses the
                    # _crow measurement, never redefined).
                    _rps(session_id=self.session_id,
                         run_id=self.run_id,
                         engine_stage="POST_RANK_GAUNTLET",
                         phase="GAUNTLET", event="candidate_exit",
                         scope="child",
                         candidate_id=_crow.get("candidate_id"),
                         candidate_key=_crow.get("key"),
                         wall_s=round(_crow["wall_s"], 6),
                         detail={"outcome": _outcome})
                # R401 resume-robustness (the R399 W2.5 class): a
                # candidate whose terminal KILL record was already
                # persisted in a previous (interrupted) execution of
                # this run stays killed — the record on disk is the
                # authority (Art. X); the expensive per-candidate
                # collision/spec/attack work is never re-burned for a
                # candidate whose outcome is already recorded.
                _kill_file = self.out / f"PACKAGE_FAILED_{key}.json"
                if _kill_file.exists():
                    try:
                        _kill = json.loads(_kill_file.read_text(encoding="utf-8"))
                    except Exception:  # noqa: BLE001 — malformed record
                        _kill = {"stage": "UNKNOWN",
                                 "reason": "kill record unreadable"}
                    evaluated.append({
                        "candidate_id": c["candidate_id"], "key": key,
                        "killed": True, "attack": {"overall": "KILLED"},
                        "resumed_kill": True,
                        "kill_stage": _kill.get("stage"),
                        "kill_reason": (_kill.get("reason") or
                                        "")[:200]})
                    _crow_finish("RESUMED_KILL")
                    continue
                if key.startswith("mech-"):
                    screen = c.get("cheap_screen")
                    if screen is None:
                        # defensive: the screening block always sets it;
                        # a missing screen is an implementation defect
                        # and is recorded, never passed silently
                        screen = {"state": "ADVANCE",
                                  "reasons": ["SCREEN_MISSING_DEFECT"],
                                  "cheap_score": 0, "checks": {},
                                  "cheap_screen_version":
                                      "cheap_screen/1.0.0"}
                        c["cheap_screen"] = screen
                    if screen["state"] == "SCREENED_OUT" or \
                            self._persisted_skip(key):
                        # R544: the killed row carries its OWN mechanism
                        # + kill condition (from the recorded structured
                        # candidate already in memory) — the competing
                        # set must expose every investigated candidate's
                        # mechanism and what would kill it, including
                        # kills that never built a spec.
                        _msc = c.get("mechanism_space_candidate") or {}
                        evaluated.append({
                            "candidate_id": c["candidate_id"],
                            "key": key, "killed": True,
                            "cheap_screen": screen,
                            "killed_by": "CHEAP_SCREEN",
                            "mechanism": str(_msc.get("mechanism") or ""),
                            "intervention": str(
                                _msc.get("intervention") or ""),
                            "falsification_test": str(
                                _msc.get("testable_prediction") or ""),
                            "kill_basis": list(
                                screen.get("reasons") or [])})
                        _crow_finish("CHEAP_SCREEN_KILL")
                        continue
                _pt = _ptime.perf_counter()
                s = c["spec"] or build_invention_spec(c["env_view"],
                                                      run_ctx)
                _crow["phase_s"]["SPEC"] = _ptime.perf_counter() - _pt
                if c["spec"] is None:
                    if key.startswith("grid-"):
                        # E16-F honesty marker: this candidate came from
                        # the exploration grid AFTER the discovery loop
                        # rejected the naive candidate; discovery-level
                        # verification did NOT run for it
                        s = dict(s, _exploration_candidate={
                            "marker": "EXPLORATION_GRID_CANDIDATE",
                            "discovery_verification":
                                "NOT_PERFORMED_FOR_THIS_CANDIDATE",
                            "consequence": ("the E16-H release gate holds "
                                            "this dossier for human "
                                            "engineering review; a "
                                            "discovery-loop re-run is "
                                            "required before automatic "
                                            "release"),
                            "angle": c.get("origin")})
                    if key.startswith("mech-"):
                        # R401 honesty marker: this candidate WAS
                        # discovery-verified at the mechanism level (the
                        # MECHANISM_SPACE stage ran the relation
                        # adjudication for it); the release gate holds
                        # it for human review unless the support state
                        # is affirmatively SUPPORTED (PARTIALLY_SUPPORTED
                        # / CONTESTED / NOT_ENOUGH_EVIDENCE are honest
                        # non-affirmative states — never converted)
                        ms_cand = c.get("mechanism_space_candidate") or {}
                        support = (ms_cand.get("mechanism_support") or {})
                        s = dict(s, _mechanism_space_candidate={
                            "marker": "MECHANISM_SPACE_CANDIDATE",
                            "transformation_operator":
                                ms_cand.get("transformation_operator"),
                            "mechanism_support_state": support.get(
                                "mechanism_support_state"),
                            "support_counts": support.get("counts"),
                            "contradictions_visible": support.get(
                                "contradictions_visible"),
                            "consequence": ("the E16-H release gate holds "
                                            "this dossier for human review "
                                            "unless mechanism-level "
                                            "evidence support is "
                                            "SUPPORTED; contradictions "
                                            "and partial support are "
                                            "never converted "
                                            "(R401 Phase 4)")})
                    self._persist(f"INVENTION_SPECIFICATION_{key}.json", s)
                _pt = _ptime.perf_counter()
                eng1 = build_engineering_spec(s, c["env_view"], run_ctx)
                _crow["phase_s"]["ENGINEERING"] = (
                    _ptime.perf_counter() - _pt)
                # R396 Phase D + R397 Phase 2: the physics gate —
                # plausibility bounds (before expensive simulation), the
                # failure-mode contract, and the BASELINE comparison with
                # the exact directive vocabulary. The verdicts are
                # LIFECYCLE-AFFECTING (R397: "do not make any of these
                # merely report fields"):
                #   PLAUSIBILITY_BOUND_VIOLATED -> the candidate is killed
                #     at the physics gate BEFORE the attack/dossier
                #     compute (no gauntlet run on a physically impossible
                #     basis);
                #   DOES_NOT_BEAT_BASELINE -> the candidate can NOT be
                #     the released survivor (the design-learning mutation
                #     is recorded as the next candidate);
                #   MECHANISM_NOT_SIMULATABLE -> proceeds with the honest
                #     refusal (the release must disclose it).
                try:
                    from .physics_gate import evaluate_candidate_physics
                    _pt = _ptime.perf_counter()
                    eng1["physics_evaluation"] = evaluate_candidate_physics(
                        s, eng1, run_ctx)
                    _crow["phase_s"]["PHYSICS_GATE"] = (
                        _ptime.perf_counter() - _pt)
                except Exception as exc:  # noqa: BLE001 — disclosed
                    eng1["physics_evaluation"] = {
                        "gate_version": "physics_gate/1.0.0",
                        "error": f"{type(exc).__name__}: {exc}"[:300]}
                physics_lifecycle = _physics_lifecycle(
                    eng1.get("physics_evaluation") or {})
                if physics_lifecycle == "PLAUSIBILITY_BOUND_VIOLATED":
                    self._persist(f"PACKAGE_FAILED_{key}.json", {
                        "stage": "PHYSICS",
                        "reason": ("R397 Phase 2 physics kill: the "
                                   "candidate's input envelope violates "
                                   "a deterministic physical bound "
                                   "(killed BEFORE expensive simulation "
                                   "and BEFORE the engineering attack)"),
                        "candidate_id": c["candidate_id"],
                        "physics_lifecycle": physics_lifecycle,
                        "violations": ((eng1.get("physics_evaluation")
                                        .get("plausibility_gate") or {})
                                       .get("violations", [])[:5])})
                    evaluated.append({
                        "candidate_id": c["candidate_id"], "key": key,
                        "killed": True,
                        "physics_lifecycle": physics_lifecycle,
                        "physics_kill": True})
                    _crow_finish("PHYSICS_KILL")
                    continue

                if key == "primary":
                    # the primary artifact is always on disk, even if the
                    # attack, selection or the quality gate later rejects
                    # it (Art. V: the run directory is the record)
                    self._persist("ENGINEERING_SPECIFICATION.json", eng1)
                _pt = _ptime.perf_counter()
                attack1 = attack_engineering(s, eng1, c["env_view"])
                _crow["phase_s"]["ENGINEERING_ATTACK"] = (
                    _ptime.perf_counter() - _pt)
                self._persist(f"ENGINEERING_ATTACK_{key}.json", attack1)
                if attack1["overall"] == "KILLED":
                    # E15-F: a killed candidate gets NO dossier
                    self._persist(f"PACKAGE_FAILED_{key}.json", {
                        "stage": "ENGINEERING_ATTACK",
                        "reason": "E15-F attack KILLED the candidate",
                        "candidate_id": c["candidate_id"],
                        "kill_basis": [i["basis"] for i in attack1["items"]
                                       if i["verdict"] == "KILL"]})
                    evaluated.append({
                        "candidate_id": c["candidate_id"],
                        "key": key, "attack": attack1, "killed": True})
                    _crow_finish("ENGINEERING_ATTACK_KILL")
                    continue
                # ---- R401 Phase 6: the INDEPENDENT adversarial attack ---
                # The generator's reasoning context never attacks its own
                # candidate: the independent attacker runs on a different
                # provider when one is credentialed (SEPARATE_PROVIDER,
                # recorded) or in a strictly separate adversarial
                # conversation (SEPARATE_CONTEXT, disclosed). It seeks the
                # six directive failure classes. ATTACK_INCOMPLETE never
                # kills (Art. XXIX: an attack that did not run is not a
                # mechanism failure) — the marker travels with the
                # candidate.
                _pt = _ptime.perf_counter()
                indep_attack = None
                if key.startswith("mech-") or key.startswith("grid-"):
                    # R401 resume-robustness: a persisted independent
                    # attack record is REUSED (never re-burned) — the
                    # LLM-throttled step keeps cross-window progress
                    _indep_file = (self.out /
                                   f"INDEPENDENT_ATTACK_{key}.json")
                    if _indep_file.exists():
                        try:
                            indep_attack = json.loads(
                                _indep_file.read_text(encoding="utf-8"))
                        except Exception:  # noqa: BLE001 — corrupt record
                            indep_attack = None
                    if indep_attack is None:
                        try:
                            from .independent_attack import \
                                independent_attack, \
                                POST_RANK_ATTACK_PURPOSE
                            generator_provider = (
                                ((c.get("mechanism_space_candidate")
                                  or {}).get("derivation_trace")
                                 or {}).get("llm_provider")
                                or c.get("exploration_provider")
                                or None)
                            ms_cand = (c.get(
                                "mechanism_space_candidate") or {})
                            indep_attack = independent_attack(
                                ms_cand if ms_cand else {
                                    "candidate_id": c["candidate_id"],
                                    "mechanism": (
                                        c.get("env_view")
                                        .mechanism_map.get(
                                            "mechanism", "")),
                                    "intervention": (
                                        c.get("env_view")
                                        .mechanism_map.get(
                                            "intervention", "")),
                                    "predicted_effect": (
                                        c.get("env_view")
                                        .mechanism_map.get(
                                            "expected_effect", "")),
                                    "testable_prediction": (
                                        c.get("env_view")
                                        .mechanism_map.get(
                                            "falsification_test", "")),
                                    "novel_design_variable": "",
                                    "known_failure_modes": [],
                                    "constraint_set": {}},
                                self.problem,
                                self.env.evidence or [],
                                generator_provider,
                                # R525: the post-rank gauntlet routes the
                                # canonical attacker under its dedicated
                                # purpose (central retirement scopes zai
                                # for this purpose only; linear,
                                # evolution, and improve-child consumers
                                # keep the default purpose).
                                attack_purpose=POST_RANK_ATTACK_PURPOSE)
                            self._persist(
                                f"INDEPENDENT_ATTACK_{key}.json",
                                indep_attack)
                        except Exception as exc:  # noqa: BLE001 — rec
                            from .independent_attack import (
                                ATTACK_VERSION as _IAV)
                            indep_attack = {
                                "attack_version": _IAV,
                                "candidate_id": c["candidate_id"],
                                "state": "ATTACK_INCOMPLETE",
                                "overall": "ATTACK_INCOMPLETE",
                                "error": (f"{type(exc).__name__}: "
                                          f"{exc}")[:300]}
                            self._persist(
                                f"INDEPENDENT_ATTACK_{key}.json",
                                indep_attack)
                # R417 attacker-calibration gate (Art. L): the
                # instrument is measured NOT_CALIBRATED (FPR 1.0 on
                # the sealed KNOWN_GOOD cohort) — its KILL is
                # reclassified at consumption to ESCALATED_OBJECTION
                # (objection + basis preserved verbatim; the
                # deterministic gates are unchanged). The RAW record
                # is persisted unmodified above; the gate runs on the
                # in-memory copy the gauntlet consumes.
                if indep_attack:
                    from .attacker_calibration import \
                        apply_at_consumption
                    indep_attack = apply_at_consumption(indep_attack)
                if indep_attack and indep_attack.get("overall") == "KILLED":
                    self._persist(f"PACKAGE_FAILED_{key}.json", {
                        "stage": "INDEPENDENT_ATTACK",
                        "reason": ("R401 Phase 6: the independent attacker "
                                   "produced a validated KILL (a specific "
                                   "concrete failure basis cited)"),
                        "candidate_id": c["candidate_id"],
                        "independence_mode": indep_attack.get(
                            "independence_mode"),
                        "kill_basis": indep_attack.get("kill_basis")})
                    evaluated.append({
                        "candidate_id": c["candidate_id"],
                        "key": key, "attack": attack1,
                        "independent_attack": indep_attack,
                        "killed": True})
                    _crow["phase_s"]["INDEPENDENT_ATTACK"] = (
                        _ptime.perf_counter() - _pt)
                    _crow_finish("INDEPENDENT_ATTACK_KILL")
                    continue
                if indep_attack and indep_attack.get("attack_outcome") \
                        == "ESCALATED_OBJECTION":
                    # the measured-unselective attacker's kill: the
                    # candidate is NOT killed by this attack alone; the
                    # preserved objections travel on the record for
                    # every downstream consumer (quality evaluation,
                    # selection, the product surface)
                    self._persist(
                        f"INDEPENDENT_ATTACK_ESCALATED_{key}.json",
                        {"stage": "INDEPENDENT_ATTACK",
                         "candidate_id": c["candidate_id"],
                         "escalation": indep_attack.get("escalation"),
                         "preserved_objections":
                             indep_attack.get("preserved_objections")})
                _crow["phase_s"]["INDEPENDENT_ATTACK"] = (
                    _ptime.perf_counter() - _pt)
                eng_final, repaired = eng1, False
                _pt = _ptime.perf_counter()
                if attack1["counts"].get("REPAIR", 0) > 0:
                    eng2 = repair_engineering(s, eng1, attack1)
                    if (eng2.get("repair_ledger") or {}).get(
                            "artifact_mutated"):
                        self._persist(
                            f"ENGINEERING_SPECIFICATION_V1_{key}.json", eng1)
                        eng_final, repaired = eng2, True
                _crow["phase_s"]["REPAIR"] = _ptime.perf_counter() - _pt
                # candidate-level dossier quality (pre-selection screen —
                # R440 note: this is the CANDIDATE gate, distinct from the
                # package boundary gates now owned by the compiler + the
                # independent package quality gate)
                from .dossier_quality import evaluate_dossier_quality
                _pt = _ptime.perf_counter()
                quality = evaluate_dossier_quality(s, eng_final)
                _crow["phase_s"]["QUALITY"] = (
                    _ptime.perf_counter() - _pt)
                if quality["verdict"] == "FAIL":
                    # Coder 2 register #1: the rejected candidate carries
                    # its EXACT deficient areas in the run record — the
                    # gate's strictness must be auditable, not a count
                    self._persist(f"QUALITY_REJECTION_{key}.json", {
                        "candidate_id": c["candidate_id"],
                        "verdict": quality["verdict"],
                        "deficient_areas": quality["deficient_areas"],
                        "dimensions": [
                            {"dimension": d["dimension"],
                             "verdict": d["verdict"],
                             "measured": d["measured"]}
                            for d in quality["dimensions"]]})
                evaluated.append({
                    "candidate_id": c["candidate_id"], "key": key,
                    "spec": s, "eng": eng_final, "env_view": c["env_view"],
                    "attack": attack1,
                    "independent_attack": indep_attack,
                    "quality": quality,
                    "repaired": repaired, "origin": c["origin"],
                    "killed": False,
                    "physics_lifecycle": physics_lifecycle,
                    "span_underived": bool(c.get("span_underived"))})
                _crow_finish("SURVIVED_GAUNTLET")

            _pra_stop("GAUNTLET")
            # R526 Q-B: gauntlet phase exit (pairs with the entry at
            # loop start; wall reuses the _pra measurement; scope=top
            # marks the whole-phase wall — B2 reconciliation uses only
            # top-scope walls).
            _rps(session_id=self.session_id, run_id=self.run_id,
                 engine_stage="POST_RANK_GAUNTLET", phase="GAUNTLET",
                 event="exit", scope="top",
                 wall_s=round(_pra["phase_s"].get("GAUNTLET", 0.0), 6),
                 detail={"n_evaluated": len(evaluated)})
            _cctx.set_stage("POST_RANK")

            # ---------- R481 P0-1: the IMPROVE stage (kill point) ------
            # The loop-closure stage executes HERE — the only point
            # where the gauntlet's kill evidence exists. Dead candidates
            # are mutated FROM THEIR RECORDED KILL BASIS; the children
            # re-run the SAME gates (inside the stage, the same
            # functions); admitted children join `evaluated` and
            # compete at selection with fresh scores (nothing
            # inherited). Typed outcomes: CHILDREN_ADMITTED /
            # NO_CHILD_ADMITTED / NO_KILL_EVIDENCE /
            # IMPROVEMENT_BLOCKED_TRANSPORT / DISABLED_BY_OPERATOR.
            _improve_done = improve_kill_point_resume_state(
                self.out)[0]
            if _improve_done:
                # resume: the stage already executed this run — the
                # record on disk is the authority (Art. X); the
                # children re-derive from env.mechanism_space (the
                # front door) under the normal pool discipline
                self._persist("IMPROVE_LEDGER.json", {
                    "stage": "IMPROVE", "status": "RESUMED_ALREADY_DONE",
                    "note": ("stage_IMPROVE.json holds an executed "
                             "outcome; the mutation spend is never "
                             "re-burned (R401 resume discipline)")})
            else:
                pool_by_key = {c["key"]: c for c in pool}
                dead = []
                for e in evaluated:
                    if e.get("killed"):
                        _kill_file = self.out / (
                            f"PACKAGE_FAILED_{e['key']}.json")
                        _basis, _kclass = [], (e.get("kill_stage")
                                               or "RECORDED_KILL")
                        if _kill_file.exists():
                            try:
                                _kf = json.loads(_kill_file.read_text(encoding="utf-8"))
                                _kclass = _kf.get("stage") or _kclass
                                _basis = (_kf.get("kill_basis")
                                          or [_kf.get("reason", "")])
                            except Exception:  # noqa: BLE001
                                _basis = ["kill record unreadable"]
                        if e.get("killed_by") == "CHEAP_SCREEN":
                            _kclass = "CHEAP_SCREEN"
                            _basis = [(e.get("cheap_screen") or {})
                                      .get("reasons", [])]
                        parent = pool_by_key.get(e.get("key")) or {}
                        p_ms = parent.get("mechanism_space_candidate") \
                            or {}
                        _mm = getattr(parent.get("env_view"),
                                      "mechanism_map", None) or {}
                        dead.append({
                            "candidate_id": e.get("candidate_id"),
                            "key": e.get("key"),
                            "kill_class": _kclass,
                            "kill_basis": _basis,
                            "parent_fields": {
                                "mechanism": p_ms.get("mechanism")
                                or _mm.get("mechanism", ""),
                                "intervention": p_ms.get("intervention")
                                or _mm.get("intervention", ""),
                                "expected_effect": p_ms.get(
                                    "predicted_effect",
                                    p_ms.get("expected_effect", ""))
                                or _mm.get("expected_effect", ""),
                                "falsification_test": p_ms.get(
                                    "testable_prediction", "")
                                or _mm.get("falsification_test", "")},
                            "mechanism_space_candidate": p_ms})
                    elif (e.get("quality") or {}).get("verdict") == "FAIL":
                        parent = pool_by_key.get(e.get("key")) or {}
                        p_ms = parent.get("mechanism_space_candidate") \
                            or {}
                        _mm = getattr(parent.get("env_view"),
                                      "mechanism_map", None) or {}
                        dead.append({
                            "candidate_id": e.get("candidate_id"),
                            "key": e.get("key"),
                            "kill_class": "DOSSIER_QUALITY",
                            "kill_basis": (e.get("quality") or {})
                            .get("deficient_areas", [])[:10],
                            "parent_fields": {
                                "mechanism": p_ms.get("mechanism")
                                or _mm.get("mechanism", ""),
                                "intervention": p_ms.get("intervention")
                                or _mm.get("intervention", ""),
                                "expected_effect": p_ms.get(
                                    "predicted_effect",
                                    p_ms.get("expected_effect", ""))
                                or _mm.get("expected_effect", ""),
                                "falsification_test": p_ms.get(
                                    "testable_prediction", "")
                                or _mm.get("falsification_test", "")},
                            "mechanism_space_candidate": p_ms})
                # R483: THE LAYER JOIN — the run's PRIMARY candidate dies
                # in the SAME gauntlet (the ATTACK layer's typed verdict
                # on the invention itself), and its death is kill
                # evidence exactly like a pool candidate's. The measured
                # defect class (the union run at 2026-09-16T21:31, run
                # dir ..._separators_a_594319): the candidate DIED
                # (attack_results.overall == "KILLED", 4 dimensions) and
                # the IMPROVE stage 30 seconds later answered
                # NO_KILL_EVIDENCE children [] — the two records
                # contradicted each other because the harvest below
                # scanned only the mechanism-space pool's `evaluated`
                # entries. The audit's score-forcing event
                # (CHILDREN_ADMITTED / NO_CHILD_ADMITTED) reads children
                # from ANY gauntlet death. Art. XXXVII unaffected: the
                # kill evidence here is the machine's own recorded
                # verdict (never fabricated — the join only feeds what
                # the gauntlet already recorded).
                _prim_attack = (getattr(self.env, "attack_results", None)
                                or {})
                if str(_prim_attack.get("overall", "")).upper().startswith(
                        "KILL") and not any(
                            d.get("key") == "primary" for d in dead):
                    _prim_mm = (getattr(self.env, "mechanism_map", None)
                                or {})
                    _prim_raw = (_prim_mm.get("raw_candidate") or {})
                    _killed_dims = [
                        {"dimension": _k, "verdict": _v}
                        for _k, _v in (_prim_attack.get("attacks")
                                       or {}).items()
                        if str(_v).upper().startswith("KILL")]
                    dead.append({
                        "candidate_id": (_prim_raw.get("candidate_id")
                                         or getattr(self.env,
                                                    "candidate_id", None)
                                         or f"primary:{self.run_id}"),
                        "key": "primary",
                        "kill_class": "ATTACK_GAUNTLET",
                        "kill_basis": (_killed_dims
                                       or [{"dimension": "attack",
                                            "verdict": str(
                                                _prim_attack.get(
                                                    "overall"))}]),
                        "parent_fields": {
                            "mechanism": _prim_mm.get("mechanism", ""),
                            "intervention": _prim_mm.get("intervention",
                                                         ""),
                            "expected_effect": _prim_mm.get(
                                "expected_effect", ""),
                            "falsification_test": _prim_mm.get(
                                "falsification_test", "")},
                        # the child's EVIDENCE basis (the span the
                        # primary candidate verified under) travels on
                        # the dead entry — build_child_ms_candidate's
                        # inheritance contract (R483 wiring fix)
                        "mechanism_space_candidate": {
                            "mechanism_source_span": _prim_raw.get(
                                "mechanism_source_span", ""),
                            "evidence_bundle": _prim_raw.get(
                                "evidence_bundle")},
                    })
                _improve_payload = {
                    "dead": dead,
                    "problem_text": json.dumps(self.problem,
                                               ensure_ascii=False,
                                               default=str)[:1500],
                    "problem": self.problem,
                    "env": self.env,
                    "env_builder": _env_with_candidate,
                    "persist": self._persist,
                    "run_ctx": {"run_id": self.run_id,
                                "problem_id": self.problem_id,
                                "out_dir": str(self.out)},
                    "generation": 1,
                    "max_children": int(os.environ.get(
                        "ENGINE_IMPROVE_MAX_CHILDREN", "3"))}
                _cctx.set_stage("POST_RANK_IMPROVE")
                _pra_start("KILL_IMPROVE")
                # R526 Q-B: kill-point improve phase entry (per-target
                # lines live in improve_stage.run_improve with parent
                # identity; this line bounds the whole phase).
                _rps(session_id=self.session_id, run_id=self.run_id,
                     engine_stage="POST_RANK_IMPROVE",
                     phase="KILL_IMPROVE", event="enter", scope="top",
                     detail={"n_dead_targets": len(dead)})
                _imp_children = 0
                try:
                    from .adapters import ADAPTERS as _AD
                    _imp_entry = self.env.run_stage(
                        "IMPROVE",
                        _AD["IMPROVE"].capability_id,
                        _AD["IMPROVE"].module_path,
                        _AD["IMPROVE"].canonical_fn,
                        _AD["IMPROVE"].execute, self.env,
                        {"run_id": self.run_id,
                         "problem_id": self.problem_id,
                         "out_dir": str(self.out),
                         "improve_payload": _improve_payload})
                    self._persist("stage_IMPROVE.json",
                                  _imp_entry.get("result_meta", {}))
                    self._persist_envelope("IMPROVE")
                    for _ch in (_imp_entry.get("result_meta") or {}) \
                            .get("children", []) or []:
                        evaluated.append(_ch)
                        _imp_children += 1
                except StageFailure as _sf:
                    # the stage failed explicitly — recorded by run_stage,
                    # the pipeline proceeds with the dead staying dead
                    # (an engine defect never kills research, Art. V)
                    self._persist("stage_IMPROVE_FAILURE.json",
                                  {"stage": "IMPROVE",
                                   "error": _sf.error})
                _pra_stop("KILL_IMPROVE")
                _pra["mutations"]["kill_point_children_admitted"] = (
                    _imp_children)
                # R526 Q-B: kill-point improve phase exit.
                _rps(session_id=self.session_id, run_id=self.run_id,
                     engine_stage="POST_RANK_IMPROVE",
                     phase="KILL_IMPROVE", event="exit", scope="top",
                     wall_s=round(
                         _pra["phase_s"].get("KILL_IMPROVE", 0.0), 6),
                     detail={"children_admitted": _imp_children})
                _cctx.set_stage("POST_RANK")

            # ---------- E15-H: select the strongest survivor ---------------
            _cctx.set_stage("POST_RANK_SELECTION")
            _pra_start("SELECTION")
            selection = select_survivors(evaluated)
            selection["rejection_details"] = {
                e["candidate_id"]: {
                    "quality_verdict": (e.get("quality") or {}).get("verdict"),
                    "deficient_areas": (e.get("quality") or {})
                    .get("deficient_areas", [])[:10]}
                for e in evaluated if not e.get("killed")}
            # R541: the authoritative ranked survivor records — the
            # engine's OWN recorded selection/admission result (the
            # `evaluated` gauntlet rows). The ranked result set module
            # PROJECTS this record; it never re-derives admission (no
            # second authority, Art. X). Each admissible row carries the
            # candidate's pool key, so the per-candidate spec trio and
            # package bind to the candidate, not to the selected #1.
            _ranked_rows = [r for r in selection.get("ranked", [])
                            if isinstance(r, dict)]
            # R542: EVERY investigated row keeps its pool key + origin —
            # killed/excluded rows are part of the recorded competing
            # set and must not project as an unkeyed/"primary" fallback
            _eval_by_cid = {e.get("candidate_id"): e
                            for e in evaluated}
            for _r in _ranked_rows:
                _cid = _r.get("candidate_id")
                _ev = _eval_by_cid.get(_cid) or {}
                _r["key"] = _ev.get("key")
                _r["origin"] = _ev.get("origin")
                # R544: every investigated row carries its OWN mechanism
                # + intervention + kill condition (what would kill it),
                # resolved from the evaluated row's recorded sources —
                # the spec's mechanism block when the candidate reached
                # spec, else the stamped cheap-screen-kill fields. The
                # competing set must expose every investigated
                # candidate's reasoning path, including kills that never
                # built a spec (Art. X: the record carries it; the
                # verifier and the projection never re-derive it).
                _ev_spec = _ev.get("spec") if isinstance(
                    _ev.get("spec"), dict) else {}
                _ev_mech = _ev_spec.get("mechanism") or {}
                if isinstance(_ev_mech, dict) and "value" in _ev_mech:
                    _ev_mech = _ev_mech.get("value") or {}
                if not isinstance(_ev_mech, dict):
                    _ev_mech = {}
                if not _r.get("mechanism"):
                    _r["mechanism"] = str(
                        _ev_mech.get("mechanism")
                        or _ev.get("mechanism") or "")
                if not _r.get("intervention"):
                    _r["intervention"] = str(
                        _ev_mech.get("intervention")
                        or _ev.get("intervention") or "")
                if not _r.get("falsification_test"):
                    _r["falsification_test"] = str(
                        _ev_mech.get("falsification_test")
                        or _ev.get("falsification_test") or "")
                if not _r.get("kill_basis") and _ev.get("kill_basis"):
                    _r["kill_basis"] = list(_ev.get("kill_basis") or [])
                if not _r.get("kill_basis") and _ev.get("kill_reason"):
                    _r["kill_basis"] = [str(_ev.get("kill_reason"))]
                # R542: the disposition vocabulary is RESOLVED in all
                # three recorded outcomes — KILLED (the challenge killed
                # it), EXCLUDED (a deterministic gate resolved against
                # it: quality FAIL, span underived, or physics-ineligible
                # — a recorded exclusion, never an unresolved attack),
                # SURVIVED. UNRESOLVED is reserved for a row the gates
                # never resolved (quality never recorded) — an honest
                # missing verdict that can NEVER be surfaced as a
                # finished survivor (Art. XXV/XXIX).
                _r["disposition"] = (
                    "KILLED" if _r.get("killed")
                    else "EXCLUDED" if (
                        _r.get("quality_verdict") == "FAIL"
                        or _r.get("span_underived")
                        or _r.get("physics_lifecycle")
                        in ("DOES_NOT_BEAT_BASELINE",
                            "PLAUSIBILITY_BOUND_VIOLATED"))
                    else "UNRESOLVED"
                    if _r.get("quality_verdict") in (None, "")
                    else "SURVIVED")
                # R542: the two recorded fields are EQUIVALENT BY
                # CONSTRUCTION — admissible ⇔ a recorded SURVIVED
                # disposition (never an independently-computed flag
                # that could disagree with the stamped outcome)
                _r["ranked_admissible"] = (
                    _r.get("disposition") == "SURVIVED")
            selection["ranked_candidate_keys"] = [
                {"rank": _i, "candidate_id": _r.get("candidate_id"),
                 "key": _r.get("key"),
                 "disposition": _r.get("disposition"),
                 "ranked_admissible": _r.get("ranked_admissible")}
                for _i, _r in enumerate(_ranked_rows, start=1)]
            self._persist("SURVIVOR_SELECTION.json", selection)
            _pra_stop("SELECTION")
            _pra["pool"]["selected"] = selection.get("selected")
            _pra["pool"]["ranked_n"] = len(selection.get("ranked", []))
            _cctx.set_stage("POST_RANK")
            _pra_persist()
            if not selection.get("selected"):
                self.package_failure = (
                    "E15-H selection: no viable survivor (all candidates "
                    f"killed or quality-rejected; ranked={len(selection.get('ranked', []))})")
                self._persist("PACKAGE_FAILED.json", {
                    "stage": "SURVIVOR_SELECTION",
                    "reason": self.package_failure,
                    "selection": {k: v for k, v in selection.items()
                                  if k != "ranked"}})
                return
            chosen = next(e for e in evaluated
                          if e["candidate_id"] == selection["selected"]
                          and not e.get("killed"))
            # R540: persist the canonical spec trio for EVERY admissible
            # ranked survivor (not just the selected #1), suffixed by the
            # candidate's pool key, so the ranked result set can carry a
            # complete per-candidate record + package. The selected
            # candidate's UN-suffixed canonical files remain the
            # package-compiler authority (R440.2 unchanged); these
            # per-candidate files are additive provenance, never a
            # second authority.
            for e in evaluated:
                _k = e.get("key")
                if _k == "primary" or _k is None:
                    continue
                if e.get("killed"):
                    continue
                _sp = e.get("spec")
                _en = e.get("eng")
                if _sp is None or _en is None:
                    continue
                _ev = e.get("env_view")
                # R542: provenance metadata never CLAIMS admissibility
                # the gates did not record — derived from the entry's
                # own recorded gate outcomes (missing verdict = not
                # admissible), consistent with the stamped rows
                _qv = (e.get("quality") or {}).get("verdict")
                _adm_e = (_qv not in (None, "", "FAIL")
                          and not e.get("span_underived")
                          and e.get("physics_lifecycle")
                          not in ("DOES_NOT_BEAT_BASELINE",
                                  "PLAUSIBILITY_BOUND_VIOLATED"))
                self._persist(
                    f"INVENTION_SPECIFICATION_{_k}.json",
                    dict(_sp, ranked_candidate_key=_k,
                         ranked_candidate_id=e.get("candidate_id"),
                         ranked_admissible=_adm_e))
                self._persist(
                    f"ENGINEERING_SPECIFICATION_{_k}.json",
                    dict(_en, ranked_candidate_key=_k,
                         ranked_candidate_id=e.get("candidate_id"),
                         ranked_admissible=_adm_e))
                self._persist(
                    f"DECISIVE_EXPERIMENT_{_k}.json",
                    dict(select_decisive_experiment(_ev),
                         ranked_candidate_key=_k,
                         ranked_candidate_id=e.get("candidate_id"),
                         ranked_admissible=_adm_e))
            spec_rel = chosen["spec"]
            eng_rel = dict(chosen["eng"], engineering_attack_summary={
                "attack": "ENGINEERING_ATTACK (E15-F)",
                "overall": chosen["attack"]["overall"],
                "counts": chosen["attack"]["counts"],
                "targets": [i["target"] for i in
                            chosen["attack"]["items"]],
                "attack_record": f"ENGINEERING_ATTACK_{chosen['key']}.json",
                "repaired_to_v2": chosen["repaired"],
                "selection_basis": selection.get("selection_basis"),
            })
            if chosen["repaired"]:
                eng_rel["repair_ledger"] = (chosen["eng"]
                                            .get("repair_ledger"))
            self._spec, self._eng = spec_rel, eng_rel
            self._persist("INVENTION_SPECIFICATION.json", spec_rel)
            self._persist("ENGINEERING_SPECIFICATION.json", eng_rel)
            self._persist("DECISIVE_EXPERIMENT.json",
                          select_decisive_experiment(chosen["env_view"]))
            self._chosen_env = chosen["env_view"]

            # ---------- R378: TECHNICAL IMPROVEMENT ENGINE pass ----------
            # CEO 2026-08-31 directive: the loop must become
            #   CANDIDATE -> DIAGNOSE -> CONTROLLED MUTATION ->
            #   RE-EVALUATE -> RE-SCORE -> KEEP OR KILL -> REPEAT
            # The pass runs on the SELECTED SURVIVOR before packaging.
            # A material improvement REPLACES the candidate (the
            # engineering spec + attack + quality re-run for the child —
            # no score is inherited); a no-defensible-improvement
            # verdict KILLS the candidate (CEO rule 9: no buyer package;
            # a higher kill rate is acceptable); transport failure is
            # honest IMPROVEMENT_BLOCKED_TRANSPORT (parent proceeds —
            # infrastructure is not a research verdict, Art. XXV).
            _cctx.set_stage("POST_RANK_IMPROVEMENT")
            _pra_start("IMPROVEMENT_PASS")
            # R526 Q-B: improvement-pass phase entry (single chosen
            # candidate; per-call provider walls ride the ledger;
            # scope=top marks the whole-phase wall — B1/B2
            # reconciliation uses only top-scope walls).
            _rps(session_id=self.session_id, run_id=self.run_id,
                 engine_stage="POST_RANK_IMPROVEMENT",
                 phase="IMPROVEMENT_PASS", event="enter",
                 scope="top",
                 candidate_id=(chosen or {}).get("candidate_id"))
            improvement = self._improvement_pass(chosen, spec_rel, run_ctx)
            _pra_stop("IMPROVEMENT_PASS")
            # R526 Q-B: improvement-pass phase exit.
            _rps(session_id=self.session_id, run_id=self.run_id,
                 engine_stage="POST_RANK_IMPROVEMENT",
                 phase="IMPROVEMENT_PASS", event="exit",
                 scope="top",
                 candidate_id=(chosen or {}).get("candidate_id"),
                 wall_s=round(
                     _pra["phase_s"].get("IMPROVEMENT_PASS", 0.0), 6),
                 detail={"outcome": (improvement or {}).get("outcome")})
            _cctx.set_stage("POST_RANK")
            if improvement is not None:
                if improvement["outcome"] == "IMPROVED":
                    rebuilt = improvement["rebuilt"]
                    spec_rel, eng_rel = (rebuilt["spec"],
                                         rebuilt["eng"])
                    chosen = dict(chosen,
                                  env_view=rebuilt["env_view"],
                                  attack=rebuilt["attack"],
                                  quality=rebuilt["quality"],
                                  repaired=rebuilt["repaired"],
                                  candidate_id=rebuilt["candidate_id"])
                    self._spec, self._eng = spec_rel, eng_rel
                    self._chosen_env = chosen["env_view"]
                    self._persist("INVENTION_SPECIFICATION.json",
                                  spec_rel)
                    self._persist("ENGINEERING_SPECIFICATION.json",
                                  eng_rel)
                    self._persist("DECISIVE_EXPERIMENT.json",
                                  rebuilt["decisive"])
                elif improvement["outcome"].startswith("KILLED_"):
                    self.package_failure = (
                        f"TECHNICAL IMPROVEMENT ENGINE "
                        f"({improvement['outcome']}): "
                        f"{improvement['reason']}")
                    self._persist("PACKAGE_FAILED.json", {
                        "stage": "IMPROVEMENT_PASS",
                        "outcome": improvement["outcome"],
                        "reason": improvement["reason"],
                        "ledger": "IMPROVEMENT_LEDGER.json",
                    })
                    _pra_persist()
                    return

            # ---------- R379: TECHNICAL IMPROVEMENT ENGINE V2 pass -----
            # CEO 2026-08-31 (R379): make the mutation engine about
            # THE TECHNOLOGY, not the wording. The technical pass runs
            # AFTER the epistemic pass (wording first, design second —
            # the technical mutation's spec-text sync is final):
            #   TECHNICAL DIAGNOSIS (limiting variable + direction)
            #   -> TECHNICAL MUTATION (an ACTUAL design variable,
            #      within evidence-declared envelopes)
            #   -> INDEPENDENT TECHNICAL EVALUATION + prior-art recheck
            #   -> KEEP/KILL -> SECOND IMPROVEMENT
            # A TECHNICALLY_IMPROVED child REPLACES the candidate (the
            # engineering spec + attack + quality re-run for the child;
            # nothing inherited). A KILLED_* outcome blocks packaging
            # (CEO rule 9). TECHNICAL_UNQUANTIFIED is an honest
            # measured gap (the 🟡 state), NOT a kill — the parent
            # proceeds with the ledger on disk. Transport failure is
            # BLOCKED_TRANSPORT (Art. XXV: infrastructure is not a
            # research verdict).
            _cctx.set_stage("POST_RANK_TECH_IMPROVEMENT")
            _pra_start("TECHNICAL_IMPROVEMENT_PASS")
            # R526 Q-B: technical-pass phase entry (single chosen
            # candidate; per-call provider walls ride the ledger;
            # scope=top marks the whole-phase wall).
            _rps(session_id=self.session_id, run_id=self.run_id,
                 engine_stage="POST_RANK_TECH_IMPROVEMENT",
                 phase="TECHNICAL_IMPROVEMENT_PASS", event="enter",
                 scope="top",
                 candidate_id=(chosen or {}).get("candidate_id"))
            technical = self._technical_improvement_pass(
                chosen, spec_rel, run_ctx)
            _pra_stop("TECHNICAL_IMPROVEMENT_PASS")
            # R526 Q-B: technical-pass phase exit.
            _rps(session_id=self.session_id, run_id=self.run_id,
                 engine_stage="POST_RANK_TECH_IMPROVEMENT",
                 phase="TECHNICAL_IMPROVEMENT_PASS", event="exit",
                 scope="top",
                 candidate_id=(chosen or {}).get("candidate_id"),
                 wall_s=round(_pra["phase_s"].get(
                     "TECHNICAL_IMPROVEMENT_PASS", 0.0), 6),
                 detail={"outcome": (technical or {}).get("outcome")})
            _cctx.set_stage("POST_RANK")
            if technical is not None:
                if technical["outcome"] == "TECHNICALLY_IMPROVED":
                    rebuilt = technical["rebuilt"]
                    spec_rel, eng_rel = (rebuilt["spec"],
                                         rebuilt["eng"])
                    chosen = dict(chosen,
                                  env_view=rebuilt["env_view"],
                                  attack=rebuilt["attack"],
                                  quality=rebuilt["quality"],
                                  repaired=rebuilt["repaired"],
                                  candidate_id=rebuilt["candidate_id"])
                    self._spec, self._eng = spec_rel, eng_rel
                    self._chosen_env = chosen["env_view"]
                    self._persist("INVENTION_SPECIFICATION.json",
                                  spec_rel)
                    self._persist("ENGINEERING_SPECIFICATION.json",
                                  eng_rel)
                    self._persist("DECISIVE_EXPERIMENT.json",
                                  rebuilt["decisive"])
                elif technical["outcome"].startswith("KILLED_"):
                    self.package_failure = (
                        f"TECHNICAL IMPROVEMENT ENGINE V2 "
                        f"({technical['outcome']}): "
                        f"{technical['reason']}")
                    self._persist("PACKAGE_FAILED.json", {
                        "stage": "TECHNICAL_IMPROVEMENT_PASS",
                        "outcome": technical["outcome"],
                        "reason": technical["reason"],
                        "ledger": "TECHNICAL_IMPROVEMENT_LEDGER.json",
                    })
                    _pra_persist()
                    return

            # ---------- R399 W2.1: SCIENTIFIC REJECTION -> NO DOSSIER -----
            # Directive: "SCIENTIFICALLY REJECTED RUN: Do not generate
            # expensive buyer dossier/PDF/ZIP artifacts." A run whose
            # discovery loop classified the candidate REJECTED (a
            # scientific verdict) stops HERE: everything up to selection
            # and the improvement passes is the epistemic record and is
            # already on disk; the expensive CAD pass, package-number
            # allocation, PDF/ZIP/rendering and quality-gate compute are
            # reserved for runs whose candidate is not scientifically
            # dead. The skip is a RECORDED refusal with the measured
            # basis (never a silent code path, never absence), and the
            # release record still carries the honest non-RELEASED
            # status + reason (Directive 2 below, unchanged).
            # Operational failures (adjudication_blocked / transport)
            # do NOT hit this gate — their state stays resumable and
            # their pipeline already skips earlier (W2.2 gates above).
            _final_status = (self.env.epistemic_state or {}).get(
                "final_status", "")
            if _final_status == "REJECTED":
                self.package_failure = (
                    "R399 W2.1: scientifically rejected run — no buyer "
                    "dossier/PDF/ZIP artifacts generated (the run's "
                    "epistemic record up to selection is complete and "
                    "honest; the expensive packaging compute is reserved "
                    "for non-rejected candidates)")
                self._persist("PACKAGE_SKIPPED_SCIENTIFICALLY_REJECTED.json", {
                    "stage": "PACKAGE_GENERATION",
                    "entry_status": "SKIPPED",
                    "prerequisite": "CANDIDATE_NOT_SCIENTIFICALLY_REJECTED",
                    "skip_reason": self.package_failure,
                    "prerequisite_evidence": {
                        "final_status": _final_status,
                        "selected_candidate": selection.get("selected"),
                        "n_ranked": len(selection.get("ranked", [])),
                        "note": ("the E16-H release gate would hold any "
                                 "grid-candidate dossier for human review "
                                 "at best — a rejected run's dossier has "
                                 "no release path, so the compute buys "
                                 "nothing (R399 audit W2.1)")},
                })
                _pra_persist()
                return

            # ---------- R380: 3D ENGINEERING DESIGN PIPELINE pass -------
            # CEO 2026-08-31 (R380): TECHNICAL STATE -> PARAMETER MAP ->
            # PARAMETRIC 3D MODEL (CadQuery+OCCT) -> STEP/STL/GLB ->
            # GEOMETRY VALIDATION. Runs AFTER the technical pass so the
            # (possibly improved) spec drives the model, and so any
            # model-bound mutation already rebuilt geometry at apply
            # time (T10/K7 gates). NOT_APPLICABLE is the honest verdict
            # for non-geometric inventions — recorded, never forced;
            # it never blocks packaging. A model that FAILS geometry
            # validation is equally honest data: the ledger records it
            # and packaging proceeds WITHOUT a 3D section (a broken
            # model must never be smuggled into a package).
            _cctx.set_stage("POST_RANK_CAD")
            _pra_start("CAD")
            try:
                from .cad_pipeline import (
                    get_parametric_model, run_cad_pass)
                _three_d_dir = str(self.out / "three_d")
                spec_rel, cad_ledger = run_cad_pass(
                    spec_rel, out_dir=_three_d_dir,
                    provider=_os.environ.get(
                        "ENGINE_CAD_PROVIDER") or None,
                    allow_llm=_os.environ.get(
                        "ENGINE_CAD_LLM", "1") != "0")
                self._spec = spec_rel
                self._persist("CAD_PIPELINE_LEDGER.json", cad_ledger)
                _pm = get_parametric_model(spec_rel)
                if _pm is not None:
                    self._persist("PARAMETRIC_MODEL.json", _pm)
                    self._persist("INVENTION_SPECIFICATION.json",
                                  spec_rel)
            except Exception as exc:  # noqa: BLE001 — recorded, never fatal
                self._persist("CAD_PIPELINE_LEDGER.json", {
                    "stage": "CAD_PIPELINE_PASS",
                    "status": "ERROR",
                    "error": f"{type(exc).__name__}: {exc}",
                    "consequence": ("the candidate proceeds without a "
                                    "3D section (honest degradation — "
                                    "an engine defect never kills "
                                    "research)"),
                    "timestamp": utc_now()})
            _pra_stop("CAD")
            _cctx.set_stage("POST_RANK")

            # CEO A1: resolve the package identity through the canonical

            # CEO A1: resolve the package identity through the canonical
            # registry — AFTER survivor selection, so killed candidates
            # burn no number. An explicit self.package_number is a
            # test-only override; production allocation is registry-driven.
            invention_id = (spec_rel.get("invention_id") or {}).get("value")
            if self.package_number is None:
                from .package_registry import allocate
                row = allocate(
                    invention_id, self.run_id,
                    parent_invention_id=run_ctx.get("parent_invention_id"),
                    registry_path=self.package_registry_path)
                pkg_number = row["portfolio_number"]
                run_ctx = dict(run_ctx, package_registry_row=row)
            else:
                pkg_number = self.package_number
            # ------------- R440.2: PACKAGE AFTER FINAL EVOLUTION -------------
            # The buyer package is NO LONGER generated here. The old
            self._persist("PACKAGE_DEFERRED.json", {
                "schema": "R440_PACKAGE_DEFERRED/1.0",
                "run_id": self.run_id,
                "allocated_portfolio_number": pkg_number,
                "invention_id": invention_id,
                "deferred_to": ("CANONICAL_PACKAGE_COMPILER "
                                "(discovery_fabric/engine/package_compiler."
                                "py; the bridge gate invokes it AFTER the "
                                "evolution pipeline settles the final "
                                "invention state — R440.2)"),
                "order_contract": ("DISCOVERY -> CHALLENGE -> DIAGNOSIS -> "
                                   "EVOLUTION -> FINAL INVENTION -> "
                                   "ENGINEERING -> EXPERIMENT -> PACKAGE"),
                "never": ("candidate -> package -> evolution (a package "
                          "may never represent a pre-evolution snapshot "
                          "of the invention)"),
                "recorded_at": utc_now(),
            })
            _pra_stop("POST_RANK")
            _pra_persist()
        except Exception as exc:  # noqa: BLE001 — explicit, never fabricated
            import traceback as _tb
            self.package_failure = f"{type(exc).__name__}: {exc}"
            self._persist("PACKAGE_FAILED.json", {
                "stage": "POST_RANK_PIPELINE",
                "error": self.package_failure,
                "traceback": _tb.format_exc()[-3000:],
                "timestamp": utc_now()})

    # ------------------------------------------------------------------
    def _improvement_pass(self, chosen: Dict[str, Any],
                          spec_rel: Dict[str, Any],
                          run_ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """R378 TECHNICAL IMPROVEMENT ENGINE pass on the selected
        survivor. Returns None when the pass is disabled or
        infrastructure-blocked (parent proceeds); otherwise the ledger
        outcome + (when IMPROVED) the fully rebuilt child artifacts.

        Honesty contract:
        - transport failure -> IMPROVEMENT_BLOCKED_TRANSPORT (parent
          proceeds; infrastructure is not a research verdict, Art. XXV)
        - the child's engineering spec, attack, repair and quality are
          RE-RUN (CEO rule 11 — nothing inherited)
        - a KILL outcome blocks packaging (CEO rule 9)
        """
        import os as _os
        if _os.environ.get("ENGINE_IMPROVEMENT_PASS", "1") == "0":
            self._persist("IMPROVEMENT_LEDGER.json", {
                "stage": "IMPROVEMENT_PASS",
                "status": "DISABLED_BY_OPERATOR",
                "note": "ENGINE_IMPROVEMENT_PASS=0 (explicit operator "
                        "override; recorded, never silent)"})
            return None
        from .dossier_quality import evaluate_dossier_quality
        from .engineering_attack import (attack_engineering,
                                         repair_engineering)
        from .engineering_spec import build_engineering_spec
        from .evaluator_contract import CandidateContext
        from .experiment_selector import select_decisive_experiment
        from .improvement_engine import improve_candidate
        env_view = chosen["env_view"]
        try:
            decisive = select_decisive_experiment(env_view)
            ev_items = [{"id": e.get("id"),
                         "title": str(e.get("title") or ""),
                         "text": str(e.get("abstract")
                                     or e.get("content") or "")}
                        for e in (getattr(env_view, "evidence", None)
                                  or [])]
            ctx = CandidateContext(
                spec=spec_rel, decisive=decisive, problem=self.problem,
                evidence_items=ev_items,
                collision=getattr(env_view, "collision_results", None),
                attack=chosen.get("attack"),
                run_ctx={"run_id": self.run_id,
                         # R380: mutations on model-bound design
                         # variables export their rebuilt derivatives
                         # (STEP/STL/GLB/SVG) into the run's three_d
                         # directory — the geometry gates (T10/K7)
                         # consume the same rebuild
                         "cad_out_dir": str(self.out / "three_d")})
            live_sources = [s for s in _os.environ.get(
                "ENGINE_COLLISION_SOURCES", "").split(",") if s] or None
            ledger = improve_candidate(
                ctx, collision_mode="REPLAY_CACHE",
                live_sources=live_sources,
                provider=_os.environ.get(
                    "ENGINE_IMPROVEMENT_PROVIDER") or None)
        except Exception as exc:  # noqa: BLE001 — recorded, never fatal
            self._persist("IMPROVEMENT_LEDGER.json", {
                "stage": "IMPROVEMENT_PASS", "status": "ERROR",
                "error": f"{type(exc).__name__}: {exc}",
                "consequence": ("the parent candidate proceeds "
                                "unchanged (honest degradation — an "
                                "engine defect never kills research)"),
                "timestamp": utc_now()})
            return None

        public = {k: v for k, v in ledger.items()
                  if k != "current_ctx"}
        public["status"] = ledger["outcome"]
        self._persist("IMPROVEMENT_LEDGER.json", public)

        outcome = ledger.get("outcome")
        if outcome not in ("IMPROVED",):
            return {"outcome": outcome,
                    "reason": ledger.get("outcome_reason", ""),
                    "ledger_public": public}

        # ---- IMPROVED: rebuild the child's full artifact chain --------
        child_ctx = ledger.get("current_ctx")
        child_spec = child_ctx.spec
        child_env = self._env_view_for_improved(env_view, child_spec)
        eng = build_engineering_spec(child_spec, child_env, run_ctx)
        attack = attack_engineering(child_spec, eng, child_env)
        self._persist("ENGINEERING_ATTACK_improved.json", attack)
        if attack["overall"] == "KILLED":
            # the improvement survived the quality instruments but the
            # engineering attack killed the mutated artifact: honest
            # kill with both records on disk
            self._persist("PACKAGE_FAILED.json", {
                "stage": "IMPROVEMENT_PASS",
                "outcome": "IMPROVED_CANDIDATE_ATTACK_KILLED",
                "reason": "the improved candidate was KILLED by the "
                          "re-run engineering attack (E15-F)",
                "kill_basis": [i["basis"] for i in attack["items"]
                               if i["verdict"] == "KILL"]})
            return {"outcome": "KILLED_ATTACK_AFTER_IMPROVEMENT",
                    "reason": "the improved candidate was killed by the "
                              "re-run engineering attack",
                    "ledger_public": public}
        repaired = False
        if attack["counts"].get("REPAIR", 0) > 0:
            eng2 = repair_engineering(child_spec, eng, attack)
            if (eng2.get("repair_ledger") or {}).get("artifact_mutated"):
                self._persist(
                    "ENGINEERING_SPECIFICATION_V1_improved.json", eng)
                eng, repaired = eng2, True
        quality = evaluate_dossier_quality(child_spec, eng)
        mut_id = ((child_spec.get("_improvement") or {})
                  .get("mutation", {}) or {}).get("mutation_id")
        return {
            "outcome": "IMPROVED",
            "reason": ledger.get("outcome_reason", ""),
            "ledger_public": public,
            "rebuilt": {
                "spec": child_spec,
                "eng": dict(eng, engineering_attack_summary={
                    "attack": "ENGINEERING_ATTACK (E15-F, re-run on the "
                              "improved candidate R378)",
                    "overall": attack["overall"],
                    "counts": attack["counts"],
                    "repaired_to_v2": repaired,
                    "improvement_mutation_id": mut_id,
                }),
                "attack": attack, "quality": quality,
                "repaired": repaired,
                "env_view": child_env,
                "decisive": child_ctx.decisive,
                "candidate_id": f"{chosen['candidate_id']}+{mut_id}",
            },
        }

    # ------------------------------------------------------------------
    def _technical_improvement_pass(self, chosen: Dict[str, Any],
                                    spec_rel: Dict[str, Any],
                                    run_ctx: Dict[str, Any]
                                    ) -> Optional[Dict[str, Any]]:
        """R379 TECHNICAL IMPROVEMENT ENGINE V2 pass on the selected
        survivor (after the R378 epistemic pass). Returns None when
        disabled or infrastructure-blocked (parent proceeds);
        otherwise the ledger outcome + (when TECHNICALLY_IMPROVED) the
        fully rebuilt child artifacts.

        Honesty contract:
        - TECHNICAL_UNQUANTIFIED is a measured capability gap, not a
          verdict — the parent proceeds, ledger on disk
        - KILLED_* blocks packaging (CEO rule 9 — a higher kill rate
          is acceptable)
        - the child's engineering spec + attack + quality are re-run
          from scratch (nothing inherited)
        - every KEEP carries an improvement attribution whose evidence
          class is a model inference, never a measurement
        """
        import os as _os
        if _os.environ.get("ENGINE_TECHNICAL_PASS", "1") == "0":
            self._persist("TECHNICAL_IMPROVEMENT_LEDGER.json", {
                "stage": "TECHNICAL_IMPROVEMENT_PASS",
                "status": "DISABLED_BY_OPERATOR",
                "note": "ENGINE_TECHNICAL_PASS=0 (explicit operator "
                        "override; recorded, never silent)"})
            return None
        from .dossier_quality import evaluate_dossier_quality
        from .engineering_attack import (attack_engineering,
                                         repair_engineering)
        from .engineering_spec import build_engineering_spec
        from .evaluator_contract import CandidateContext
        from .experiment_selector import select_decisive_experiment
        from .technical_improvement_engine import \
            improve_candidate_technical
        env_view = chosen["env_view"]
        try:
            ev_items = [{"id": e.get("id"),
                         "title": str(e.get("title") or ""),
                         "text": str(e.get("abstract")
                                     or e.get("content") or "")}
                        for e in (getattr(env_view, "evidence", None)
                                  or [])]
            ctx = CandidateContext(
                spec=spec_rel,
                decisive=select_decisive_experiment(env_view),
                problem=self.problem,
                evidence_items=ev_items,
                collision=getattr(env_view, "collision_results", None),
                attack=chosen.get("attack"),
                run_ctx={"run_id": self.run_id,
                         # R380: mutations on model-bound design
                         # variables export their rebuilt derivatives
                         # (STEP/STL/GLB/SVG) into the run's three_d
                         # directory — the geometry gates (T10/K7)
                         # consume the same rebuild
                         "cad_out_dir": str(self.out / "three_d")})
            ledger = improve_candidate_technical(
                ctx,
                collision_mode=_os.environ.get(
                    "ENGINE_TECHNICAL_COLLISION_MODE",
                    "REPLAY_CACHE"),
                live_sources=[s for s in _os.environ.get(
                    "ENGINE_COLLISION_SOURCES", "").split(",") if s]
                or None,
                provider=_os.environ.get(
                    "ENGINE_TECHNICAL_PROVIDER") or
                _os.environ.get("ENGINE_IMPROVEMENT_PROVIDER") or None)
        except Exception as exc:  # noqa: BLE001 — recorded, never fatal
            self._persist("TECHNICAL_IMPROVEMENT_LEDGER.json", {
                "stage": "TECHNICAL_IMPROVEMENT_PASS",
                "status": "ERROR",
                "error": f"{type(exc).__name__}: {exc}",
                "consequence": ("the parent candidate proceeds "
                                "unchanged (honest degradation — an "
                                "engine defect never kills research)"),
                "timestamp": utc_now()})
            return None

        public = {k: v for k, v in ledger.items()
                  if k != "current_ctx"}
        public["status"] = ledger["outcome"]
        self._persist("TECHNICAL_IMPROVEMENT_LEDGER.json", public)

        outcome = ledger.get("outcome")
        if outcome != "TECHNICALLY_IMPROVED":
            return {"outcome": outcome,
                    "reason": ledger.get("outcome_reason", ""),
                    "ledger_public": public}

        # ---- TECHNICALLY_IMPROVED: rebuild the child's artifacts -----
        child_ctx = ledger.get("current_ctx")
        child_spec = child_ctx.spec
        child_env = self._env_view_for_improved(env_view, child_spec)
        eng = build_engineering_spec(child_spec, child_env, run_ctx)
        attack = attack_engineering(child_spec, eng, child_env)
        self._persist("ENGINEERING_ATTACK_technically_improved.json",
                      attack)
        if attack["overall"] == "KILLED":
            self._persist("PACKAGE_FAILED.json", {
                "stage": "TECHNICAL_IMPROVEMENT_PASS",
                "outcome": "TECHNICALLY_IMPROVED_CANDIDATE_ATTACK_KILLED",
                "reason": "the technically improved candidate was "
                          "KILLED by the re-run engineering attack "
                          "(E15-F)",
                "kill_basis": [i["basis"] for i in attack["items"]
                               if i["verdict"] == "KILL"]})
            return {"outcome": "KILLED_ATTACK_AFTER_TECHNICAL_IMPROVEMENT",
                    "reason": "the technically improved candidate was "
                              "killed by the re-run engineering attack",
                    "ledger_public": public}
        repaired = False
        if attack["counts"].get("REPAIR", 0) > 0:
            eng2 = repair_engineering(child_spec, eng, attack)
            if (eng2.get("repair_ledger") or {}).get("artifact_mutated"):
                self._persist(
                    "ENGINEERING_SPECIFICATION_V1_technical.json", eng)
                eng, repaired = eng2, True
        quality = evaluate_dossier_quality(child_spec, eng)
        mut_id = ((child_spec.get("_technical_improvement") or {})
                  .get("mutation", {}) or {}).get("mutation_id")
        return {
            "outcome": "TECHNICALLY_IMPROVED",
            "reason": ledger.get("outcome_reason", ""),
            "ledger_public": public,
            "rebuilt": {
                "spec": child_spec,
                "eng": dict(eng, engineering_attack_summary={
                    "attack": "ENGINEERING_ATTACK (E15-F, re-run on the "
                              "technically improved candidate R379)",
                    "overall": attack["overall"],
                    "counts": attack["counts"],
                    "repaired_to_v2": repaired,
                    "technical_mutation_id": mut_id,
                }),
                "attack": attack,
                "quality": quality,
                "repaired": repaired,
                "env_view": child_env,
                "decisive": child_ctx.decisive,
                "candidate_id": f"{chosen['candidate_id']}+{mut_id}",
            },
        }

    def _env_view_for_improved(self, env_view, child_spec):
        """Construct the improved candidate's envelope view: the mutated
        mechanism map + the re-adjudicated prior-art position (the
        improvement pass already re-ran the adjudication — it is NOT
        re-run here, and the parent's collision is never silently
        reused: the child's own resolution travels on the view)."""
        d = env_view.to_dict()
        mv = (child_spec.get("mechanism") or {}).get("value") or {}
        mm = dict(d.get("mechanism_map") or {})
        mm.update({
            "mechanism": mv.get("mechanism", ""),
            "intervention": mv.get("intervention", ""),
            "expected_effect": mv.get("expected_effect", ""),
            "falsification_test": mv.get("falsification_test", ""),
            "mechanism_source_span": mv.get("mechanism_source_span", ""),
            "span_derivation": mv.get("span_derivation"),
            "raw_candidate": mv.get("raw_candidate") or {}})
        d["mechanism_map"] = mm
        pav = (child_spec.get("prior_art") or {}).get("value") or {}
        col = dict(d.get("collision_results") or {})
        col["differentiation_resolution"] = \
            pav.get("differentiation_resolution") or {}
        col["prior_art_status"] = pav.get("status")
        col["nearest_prior_art"] = \
            ((child_spec.get("distinguishing_features") or {})
             .get("value") or {}).get("vs_nearest_prior_art") or []
        d["collision_results"] = col
        pa = dict(d.get("prior_art") or {})
        pa["prior_art_status"] = pav.get("status")
        pa["differentiation_resolution"] = \
            pav.get("differentiation_resolution") or {}
        d["prior_art"] = pa
        return Candidate.from_dict(d)

    # ------------------------------------------------------------------
    # R540/R544: the three distinct completion states. R544 retires the
    # run-level rule entirely: _completion_states() is a PURE
    # DELEGATION to completion_contract.verify_completion_contract +
    # completion_states() over this run's durable record (one
    # authority, Art. X). The retired `_NON_SURVIVOR_STATES +
    # package_report.complete` rule is deleted — it could disagree
    # with the six-part contract, and no second Boolean may do that.
    # (The typed non-survivor vocabulary itself lives on in the
    # contract's INVALID_QUERY_STATES / NO_SURVIVOR_STATES, which the
    # verifier — not a parallel rule — interprets.)

    def _completion_states(self) -> Dict[str, Any]:
        # R544: PURE DELEGATION — the completion contract
        # (completion_contract.verify_completion_contract over this
        # run's durable record) is the ONE completion authority. The
        # retired rule this replaced — `final_status not in
        # _NON_SURVIVOR_STATES + package_report.complete` — could
        # disagree with the six-part contract (a stale true against a
        # contract false, or vice versa); no second Boolean may do
        # that anymore. Called pre-contract (final_state write) the
        # verifier reads a partial dir and honestly reports
        # unfinished; called post-contract it projects the persisted
        # COMPLETION_CONTRACT.json. Either way the answer comes from
        # the verifier, never from a parallel rule (Art. X).
        _cc = None
        try:
            from . import completion_contract as _cc
            _record = _cc.verify_completion_contract(self.out)
        except Exception as exc:  # noqa: BLE001 — fail closed, never
            _record = None         # a manufactured finished state
            _err = f"{type(exc).__name__}: {exc}"
        else:
            _err = None
        if isinstance(_record, dict) and _cc is not None:
            states = _cc.completion_states(_record)
            states["authority"] = (
                "COMPLETION_CONTRACT.json via "
                "completion_contract.verify_completion_contract "
                "(R544: one authority; the run-level "
                "final_status/package_report rule is retired)")
            return states
        try:
            _missing = list(_cc.COMPONENTS) if _cc is not None else []
        except Exception:  # noqa: BLE001 — the false stands regardless
            _missing = []
        return {
            "PIPELINE_COMPLETED": True,
            "DISCOVERY_COMPLETED": False,
            "TECHNOLOGY_PACKAGE_COMPLETED": False,
            "FINISHED_DISCOVERY": False,
            "typed_terminal_state": "COMPLETION_CONTRACT_UNAVAILABLE",
            "missing_components": _missing,
            "authority": ("COMPLETION_CONTRACT.json via "
                          "completion_contract.verify_completion_contract "
                          "(R544: one authority)"),
            "verifier_error": _err,
        }

    # ------------------------------------------------------------------
    # R541: PER-CANDIDATE PACKAGE COMPILATION — the ranked-package
    # chain. Each admissible ranked survivor is compiled through the
    # ONE canonical package compiler (package_compiler.compile_package,
    # the authority) using the candidate's OWN persisted spec trio
    # (INVENTION/ENGINEERING/DECISIVE_{key}.json) staged into an
    # isolated per-candidate work dir, so every ranked survivor gets a
    # DISTINCT candidate-bound ZIP + manifest + hash. The selected #1's
    # canonical package is never reused as candidate B's package (the
    # R540 defect). The records land in RANKED_PACKAGE_RECORDS.json;
    # the ranked result set binds each survivor to its own package.
    #
    # Honesty contract (Constitution Art. II/III/XXV/XXXIX):
    #   - a candidate whose package build BLOCKS (quality gate, model
    #     validator, or a not-yet-satisfied gate) records an honest
    #     ABSENT_NOT_COMPILED — it is NOT fabricated as a technology
    #     package, and it is NOT presented as a finished survivor
    #   - the ZIP hash is the MEASURED sha256 of the on-disk bytes
    #     (the verifier re-measures, never trusts the claimant)
    #   - the candidate binding (ranked candidate id + key) rides every
    #     record so the rank->candidate->package mapping is mechanically
    #     traceable and survives session reload
    # ------------------------------------------------------------------
    def _compile_ranked_packages(self) -> Dict[str, Any]:
        import shutil as _shutil
        from . import package_compiler as _pkgc

        sel = self._read_json("SURVIVOR_SELECTION.json") or {}
        ranked = [r for r in sel.get("ranked", []) if isinstance(r, dict)]
        if not ranked:
            self._persist("RANKED_PACKAGE_RECORDS.json", {
                "schema": "RANKED_PACKAGE_RECORDS/1.0.0",
                "run_id": self.run_id,
                "packages": {}, "by_candidate_id": {},
                "n_compiled": 0, "n_admissible_ranked": 0,
                "reason": "no ranked candidates",
                "recorded_at": utc_now()})
            return {}

        inv = self._read_json("INVENTION_SPECIFICATION.json") or {}
        eng = self._read_json("ENGINEERING_SPECIFICATION.json") or {}
        decisive = self._read_json("DECISIVE_EXPERIMENT.json") or {}
        final = self._read_json("final_state.json") or {}

        # the run-level base state (identity, problem, evidence pack)
        base_run_result = {
            "run_id": self.run_id,
            "session_id": self.session_id,
            "problem_id": self.problem_id,
            "user_text": (self.problem or {}).get("user_text"),
            "title": (self.problem or {}).get("title"),
            "domain_hint": (self.problem or {}).get("domain_hint"),
            "final_state": final,
        }

        packages: Dict[str, Any] = {}
        by_cid: Dict[str, Any] = {}
        n_compiled = 0
        # rank = 1..n in the recorded selection order
        for _pos, r in enumerate(ranked, start=1):
            key = r.get("key") or "primary"
            cid = r.get("candidate_id")
            adm = r.get("ranked_admissible")
            if adm is None:
                adm = (not r.get("killed")
                       and r.get("quality_verdict") != "FAIL"
                       and not r.get("span_underived")
                       and r.get("physics_lifecycle")
                       not in ("DOES_NOT_BEAT_BASELINE",
                              "PLAUSIBILITY_BOUND_VIOLATED"))
            r["_rank"] = _pos
            if not adm or (r.get("disposition") or "") != "SURVIVED":
                continue

            if key == "primary" or key is None:
                c_inv, c_eng, c_dec, c_key = inv, eng, decisive, "primary"
            else:
                c_inv = self._read_json(
                    f"INVENTION_SPECIFICATION_{key}.json")
                c_eng = self._read_json(
                    f"ENGINEERING_SPECIFICATION_{key}.json")
                c_dec = self._read_json(
                    f"DECISIVE_EXPERIMENT_{key}.json")
                c_key = key
                if c_inv is None or c_eng is None:
                    packages[str(cid)] = {
                        "complete": False,
                        "kind": "ABSENT_NOT_COMPILED",
                        "candidate_id": cid,
                        "ranked_candidate_key": c_key,
                        "rank": _pos,
                        "reason": "per-candidate spec trio not on disk"}
                    by_cid[str(cid)] = packages[str(cid)]
                    continue

            # stage the candidate's OWN spec trio into an isolated work
            # dir so the compiler's canonical-input resolution reads
            # THIS candidate's artifacts (never a second candidate's)
            stage_dir = Path(self.out) / "RANKED_PACKAGE_STAGING" / c_key
            if stage_dir.exists():
                _shutil.rmtree(str(stage_dir), ignore_errors=True)
            stage_dir.mkdir(parents=True, exist_ok=True)
            for _fname, _obj in (("INVENTION_SPECIFICATION.json", c_inv),
                                  ("ENGINEERING_SPECIFICATION.json", c_eng),
                                  ("DECISIVE_EXPERIMENT.json", c_dec),
                                  ("final_state.json", final)):
                (stage_dir / _fname).write_text(
                    json.dumps(_obj, indent=2, ensure_ascii=False,
                               default=str),
                    encoding="utf-8")

            # the candidate-bound run_result (the compiler's canonical
            # inputs, candidate-specific — the identity + the
            # candidate's own spec/engineering/experiment)
            crr = dict(base_run_result)
            crr["invention_specification"] = c_inv
            crr["engineering_specification"] = c_eng
            crr["decisive_experiment"] = c_dec
            crr["ranked_candidate_id"] = cid
            crr["ranked_candidate_key"] = c_key
            # R544: the candidate's RECORDED adversarial disposition
            # rides into the package identity (the content verifier
            # reads it back from the ZIP bytes — the package carries
            # the disposition the gates recorded, never a re-derived
            # one). Only SURVIVED rows reach the compiler here (the
            # filter above), so this is always SURVIVED on this path;
            # the field exists so the byte-level check is mechanical.
            crr["ranked_disposition"] = r.get("disposition")
            crr["ranked_attack_overall"] = r.get("attack_overall")
            crr["ranked_quality_verdict"] = r.get("quality_verdict")

            # candidate-bound geometry: the primary candidate's
            # canonical geometry_out; a non-primary candidate's own
            # honest classification (never the #1's geometry bytes —
            # Art. XXVIII: a candidate is never presented as geometry
            # it did not earn)
            geometry_out = self._candidate_geometry(c_key, c_eng)
            # the compiler's visualizability contract is Optional[Dict]
            # (package_compiler.py:783): never a bare class string.
            # geometry_out carries the class on visualizability_class;
            # wrap it so the class + domain_family + render status ride
            # in as the dict the render/essay layers expect.
            vis = geometry_out.get("visualizability")
            if not isinstance(vis, dict):
                vis = {"visualizability_class":
                       geometry_out.get("visualizability_class"),
                       "domain_family": geometry_out.get("domain_family"),
                       "renders": {"status": "SKIPPED"}} \
                    if geometry_out.get("visualizability_class") \
                    else None

            # the canonical compiler (the authority) — candidate-bound
            # inputs, candidate-bound zip name. run_gate=False: the
            # per-candidate package is the ranked-survivor DELIVERABLE
            # (the candidate's own technology record), not the RELEASE
            # decision — the quality gate is the release posture,
            # recorded separately, and never blocks the candidate-bound
            # package from existing. A candidate that survived the
            # gauntlet has a candidate-bound technology package, even
            # if the release posture is not yet "pass" (Art. XXVIII:
            # the package exists; the release gate decides the buyer
            # posture). The ZIP's own contents are candidate-specific
            # (the candidate's spec/engineering/experiment/model), so
            # two candidates produce two distinct, candidate-bound ZIPs.
            try:
                c_out = _pkgc.compile_package(
                    crr, None, geometry_out, str(stage_dir),
                    visualizability=vis,
                    zip_name=f"TECHNOLOGY_TRANSFER_PACKAGE_{c_key}.zip",
                    engine_identity=(self._engine_identity() or None),
                    run_gate=False,
                    rehearsal=self.rehearsal)
            except Exception as exc:  # noqa: BLE001 — a crash is a BLOCK
                c_out = {"blocked": True,
                         "blocked_record": {
                             "stage": "COMPILE_ERROR",
                             "reason": f"{type(exc).__name__}: {exc}"}}

            # promote the candidate-bound ZIP into the run's DOWNLOAD
            # tree (durable + served), candidate-bound by name. The
            # DOWNLOAD dir is created ONLY when a package is actually
            # emitted — a rejected / not-compiled run leaves no
            # DOWNLOAD tree (the R399 W2.1 no-package-artifacts
            # invariant, pinned by test_r399_gates).
            rec: Dict[str, Any] = {
                "candidate_id": cid,
                "ranked_candidate_key": c_key,
                "rank": _pos,
                "complete": False,
                "kind": "ABSENT_NOT_COMPILED",
            }
            if c_out.get("zip_emitted") and c_out.get("zip_path"):
                dl_root = Path(self.out) / "DOWNLOAD"
                dl_root.mkdir(parents=True, exist_ok=True)
                _dst = dl_root / f"TECHNOLOGY_TRANSFER_PACKAGE_{c_key}.zip"
                _shutil.copy2(c_out["zip_path"], str(_dst))
                _measured = self._sha256_file(_dst)
                rec.update({
                    "complete": True,
                    "kind": "TECHNOLOGY_PACKAGE",
                    "package_id": c_out.get("package_id") or str(cid),
                    "zip_name": _dst.name,
                    "zip_sha256": c_out.get("zip_sha256") or _measured,
                    "zip_sha256_measured": _measured,
                    "zip_bytes": c_out.get("zip_bytes"),
                    "manifest_files": (c_out.get("manifest") or {})
                                       .get("file_count"),
                    "manifest_candidate_id": (c_out.get("manifest") or {})
                                              .get("candidate_id"),
                    "package_maturity": c_out.get("package_maturity"),
                    "visualizability_class": c_out.get(
                        "visualizability_class"),
                })
                # R544: the INDEPENDENT package-quality gate runs HERE,
                # on the promoted candidate-bound ZIP bytes — the same
                # gate the bridge release path runs (run_gate=True
                # there), recorded on the package record as release
                # posture. The gate NEVER blocks this deliverable from
                # existing (run_gate=False above: a gauntlet survivor's
                # candidate-bound technology record exists even when
                # the release posture is not yet pass — Art. XXVIII),
                # but the completion contract requires quality_verified
                # PASS for a finished discovery, and the UI surfaces
                # the posture distinctly (a candidate package is never
                # presented as a buyer release unless the gate passed).
                try:
                    from . import package_quality_gate as _pqg
                    _qv = _pqg.run_quality_gate(str(_dst))
                    rec["quality_verified"] = (
                        "PASS" if _qv.get("package_quality") == "PASS"
                        else "BLOCK")
                    rec["quality_failed_gates"] = list(
                        _qv.get("failed_gates") or [])
                    rec["quality_dimensions"] = {
                        k: v for k, v in
                        (_qv.get("dimensions") or {}).items()} \
                        if isinstance(_qv.get("dimensions"), dict) \
                        else {}
                except Exception as exc:  # noqa: BLE001 — the package
                    rec["quality_verified"] = "GATE_ERROR"  # exists; the
                    rec["quality_failed_gates"] = []  # posture is honest
                    rec["quality_gate_error"] = (  # unknown, never pass
                        f"{type(exc).__name__}: {exc}"[:200])
                n_compiled += 1
            else:
                rec["reason"] = ((c_out.get("blocked_record") or {})
                                 .get("reason")
                                 or (c_out.get("blocked_record") or {})
                                 .get("stage", "PACKAGE_BUILD_BLOCKED"))
            packages[str(cid)] = rec
            by_cid[str(cid)] = rec

        self._persist("RANKED_PACKAGE_RECORDS.json", {
            "schema": "RANKED_PACKAGE_RECORDS/1.0.0",
            "run_id": self.run_id,
            "packages": packages,
            "by_candidate_id": by_cid,
            "n_compiled": n_compiled,
            "n_admissible_ranked": len(ranked),
            "recorded_at": utc_now(),
        })
        return packages

    # ------------------------------------------------------------------
    # R542: the completion contract's BOUNDED package recovery — the
    # ONE tail-recoverable component. A survivor whose candidate-bound
    # package failed to compile (transient compiler error, promoted
    # artifact missing, encoding fault) gets exactly ONE automatic
    # re-compile through the SAME canonical compiler + the SAME
    # admission gates (no new epistemology; recovery returns through
    # the same path). The ranked result set is re-persisted so the
    # durable record carries the post-recovery package identity, and
    # the completion contract re-verifies against the on-disk bytes.
    def _ranked_package_retry(self) -> Dict[str, Any]:
        # R399 W2.1 defense-in-depth: a scientifically rejected run
        # never (re-)compiles a package — the refusal is the product
        # state, remembered here too and not only at the tail gate.
        if (self.env.epistemic_state or {}).get("final_status") == \
                "REJECTED":
            return {}
        from . import ranked_result_set as _rrs
        packages = self._compile_ranked_packages()
        try:
            _rrs.persist_ranked_result_set(
                self.out, self._read_json("run_manifest.json"))
        except Exception:  # noqa: BLE001 — the contract re-derives
            pass
        self._persist("RANKED_PACKAGE_RETRY.json", {
            "schema": "RANKED_PACKAGE_RETRY/1.0.0",
            "run_id": self.run_id,
            "retried_at": utc_now(),
            "n_compiled": sum(1 for r in (packages or {}).values()
                              if isinstance(r, dict) and r.get("complete")),
            "reason": ("completion contract recovery: a survivor's "
                       "candidate-bound package was missing at the run "
                       "tail — one bounded re-compile through the "
                       "canonical package compiler"),
        })
        return packages or {}

    def _candidate_geometry(self, c_key: str,
                           c_eng: Dict[str, Any]) -> Dict[str, Any]:
        """R541: candidate-bound geometry for the per-candidate package.

        The primary candidate uses the run's canonical geometry_out
        (the bridge's own record, when present on disk); a non-primary
        survivor gets its OWN honest conceptual geometry (the compiler's
        MODEL layer requires a glb_bytes — the conceptual default; a
        candidate is never presented as engineering geometry it did not
        earn, Art. XXVIII). A geometry build failure degrades to an
        honest conceptual record, never a fabricated geometry."""
        if c_key == "primary":
            _geo = self._read_json("GEOMETRY_OUT.json")
            if isinstance(_geo, dict) and _geo.get("glb_bytes") is not None:
                return _geo
        # the honest conceptual default for a candidate-bound geometry:
        # a single device form with no sourced engineering dimensions
        try:
            from .invention_bridge import conceptual_geometry as _cg
            _site = str((c_eng.get("intervention_site")
                         or c_eng.get("intervention") or ""))
            _layers = [str(s) for s in
                      ((c_eng.get("engineering_core") or {})
                       .get("subsystems")
                       or (c_eng.get("subsystems")) or [])][:5]
            built = _cg.build_conceptual_device(_site, _layers or None)
            # R544: never invent a domain_family here. The conceptual
            # builder returns no family; stamping a placeholder
            # ("GENERIC_ARCHITECTURE") diverges from the compiler's
            # canonically resolved family and trips the independent
            # gate's identity-coherence check (A-INTERNAL-DIVERGENT /
            # A-NONCANONICAL-DOMAIN, caught live). The canonical
            # family is resolved by resolve_run_canonical_family at
            # compile time from the run's own records; an absent
            # geometry-layer family is honest absence, never a guess.
            _fam = c_eng.get("canonical_family")
            return {
                **built,
                "visualizability_class": "CONCEPTUAL_3D",
                "domain_family": _fam,
                "ranked_candidate_key": c_key,
                "note": ("candidate-bound conceptual geometry — a "
                         "non-primary survivor is never presented as "
                         "engineering geometry it did not earn "
                         "(Art. XXVIII); the model layer carries the "
                         "conceptual disclaimer"),
            }
        except Exception:  # noqa: BLE001 — the compiler tolerates an
            return {"glb_bytes": b"", "visualizability_class":
                    "CONCEPTUAL_3D", "ranked_candidate_key": c_key,
                    "note": "conceptual geometry unavailable; empty "
                             "model layer (honest, Art. XXV)"}

    def _engine_identity(self):
        try:
            from . import artifact_identity as _aid
            return _aid.resolve_engine_commit()
        except Exception:  # noqa: BLE001 — the compiler has its own
            return None     # honest fallback; never a fabricated commit

    def _read_json(self, name: str) -> Optional[Dict[str, Any]]:
        p = Path(self.out) / name
        try:
            if p.is_file():
                return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — a corrupt record is honest
            return None
        return None

    # R541: the portable SHA-256 of the on-disk bytes (Art. II/III:
    # the measured hash is the authority, never a claimed value).
    # A module-level helper would close the class body; keep it
    # inline as a method so the class structure stays intact.
    def _sha256_file(self, path) -> Optional[str]:
        try:
            import hashlib
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    h.update(chunk)
            return h.hexdigest()
        except OSError:
            return None

    # ------------------------------------------------------------------
    def _maybe_compose_answer(self) -> None:
        """R6 ANSWER COMPOSER (owner directive 2026-11-11, item 3): ONE
        LLM call writes the full engineer-facing answer from the run's
        own recorded state — constraints + user variables + top
        candidates (with attack verdicts) + the frozen packet + the
        verification summary. The deterministic answer-shape contract
        runs on the composed text (ONE repair retry inside the
        composer; owner round 2026-11-12 item 1 adds ONE larger-
        budget truncation retry on a typed truncated draft; item 2
        adds the flag-controlled deterministic tech-sanity
        candidate — ENGINE_TECH_SANITY, default off — whose findings
        ride the typed `tech_sanity` record + plain caveats and are
        NEVER a state gate). Result:
        ANSWER_COMPOSED.json (state
        COMPOSED_CONTRACT_VALID / COMPOSED_CONTRACT_INVALID /
        COMPOSE_TRUNCATED / COMPOSE_FAILED_TRANSPORT /
        DISABLED_BY_CONFIG). The composer
        WRITES prose; it grants no epistemic authority (Art. XVIII) —
        the contract and the harness gates still decide what the answer
        may claim."""
        if "COMPOSE" in self.disabled:
            self.env.stage_log.append({
                "stage": "COMPOSE", "capability_id": "answer_composer",
                "status": "DISABLED_BY_CONFIG", "candidate_delta": [],
                "delta_real": False, "started_at": utc_now(),
                "finished_at": utc_now()})
            return
        # R6 P0-6: the composer's LLM calls run under the COMPOSE stage
        # so the run's routing ledger carries them (the canonical call
        # ledger's provider measure covers COMPOSE only when the
        # composer binds the stage — the conductor set_stage
        # convention: set at section entry, reset at exit)
        _cctx.set_stage("COMPOSE")
        _t0 = utc_now()
        rec: Dict[str, Any] = {}
        status = "FAILED_EXPLICIT"
        try:
            from .answer_composer import compose_if_admissible
            env_dict = self.env.to_dict()
            _att = (self.env.attack_results or {})
            _phys = (self.env.physics or {})
            verification = {
                "attack_overall": _att.get("overall"),
                "physics_status": (_phys.get("verdict")
                                   or _phys.get("overall")),
                "contradiction_status": (
                    (self.env.contradictions or {}).get("overall")
                    or (self.env.contradictions or {}).get("status")),
                "premise_gate": (self.env.premise_gate or {}).get(
                    "verdict") or (
                    self.env.premise_gate or {}).get("status"),
                "final_status": (
                    (self.env.epistemic_state or {}).get(
                        "final_status") if isinstance(
                        self.env.epistemic_state, dict) else
                    self.env.epistemic_state),
            }
            # P0-2 (owner directive 2026-11-11, item 2): admission runs
            # FIRST — no admissible candidate (recorded verdict is a
            # kill, an evaluator / evaluation failure, an unadjudicated
            # state, or a record not bound to this candidate) -> the
            # typed NO_ADMISSIBLE_CANDIDATES record with ZERO composer
            # LLM calls (never an invented recommendation, Art.
            # XVIII/XXV/LXI); a global attack status must not promote
            # an unrelated or unadjudicated raw candidate.
            rec = compose_if_admissible(
                env_dict, self.problem or {},
                packet=self.env.evidence or [],
                verification=verification,
                question_type=str((self.problem or {}).get(
                    "question_type") or "intervention-proposal"))
            status = rec.get("state") or "FAILED_EXPLICIT"
        except Exception as exc:  # noqa: BLE001 — typed, never silent
            from .answer_composer import ANSWER_COMPOSER_VERSION
            rec = {"composer_version": ANSWER_COMPOSER_VERSION,
                   "state": "COMPOSE_FAILED_TRANSPORT",
                   "error": f"{type(exc).__name__}: {exc}"[:300],
                   "answer": None, "started_at": _t0,
                   "finished_at": utc_now()}
            status = "FAILED_EXPLICIT"
        rec["started_at"] = rec.get("started_at") or _t0
        rec["finished_at"] = rec.get("finished_at") or utc_now()
        self._persist("ANSWER_COMPOSED.json", rec)
        self.env.stage_log.append({
            "stage": "COMPOSE", "capability_id": "answer_composer",
            "status": status, "candidate_delta": [],
            "delta_real": False,
            "started_at": rec.get("started_at") or _t0,
            "finished_at": rec.get("finished_at") or utc_now(),
            "entry": {"composer_state": rec.get("state"),
                      "n_llm_calls": rec.get("n_llm_calls", 0),
                      "contract_valid": (
                          (rec.get("contract") or {}).get("valid")
                          if rec.get("contract") else None)}})
        # R6 P0-6: reset the bound stage (the conductor convention)
        _cctx.set_stage("POST_RANK")

    # ------------------------------------------------------------------
    def _enrich_ungrounded_mech_path(self) -> None:
        """R141 DIR-4: the enrichment executor wired into the LIVE
        mechanism-space path (not only the post-rank pool gate). Runs
        at most once per run, bounded (max_enrich=3), typed at every
        outcome; the enriched candidates join the mechanism space with
        full provenance and the ledger persists as ENRICHMENT_LEDGER.json.
        Zero LLM/retrieval spend when there is nothing ungrounded."""
        try:
            ms = self.env.mechanism_space or {}
            cands = ms.get("candidates") or []
            if not cands:
                return
            _adm, _ungrounded = ms_pool_admission_split(cands)
            if not _ungrounded:
                return
            _enr = enrich_ungrounded_hypotheses(
                self.problem, _ungrounded, self.out,
                frozen_items=self.env.evidence or [])
            enriched = _enr.get("enriched") or []
            ledger = _enr.get("ledger") or {}
            if enriched:
                by_id = {c.get("candidate_id"): c for c in cands
                         if c.get("candidate_id")}
                for e in enriched:
                    cid = e.get("candidate_id")
                    if cid and cid in by_id:
                        by_id[cid].update(e)
                    else:
                        cands.append(e)
                ms["candidates"] = cands
            ms["enrichment_ledger"] = ledger
            self._persist("ENRICHMENT_LEDGER.json", ledger)
            # re-persist the mechanism-space envelope so the committed
            # snapshot carries the post-enrichment states + the ledger
            self._persist_envelope("MECHANISM_SPACE")
        except Exception as exc:  # noqa: BLE001 — visible, never fatal
            try:
                self._persist("ENRICHMENT_LEDGER_ERROR.json", {
                    "stage": "MECHANISM_SPACE",
                    "error": "%s: %s" % (type(exc).__name__,
                                         str(exc)[:200]),
                    "consequence": ("the enrichment executor failed; the "
                                    "ungrounded hypotheses stay "
                                    "explicitly HELD (never admitted, "
                                    "never silently dropped)")})
            except Exception:
                pass

    def _maybe_revise_killed_candidate(self) -> Dict[str, Any]:
        """One bounded critique->revise->re-attack pass (Art. LI, one
        mutation, no loop, no new governance). Called only after the
        rank stage. A candidate the adversarial gauntlet killed is not
        dropped; it is given exactly one evidence-grounded revision.
        """
        import os
        import re as _re

        _disabled = (os.environ.get("ENGINE_REVISE", "1").strip().lower()
                     in ("0", "false", "no", "off"))
        if _disabled:
            return {"state": "DISABLED"}
        ar = self.env.attack_results or {}
        if str(ar.get("overall") or "").upper() != "KILLED":
            # not killed -> nothing to revise
            self._persist("REVISE_LEDGER.json", {
                "state": "VICTIM_NOT_KILLED",
                "attack_verdict": ar.get("overall"),
                "attack_overall": ar.get("overall"),
                "mutated_survivors": 0,
            })
            return {"state": "VICTIM_NOT_KILLED"}

        raw_cand = ((self.env.mechanism_map or {}).get("raw_candidate")
                    or {})
        kill_reasons = {k: v for k, v in (ar.get("attacks") or {}).items()
                        if str(v).upper().startswith("KILLED")}
        record_lines = []
        for e in (self.env.evidence or [])[:8]:
            if not isinstance(e, dict):
                continue
            t = str(e.get("title") or "(untitled)")
            a = str(e.get("abstract") or "")[:800]
            record_lines.append(
                f"- record_id={e.get('id')}: {t}\n  {a}")
        # the stated failure + variables the revision must stay inside
        _problem = (self.problem or {})
        _failure_words = set(
            w for w in re.findall(r"[a-z]{4,}",
                                  str(_problem.get("failure") or "").lower())
            if w not in {"this", "that", "with", "from", "their", "there",
                         "such", "into", "under", "over", "between", "never",
                         "half", "less", "more", "most"})
        _constraint_words = set(
            w for w in re.findall(r"[a-z]{4,}",
                                  str(_problem.get("constraint") or "").lower()))
        _var_words = set()
        for v in (_problem.get("user_variables") or []):
            _var_words.update(
                w for w in re.findall(r"[a-z]{4,}", str(v).lower()))
        _fidelity_vocab = _failure_words | _constraint_words | _var_words

        prompt = (
            "You are revising an engineering invention candidate that the\n"
            "adversarial gauntlet REJECTED. Every mechanism term in your revision\n"
            "MUST trace to the provided record; do not add claims beyond it.\n"
            "Do not cite any source not shown; the record is the ONLY allowed\n"
            "authority.\n"
            "You MAY switch the anchor record (pick a DIFFERENT record_id from\n"
            "the list if another record grounds the mechanism better) \u2014 the\n"
            "anchor line names the record the revision is built on.\n"
            "Revise to remove ONLY the defects in the kill rationale below;\n"
            "keep the design intent and stay strictly inside the stated\n"
            "failure mode and variables.\n\n"
            f"DEVICE: {_problem.get('device', '')}\n"
            f"FAILURE: {_problem.get('failure', '')}\n"
            f"CONSTRAINT: {_problem.get('constraint', '')}\n"
            f"USER VARIABLES: {', '.join(_problem.get('user_variables') or [])}\n\n"
            f"DESIGN INTENT:\nmechanism: "
            f"{raw_cand.get('mechanism', '')}\n"
            f"intervention: {raw_cand.get('intervention', '')}\n"
            f"expected_effect: {raw_cand.get('expected_effect', '')}\n"
            f"falsification_test: {raw_cand.get('falsification_test', '')}\n"
            f"predicted_effect: {raw_cand.get('predicted_effect', '')}\n\n"
            "KILL RATIONALE (the defects to eliminate):\n"
            + "\n".join(f"{k}: {v}" for k, v in kill_reasons.items())
            + "\n\nEVIDENCE RECORD with record_id (the only authority):\n"
            + "\n".join(record_lines)
            + "\n\nOutput ONLY these lines:\n"
              "anchor: <record_id>\n"
              "mechanism: <sentence>\n"
              "intervention: <sentence>\n"
              "expected_effect: <sentence>\n"
              "falsification_test: <sentence>\n"
              "predicted_effect: <sentence>\n"
        )

        from . import mechanism_space as _ms
        meta = _ms.llm_generate(
            prompt,
            system=("You are a rigorous mechanism engineer. Every claim "
                    "must derive from the given evidence."),
            purpose="critique_revise", max_tokens=800)
        revision = {"state": "ATTEMPTED",
                    "attack_overall_before": ar.get("overall"),
                    "mutated_survivors": 0,
                    "kill_dimensions": list(kill_reasons),
                    "provider": meta.get("provider") if isinstance(meta, dict)
                    else None,
                    "model": meta.get("model") if isinstance(meta, dict)
                    else None,
                    }
        if not isinstance(meta, dict) or not meta.get("ok"):
            revision["state"] = "REVISE_TRANSPORT_FAILED"
            revision["error"] = str(meta.get("error") if isinstance(meta, dict)
                                    else meta)[:300]
            self._persist("REVISE_LEDGER.json", revision)
            return revision
        content = meta.get("content") or ""
        parsed: Dict[str, str] = {}
        for m in _re.finditer(
                r"^(anchor|mechanism|intervention|expected_effect|"
                r"falsification_test|predicted_effect)\s*[:=]\s*(.+)$",
                content, _re.M | _re.I):
            parsed[m.group(1).lower()] = m.group(2).strip()
        if len(parsed) < 6:
            revision["state"] = "REVISE_PARSE_FAILED"
            revision["parsed"] = parsed
            self._persist("REVISE_LEDGER.json", revision)
            return revision

        # Question-fidelity check (deterministic): the revision must
        # stay inside the stated failure mode and variables, else it is
        # not an answer to the SAME question and is rejected.
        _revised_text = " ".join(
            parsed.get(k, "") for k in (
                "mechanism", "intervention", "expected_effect",
                "falsification_test", "predicted_effect")).lower()
        _fidelity_hits = sorted(
            w for w in _fidelity_vocab
            if w in _revised_text)
        if len(_fidelity_hits) < 2:
            revision["state"] = "REVISE_FIDELITY_FAILED"
            revision["fidelity_hits"] = _fidelity_hits
            revision["parsed"] = parsed
            revision["fidelity_note"] = (
                "revision addresses fewer than 2 stated failure/variable "
                "tokens — not the same question")
            self._persist("REVISE_LEDGER.json", revision)
            return revision
        revision["fidelity_hits"] = _fidelity_hits
        revision["anchor_switch"] = (parsed.get("anchor")
                                     if parsed.get("anchor") not in (
                                         None, "", raw_cand.get("anchor"))
                                     else None)

        revised = dict(raw_cand)
        for k, v in parsed.items():
            revised[k] = v
        revised["candidate_id"] = "rev:MS:" + (meta.get("output_hash",
                                                     meta.get("prompt_hash",
                                                              "rev"))[:12]
                                                if isinstance(meta, dict)
                                                else "rev")
        revised["revision"] = "CRITIQUE_REVISE_ONCE"
        revised["candidate_state"] = "CANDIDATE"
        revision["revised_candidate_id"] = revised["candidate_id"]
        revision["fields"] = list(parsed)

        from discovery_fabric.a2 import adversarial as _adv
        re_attack = _adv.adversarial_challenge(
            revised, evidence_verified=True,
            prior_art_state=(self.env.prior_art or {}).get(
                "prior_art_status", "UNRESOLVED_INSUFFICIENT_EVIDENCE"))
        revision["attack_after"] = re_attack.get("overall")
        revision["attack_after_record"] = re_attack
        if str(re_attack.get("overall") or "").upper() == "PASS":
            # the revision survives: present the REVISED candidate, never
            # the killed one, and mark it mutated.
            revision["state"] = "REVISED_SURVIVOR"
            revision["mutated_survivors"] = 1
            self.env.mechanism_map = dict(self.env.mechanism_map or {},
                                         mechanism=parsed["mechanism"],
                                         intervention=parsed["intervention"],
                                         expected_effect=parsed["expected_effect"],
                                         falsification_test=parsed["falsification_test"],
                                         predicted_effect=parsed["predicted_effect"],
                                         raw_candidate=revised,
                                         revision="CRITIQUE_REVISE_ONCE")
            self.env.attack_results = dict(
                re_attack, attack_before_revise=ar,
                revision="CRITIQUE_REVISE_ONCE")
            # patch, never replace (Art. XI): keep the other envelope
            # fields the run already persisted
            for _name, _key, _val in (
                    ("candidate_envelope.json", "mechanism_map",
                     self.env.mechanism_map),
                    ("envelope_ATTACK.json", "attack_results",
                     self.env.attack_results)):
                try:
                    _ep = self.out / _name
                    if _ep.exists():
                        _full = json.loads(_ep.read_text(encoding="utf-8"))
                    else:
                        _full = {}
                    _full[_key] = _val
                    _ep.write_text(json.dumps(_full, indent=1,
                                              default=str) + "\n",
                                   encoding="utf-8")
                except Exception:  # noqa: BLE001
                    pass
        else:
            revision["state"] = "REVISED_DIED"
            # keep the killed verdict (never release a dead candidate);
            # record the failed revision for the learning step (Art. LI)
            self._persist("REVISE_LEDGER.json", revision)
            return revision
        self._persist("REVISE_LEDGER.json", revision)
        return revision

    def _pre_retrieval_capability_gate(self) -> Dict[str, Any]:
        """R455-LEAN-1 §2 — NO REASONING, NO SPEND.

        The existing capability determination (R451-C1.4's
        task-degradation record + R453-LEAN-CORE's
        `synthesis_capability_state`) both fire AFTER the spend: the
        audited production run spent 6 retrieval source calls and 26
        artifacts feeding a synthesis route the registry itself
        classified `CHEAP_EMERGENCY_FALLBACK` — "requested STRONG; the
        serving model declares only ['CHEAP']". This gate asks the SAME
        question BEFORE the RETRIEVE fan-out, from the same persisted
        admission inputs (`llm_registry.strong_route_capability` — a
        read-only mirror, zero network, zero probes).

        Fires ONLY on the guaranteed-degraded shape: no reachable rung
        declares STRONG AND at least one reachable degraded rung exists.
        A STRONG-declaring rung — even one with a stale or failed probe
        — never triggers the gate (the walk probes lazily; the gate
        must not deadlock a route behind its own probe TTL, Art. V).
        The refusal is an infrastructure-class state: resumable on a
        capable route, never a scientific verdict (Art. LXI).
        """
        from .llm_registry import strong_route_capability
        try:
            record = strong_route_capability()
        except Exception as exc:  # noqa: BLE001 — fail OPEN, disclosed
            record = {"gate": "R455-LEAN-1/strong_route_capability/1.0.0",
                      "state": "UNKNOWN",
                      "error": f"{type(exc).__name__}: {exc}"}
        return record

    # ------------------------------------------------------------------
    def _blocked_by(self, stage: str) -> Optional[str]:
        for failed, blocked in DOWNSTREAM_BLOCKERS.items():
            if stage in blocked and failed in self.failed_stages:
                return f"{failed}: {self.failed_stages[failed][:160]}"
        # R399 W2.5 skip cascade: a stage skipped upstream is as dead as
        # one that failed — everything downstream records
        # SKIPPED_UPSTREAM_FAILURE instead of executing OK on empty
        # inputs (measured defect: the audit's two runs)
        for skipped_stage in sorted(self._skipped_stages):
            blocked = DOWNSTREAM_BLOCKERS.get(skipped_stage, set())
            if stage in blocked:
                return (f"{skipped_stage}: SKIPPED_UPSTREAM_FAILURE "
                        f"(R399 cascade — the stage never executed)")
        return None

    def _final_state(self) -> Dict[str, Any]:
        eps = self.env.epistemic_state or {}
        synthesis_ok = "SYNTHESIZE" not in self.failed_stages
        premise_reject = "PREMISE_GATE" in self.failed_stages
        # R446-C1: a POLICY_STOP is the adaptive orchestration layer's
        # honest halt (directive §5: "Stop early if problem existence
        # cannot be established"). It is a THIRD terminal class —
        # neither a premise-incoherence verdict (the premise is
        # coherent) nor a mechanism-generation failure (nothing was
        # attempted) nor a scientific rejection (no candidate existed
        # to reject, Art. LXI discipline applied forward: refusing
        # compute is not adjudicating it).
        policy_stop = any(
            str(v).startswith("POLICY_STOP:")
            for v in self.failed_stages.values())
        status = eps.get("final_status")
        # R514: the starvation verdict is read ONCE here (pure helper,
        # no side effects) so the terminal branch below and the
        # admission gate cannot disagree (one authority, Art. X).
        _starved = stage_entry.mechanism_starved(self.env)
        if premise_reject:
            # R394 s6: the REQUIRED outcome — a self-explaining terminal
            # state. 'MALFORMED_OR_FALSE_PREMISE' is NOT a REJECTED
            # candidate (nothing was synthesized — no mechanism exists
            # to kill) and is NOT negative knowledge (no cemetery entry).
            status = "MALFORMED_OR_FALSE_PREMISE"
            reason = ("the problem's premise is physically/scientifically "
                      f"incoherent: {self.failed_stages.get('PREMISE_GATE', '')[:300]}")
        elif policy_stop:
            status = "PROBLEM_EXISTENCE_UNESTABLISHED"
            reason = ("the adaptive stage policy stopped the run before "
                      "candidate generation: the frozen evidence does "
                      "not establish the problem's existence, so "
                      "mechanism optimization would solve an unverified "
                      "problem (Art. XX; directive §5 weak-premise "
                      "stop). This is not a scientific rejection and "
                      "not negative knowledge — the recorded reason: "
                      + "; ".join(
                          str(v) for v in self.failed_stages.values()
                          if str(v).startswith("POLICY_STOP:"))[:300])
        elif self._capability_blocked is not None:
            # R455-LEAN-1 §2: the pre-retrieval capability gate fired —
            # the run spent ZERO retrieval calls and zero downstream
            # compute because the synthesis route is guaranteed
            # degraded. The terminal is a RUN_BLOCKED_* family member:
            # infrastructure class, resumable on a capable route, NEVER
            # a scientific verdict (Art. LXI) — and distinct from
            # RUN_BLOCKED_TRANSPORT (the route may be perfectly
            # healthy; the CAPABILITY class is what is missing, the
            # audit's typed-reason discipline).
            status = "RUN_BLOCKED_CAPABILITY"
            reason = ("the synthesis route can only serve the STRONG "
                      "request via CHEAP_EMERGENCY_FALLBACK (no "
                      "reachable rung declares STRONG) — retrieval "
                      "and downstream compute were refused BEFORE "
                      "spending (R455-LEAN-1 §2: no reasoning, no "
                      "spend). Your problem is saved and resumable on "
                      "a capable route; this is an infrastructure "
                      "class state, never a scientific rejection "
                      "(Art. LXI)")
        elif _starved is not None:
            # R514 (Art. LXXXIV): fewer than 2 materially distinct
            # mechanisms — the run is MECHANISM_STARVED, not
            # INVENTION_REQUIRES_EXPERIMENT (the former means the
            # system generated nothing worth attacking; the latter
            # means it invented something but could not test it).
            # COLLISION/ATTACK recorded SKIPPED_ADMISSION /
            # MINIMUM_DIVERSITY above, so no attack/contradiction/
            # experiment results travel as discovery evidence.
            # Resume-safe (the persisted mechanism-space envelope is
            # restored by _restore_progress).
            status = "MECHANISM_STARVED"
            reason = ("the mechanism-space distinctness adjudication "
                      f"counts {_starved['n_distinct']} materially "
                      "distinct mechanism(s) (< 2, "
                      f"{_starved.get('instrument_version')}) — the run "
                      "generated nothing worth attacking (Art. LXXXIV, "
                      "R514)")
        elif not synthesis_ok:
            # R416 honest-cause fix: a SYNTHESIZE stage failure means the
            # mechanism GENERATION failed BEFORE any candidate existed.
            # The old code stamped this REJECTED, and the product surface
            # then told the user "the adversarial chain found the idea not
            # defensible enough" — a chain that never ran against a
            # candidate that never existed (Art. LXI: a generation
            # failure is not a scientific rejection). The typed status
            # says exactly what happened; the downstream evolution
            # pipeline (R416 Phase C) then produces the mandatory
            # baseline architecture for this run.
            status = "MECHANISM_GENERATION_FAILED"
            reason = ("the evidence-bound mechanism synthesis failed "
                      "before any candidate existed — no adversarial "
                      "challenge ran and nothing was rejected; the "
                      "actual stage failure: "
                      f"{self.failed_stages.get('SYNTHESIZE','')[:300]}")
        elif status:
            reason = eps.get("reason", "")
        else:
            status = "UNKNOWN"
            reason = "classification stage did not produce a final status"
        premise = self.env.premise_gate or {}
        return {
            "run_id": self.run_id,
            "problem_id": self.problem_id,
            "device": self.problem.get("device"),
            "final_status": status,
            # R455-LEAN-1 §2: the typed capability-gate refusal travels
            # on the canonical state (None when the gate did not fire)
            "capability_gate": self._capability_blocked,
            "epistemic_state": eps.get("epistemic_state",
                                       eps.get("state", "OBSERVED")),
            "reason": reason,
            "premise_verdict": premise.get("verdict"),
            "premise_explanation": premise.get("explanation"),
            "evidence_verified": bool((self.env.adjudication or {})
                                      .get("evidence_verification", {})
                                      .get("verified", False)),
            "evidence_classification_counts": (self.env.evidence_classification or {}).get("counts"),
            "prior_art_status": self.env.prior_art.get("prior_art_status"),
            "collision_novelty_risk": self.env.collision_results.get("novelty_risk"),
            "collision_search_execution": (self.env.collision_results.get(
                "differentiation_resolution", {}) or {}).get("search_execution"),
            "adversarial_overall": self.env.attack_results.get("overall"),
            "adjudication_verdict": (self.env.adjudication.get("council") or {})
                                    .get("verdict"),
            "ranking_score": self.env.ranking.get("score"),
            "next_best_action": ((self.env.next_best_action.get("selected_best") or {})
                                 .get("description")),
            "failed_stages": self.failed_stages,
            "final_envelope_hash": self.env.envelope_hash(),
            # R540: the three distinct completion states — the contract's
            # success-state semantics. PIPELINE_COMPLETED (the loop ran to
            # the tail — this final_state record is the marker),
            # DISCOVERY_COMPLETED (an admissible ranked survivor exists,
            # i.e. the discovery verdict is NOT a scientific/infrastructure
            # non-survivor state), TECHNOLOGY_PACKAGE_COMPLETED (the
            # survivor was compiled into a complete technology package).
            # NEVER collapsed into one COMPLETE word: a run that merely
            # finished execution but has no admissible survivor is not a
            # finished discovery.
            "completion_states": self._completion_states(),
            "code_commit": _git_head(),
            "timestamp": utc_now(),
        }

    # ------------------------------------------------------------------
    # R416: THE CAUSAL EVOLUTION PIPELINE (operator directive
    # honest-causes-evolution-v1, Phases C-G)
    # ------------------------------------------------------------------
    def _evolution_pipeline(self, run_ctx: Dict[str, Any],
                            final: Dict[str, Any]) -> Dict[str, Any]:
        """Every valid query ends with at least one invention
        architecture; killed generations are diagnosed honestly and
        evolved through an explicit causal delta (30-year engine +
        frontier-to-laggard transfer); a surviving generation is
        packaged through the REAL package tail.

        Entry contract: called from run() ONLY when the standard path
        produced no package (SYNTHESIZE failed, or the gauntlet /
        adjudication rejected everything) and the premise is coherent.
        The GEN-1 record is derived from this run's own artifacts; the
        loop's re-evaluation uses the SAME gauntlet instruments the
        engine uses for grid/mechanism-space candidates (there is no
        second, weaker evaluator — Art. IV).

        Honesty contract (Constitution v2.1.0):
        - maturity is DERIVED from verification events (Art. LX)
        - generated content is AI_PROPOSED, never evidence (Art. VI)
        - infrastructure failure is typed, never a verdict (Art. LXI)
        - the current invention is presented with its true maturity,
          never softened into a survivor (Art. LXVIII)
        - fresh evidence per generation is a NEW versioned snapshot,
          never silently merged (Art. XLIV)
        - the information-gain stop rule: a generation whose diagnosis
          repeats the previous generation's cause stops the loop and
          says so (the evolution step did not resolve the diagnosed
          cause; a harder underlying constraint may exist)
        """
        from . import evolution as ev

        lineage_path = self.out / "INVENTION_LINEAGE.json"
        if lineage_path.exists():
            try:
                prior = json.loads(lineage_path.read_text(encoding="utf-8"))
                if prior.get("stop_reason") in (
                        "SURVIVOR_REACHED", "TRANSPORT_BLOCKED",
                        "INFORMATION_GAIN_ZERO", "BUDGET_EXHAUSTED",
                        "FALLBACK_GENERATION_FAILED"):
                    # resume-safe: a completed lineage is never re-run
                    # (Art. X: the persisted record is the authority);
                    # the resumed flag is persisted so the record on
                    # disk says the same thing as the return value
                    prior["resumed"] = True
                    prior["resumed_at"] = utc_now()
                    self._persist("INVENTION_LINEAGE.json", prior)
                    return prior
            except Exception:  # noqa: BLE001 — corrupt record -> redo
                pass

        budget = {
            "max_evolution_generations": ev.max_evolution_generations(),
            "engine_evolution_env": os.environ.get("ENGINE_EVOLUTION", "1"),
        }
        generations: List[Dict[str, Any]] = []
        stop_reason = None

        # ---------- GEN 1: from this run's own record -------------------
        gen1_path = self.out / "EVOLUTION_GEN_1.json"
        if gen1_path.exists():
            try:
                gen1 = json.loads(gen1_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                gen1 = None
        else:
            gen1 = None
        if gen1 is None:
            gen1 = self._evolution_gen1(final)
            if gen1 is not None:
                self._persist("EVOLUTION_GEN_1.json", gen1)
        if gen1 is None:
            # Phase C hard floor: even the fallback generation failed
            # (transport-class). Infrastructure, never a verdict.
            stop_reason = "FALLBACK_GENERATION_FAILED"
            summary = ev.lineage_summary(
                generations, stop_reason, self.run_id, budget)
            summary["final_state"] = dict(
                final, final_status="MECHANISM_GENERATION_FAILED",
                reason=("the mandatory baseline architecture could not "
                        "be generated (transport-class failure — Art. "
                        "LXI: infrastructure, never a scientific "
                        "rejection); the problem stays saved and "
                        "resumable"))
            self._persist("INVENTION_LINEAGE.json", summary)
            return summary
        generations.append(gen1)

        # ---------- the fallback baseline faces the gauntlet --------------
        # (Phase C/D sequence: the mandatory architecture is CREATED and
        # then CHALLENGED with the same instruments — baseline ->
        # challenge -> diagnosis -> evolution. Only the synthesis-path
        # GEN 1 carries its verdict from the run's own standard stages.)
        if gen1.get("origin") == "BASELINE_FALLBACK_GENERATION":
            gen1 = self._evolution_challenge_generation(
                gen1, self.env.evidence or [])
            self._persist("EVOLUTION_GEN_1.json", gen1)

        # ---------- the evolution loop (GEN 2..N) ------------------------
        survivor = gen1 if gen1.get("state") in (
            ev.INVENTION_SURVIVED, ev.INVENTION_REQUIRES_EXPERIMENT
        ) else None
        prev_cause: Optional[str] = (gen1.get("diagnosis") or {}).get("cause")
        gen_n = 1
        while (survivor is None and stop_reason is None
               and gen_n < budget["max_evolution_generations"] + 1):
            parent = generations[-1]
            diagnosis = ev.diagnose_parent(
                parent, self.out, self.failed_stages, final)
            cause = diagnosis.get("cause")
            if cause in (ev.CAUSE_PREMISE_INCOHERENT,):
                stop_reason = "PREMISE_INCOHERENT"
                parent["diagnosis"] = diagnosis
                break
            if cause == prev_cause:
                # information-gain stop rule: the previous evolution
                # step did NOT resolve the diagnosed cause. Honest
                # stop — burning more generations against the same
                # constraint is compute, not discovery (Art. LVI).
                parent["diagnosis"] = diagnosis
                stop_reason = "INFORMATION_GAIN_ZERO"
                parent["stop_note"] = (
                    "the evolution step did not resolve the diagnosed "
                    f"cause ({cause}); a harder underlying constraint "
                    "may exist — reported honestly, budget not burned")
                break
            parent["diagnosis"] = diagnosis
            prev_cause = cause

            gen_n += 1
            gen_path = self.out / f"EVOLUTION_GEN_{gen_n}.json"
            if gen_path.exists():
                try:
                    child = json.loads(gen_path.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    child = None
            else:
                child = None
            if child is None:
                child = self._evolution_generate_next(
                    parent, diagnosis, gen_n)
                if child is not None:
                    self._persist(f"EVOLUTION_GEN_{gen_n}.json", child)
            if child is None:
                # R450: distinguish a ground-gate REJECTION (a recorded
                # scientific decision — the direction was ungrounded and
                # the mutation refused) from a transport failure (an
                # infrastructure state); the stop reason is honest about
                # which one stopped the loop (Art. LXI)
                stop_reason = "TRANSPORT_BLOCKED"
                try:
                    from discovery_fabric.directional.loop import (
                        _load_hypotheses)
                    hyps = _load_hypotheses(self.out).get(
                        "hypotheses") or []
                    last = hyps[-1] if hyps else {}
                    if last.get("status") == "REJECTED":
                        stop_reason = "DIRECTION_REJECTED_BY_GROUND_GATE"
                    elif last.get("status") == \
                            "ABSENT_PROPOSAL_TRANSPORT":
                        stop_reason = "DIRECTIONAL_PROPOSAL_TRANSPORT"
                except Exception:  # noqa: BLE001 — stop-reason hygiene
                    pass
                parent["state"] = ev.INVENTION_EVOLVED
                break
            parent["state"] = ev.INVENTION_EVOLVED
            generations.append(child)
            if child.get("state") in (ev.INVENTION_SURVIVED,
                                      ev.INVENTION_REQUIRES_EXPERIMENT):
                survivor = child
                stop_reason = "SURVIVOR_REACHED"
                break

        if stop_reason is None:
            stop_reason = ("SURVIVOR_REACHED" if survivor
                           else "BUDGET_EXHAUSTED")

        # ---------- survivor -> the REAL package tail -------------------
        if survivor is not None and self.with_package:
            self._evolution_package_survivor(survivor, run_ctx)

        for g in generations:
            g["maturity"] = ev.maturity_for(g)
        summary = ev.lineage_summary(generations, stop_reason,
                                     self.run_id, budget)
        summary["resumed"] = False

        # the honest final_state for the whole run
        fs_status, fs_reason = self._evolution_final_status(
            summary, survivor)
        summary["final_state"] = dict(
            final, final_status=fs_status, reason=fs_reason,
            evolution={
                "n_generations": summary["n_generations"],
                "stop_reason": stop_reason,
                "current_invention": summary["current_invention"],
                "survivor_reached": summary["survivor_reached"],
            })
        # R444-D: the Article LII falsification contract travels with
        # the final state whenever it was assessed (a record, never an
        # assertion — Art. XV)
        if self._experiment_contract is not None:
            summary["final_state"]["experiment_contract"] = \
                self._experiment_contract
        self._persist("INVENTION_LINEAGE.json", summary)
        return summary

    # ------------------------------------------------------------------
    def _evolution_gen1(self, final: Dict[str, Any]) -> Optional[Dict]:
        """The GEN-1 record from this run's own artifacts: the
        evidence-bound synthesis candidate when it exists (challenge
        verdict = whatever the run recorded), else the mandatory
        fallback architecture (Phase C — GENERATED maturity)."""
        from . import evolution as ev
        mm = self.env.mechanism_map or {}
        run_id = self.run_id

        def _record(arch: Dict[str, Any], origin: str) -> Dict[str, Any]:
            gen: Dict[str, Any] = {
                "gen": 1,
                "invention_id": ev.new_invention_id(run_id, 1),
                "parent_id": None,
                "lineage": [ev.new_invention_id(run_id, 1)],
                "origin": origin,
                "architecture": {
                    "mechanism": arch.get("mechanism", ""),
                    "intervention": arch.get("intervention", ""),
                    "expected_effect": arch.get("expected_effect", ""),
                    "falsification_test":
                        arch.get("falsification_test", ""),
                },
                "state": ev.INVENTION_GENERATED,
                "maturity": ev.MATURITY_GENERATED,
                "challenge": {},
                "causal_delta": None,
                "change_delta": None,
                "reason_for_change": None,
                "fresh_evidence": None,
                "model": None,
                "artifacts": {},
            }
            return gen

        if mm.get("intervention"):
            gen = _record(mm, "BASELINE_SYNTHESIS")
            # challenge verdict from the run's own final state
            final_status = (final.get("final_status") or "").upper()
            adversarial = (self.env.attack_results or {}).get("overall")
            evidence_verified = bool(
                (self.env.adjudication or {})
                .get("evidence_verification", {}).get("verified", False))
            ph = (self.env.physics or {})
            physics_lifecycle = ph.get("lifecycle_verdict")
            killed = final_status in ("REJECTED",)
            # R452 (audit B1-engine-half, Art. LXI): the challenge
            # record carries the failure CLASS — a capability-failed
            # generation (model output contract) is NOT a scientific
            # kill; its kill_reason is the infrastructure reason and
            # its state stays the honest CHALLENGED/UNVERIFIED shape
            failure_class = final.get("failure_class") or (
                "INFRASTRUCTURE_CAPABILITY"
                if final_status == "INCOMPLETE_INFERENCE_FAILURE"
                else None)
            gen["challenge"] = {
                "physics_lifecycle": physics_lifecycle,
                "attack_overall": adversarial,
                "evidence_verified": evidence_verified,
                "killed": killed,
                "failure_class": failure_class,
                "kill_reason": (final.get("reason") or "")[:400],
                "final_status": final_status,
            }
            gen["evidence_verified"] = evidence_verified
            gen["state"] = (
                ev.INVENTION_SURVIVED if not killed and evidence_verified
                else ev.INVENTION_REJECTED if killed
                else ev.INVENTION_CHALLENGED)
            return gen

        # Phase C: the mandatory baseline architecture (honest fallback)
        synthesis_failure = self.failed_stages.get("SYNTHESIZE", "")
        arch = ev.generate_baseline_architecture(
            self.problem, self.env.evidence or [],
            synthesis_failure=synthesis_failure)
        if arch is None:
            return None
        gen = _record(arch, "BASELINE_FALLBACK_GENERATION")
        gen["generated_by"] = arch.get("generated_by")
        gen["challenge"] = {
            "killed": False,
            "not_yet_challenged": True,
            "note": ("the fallback architecture has not faced the "
                     "challenge gauntlet yet — the evolution loop "
                     "challenges it in generation 2's evaluation path"),
        }
        gen["state"] = ev.INVENTION_GENERATED
        return gen

    # ------------------------------------------------------------------
    def _evolution_generate_next(self, parent: Dict[str, Any],
                                 diagnosis: Dict[str, Any],
                                 gen_n: int) -> Optional[Dict[str, Any]]:
        """One evolution step: FRESH EVIDENCE retrieval (a NEW versioned
        snapshot — Art. XLIV) -> the causal-delta generation (30-year
        engine + frontier transfer) -> the REAL re-evaluation gauntlet
        (collision, spec, engineering spec, CAD per-generation geometry,
        physics gate, engineering attack, independent attack). A
        brand-new invention identity; the full lineage preserved.

        R449 Phase 9: the evidence-driven channel rides the SAME step —
        the gap queries derive from the diagnosis (what evidence would
        change the mechanism), the federated evidence-fabric retrieval
        serves them, and the causal delta carries the evidence binding
        (consumed custody ids). The EuropePMC fresh-evidence path stays
        byte-unchanged beside it; the two never merge silently (the
        snapshot records both channels separately).

        R450: the DIRECTIONAL loop — DIAGNOSIS -> DIRECTIONAL HYPOTHESIS
        (ground-gated; an ungrounded direction REJECTS the mutation,
        recorded, never executed) -> CONTROLLED MUTATION (the generation
        prompt EXECUTES the gated hypothesis) -> EVALUATION -> OBSERVATION
        -> CAUSAL UPDATE -> NEXT DIRECTION, all persisted as the run's
        IMPROVEMENT_TRAJECTORY.json + DIRECTIONAL_HYPOTHESES.json. The
        UNGUIDED control mode (ENGINE_EVOLUTION_MODE=UNGUIDED) strips
        the diagnosis AND the hypothesis from the prompt — the
        benchmark's honest baseline arm."""
        from . import evolution as ev
        # ---- fresh evidence (new snapshot, versioned) ------------------
        fresh = ev.retrieve_fresh_evidence(
            self.problem, parent.get("architecture") or {},
            snapshot_version=gen_n)
        fresh_items = fresh.get("items") or []

        # ---- R449: the evidence-driven evolution channel ----------------
        ef_evolution_record: Optional[Dict[str, Any]] = None
        ef_items: List[Dict[str, Any]] = []
        try:
            from discovery_fabric import evidence_fabric as _ef
            if _ef.enabled():
                from discovery_fabric.evidence_fabric import (
                    evolution_bridge as efeb)
                ef_items, ef_evolution_record = \
                    efeb.retrieve_evolution_evidence(
                        self.problem, diagnosis, parent, gen_n)
        except Exception as _ef_exc:  # noqa: BLE001 — infra, not verdict
            ef_evolution_record = {
                "loop_step": "EVIDENCE_DRIVEN_CAUSAL_EVOLUTION_RETRIEVAL",
                "state": "CHANNEL_ERROR",
                "reason": f"{type(_ef_exc).__name__}: {_ef_exc}"[:300],
                "note": "the evidence-fabric evolution channel failed; "
                        "the EuropePMC fresh-evidence path is unchanged "
                        "— an infrastructure state (Art. LXI)",
            }
        if ef_items:
            have = {i.get("id") for i in fresh_items}
            fresh_items = fresh_items + [
                i for i in ef_items if i.get("id") not in have]

        # ---- R450: DIAGNOSIS -> DIRECTIONAL HYPOTHESIS (ground gate) ----
        dir_mode = "LEGACY"
        d_hypothesis: Optional[Dict[str, Any]] = None
        try:
            from discovery_fabric import directional as _dir
            dir_mode = _dir.evolution_mode()
            if dir_mode == "DIRECTIONAL" and not _dir.directional_enabled():
                dir_mode = "LEGACY"
            if dir_mode == "DIRECTIONAL":
                failure_summary = str(
                    parent.get("failure_or_challenge")
                    or (parent.get("challenge") or {}).get("kill_reason")
                    or "the parent architecture lost its challenge "
                       "gauntlet")
                d_hypothesis = _dir.directional_step(
                    run_dir=self.out, problem=self.problem,
                    parent=parent, diagnosis=diagnosis,
                    failure_summary=failure_summary,
                    evidence_items=fresh_items, gen_n=gen_n)
                if d_hypothesis is None:
                    # the gate REJECTED the direction (or the proposal
                    # transport failed) — THE MUTATION NEVER EXECUTES
                    # (R450 §4); the loop records the abstention and
                    # this generation does not happen
                    return None
        except Exception as _dir_exc:  # noqa: BLE001 — infra, not verdict
            # the directional layer itself failed (infrastructure): the
            # LEGACY path continues, disclosed — never a silent second
            # engine (Art. IV/LXI)
            self._persist(f"DIRECTIONAL_LAYER_ERROR_gen-{gen_n}.json", {
                "error": f"{type(_dir_exc).__name__}: "
                         f"{_dir_exc}"[:300],
                "fallback": "LEGACY evolution (the directional layer is "
                            "infrastructure; its failure is recorded, "
                            "never a scientific verdict)"})
            dir_mode = "LEGACY"

        # ---- the causal-delta generation --------------------------------
        arch = ev.generate_evolved_architecture(
            self.problem, parent, diagnosis, fresh_items, gen_n,
            directional_hypothesis=d_hypothesis, mode=dir_mode)
        if arch is None:
            return None

        # ---- R450: the mutation record (directional or unguided) --------
        mutation_id = f"mut-{gen_n}-{(d_hypothesis or {}).get('hypothesis_id', 'unguided')}"
        if d_hypothesis is not None:
            d_hypothesis["mutation_id"] = mutation_id
            arch["served_direction"] = {
                "hypothesis_id": d_hypothesis.get("hypothesis_id"),
                "target_variable": d_hypothesis.get("target_variable"),
                "direction": d_hypothesis.get("direction"),
                "intervention_type":
                    d_hypothesis.get("intervention_type"),
            }

        # ---- R449: bind the causal delta to the evidence it consumed ---
        if ef_evolution_record is not None and arch.get("causal_delta"):
            try:
                from discovery_fabric.evidence_fabric import (
                    evolution_bridge as efeb)
                arch["causal_delta"] = efeb.bind_causal_delta_to_evidence(
                    arch["causal_delta"], ef_items, ef_evolution_record)
            except Exception:  # noqa: BLE001 — binding is annotation-only
                pass

        invention_id = ev.new_invention_id(self.run_id, gen_n)
        lineage = list(parent.get("lineage") or []) + [invention_id]
        gen: Dict[str, Any] = {
            "gen": gen_n,
            "invention_id": invention_id,
            "parent_id": parent.get("invention_id"),
            "lineage": lineage,
            "origin": "EVOLUTION_CAUSAL_DELTA",
            "architecture": {
                "mechanism": arch.get("mechanism", ""),
                "intervention": arch.get("intervention", ""),
                "expected_effect": arch.get("expected_effect", ""),
                "falsification_test":
                    arch.get("falsification_test", ""),
            },
            "state": ev.INVENTION_GENERATED,
            "maturity": ev.MATURITY_GENERATED,
            "causal_delta": arch.get("causal_delta"),
            "change_delta": (arch.get("causal_delta") or {}).get(
                "causal_change", ""),
            "reason_for_change": (
                f"diagnosed cause {diagnosis.get('cause')}; "
                + ((arch.get("causal_delta") or {}).get(
                    "frontier_capability", "") or "frontier transfer"))[:200],
            "fresh_evidence": {
                "snapshot_version": fresh.get("snapshot_version"),
                "query": fresh.get("query"),
                "n_items": fresh.get("n_items"),
                "status": fresh.get("status"),
                "snapshot_hash": fresh.get("snapshot_hash"),
                "boundary": fresh.get("boundary"),
                "retrieved_at": fresh.get("retrieved_at"),
                # R449: the evidence-driven channel's own snapshot record
                # (separate channel, separately versioned — never merged
                # into the EuropePMC snapshot's numbers)
                "evidence_fabric_channel": ef_evolution_record,
            },
            "generated_by": arch.get("generated_by"),
            "challenge": {},
            "model": None,
            "artifacts": {},
        }
        gen = self._evolution_challenge_generation(gen, fresh_items,
                                                    parent)
        # ---- R450: EVALUATION -> OBSERVATION -> CAUSAL UPDATE ----------
        # the gauntlet has spoken; the directional layer records the
        # observation + causal update (the hypothesis's prediction vs
        # the recorded outcome) and appends the trajectory step. The
        # UNGUIDED arm records the observation WITHOUT a causal update
        # (the control's honest shape). Failures here are recorded,
        # never fatal to the generation itself (the gauntlet verdict is
        # the authority, not the trajectory bookkeeping).
        try:
            from discovery_fabric import directional as _dir
            gauntlet_result = dict(gen.get("challenge") or {})
            gauntlet_result.setdefault("killed", False)
            cand_id = str(gen.get("invention_id") or
                          parent.get("invention_id") or "")
            if d_hypothesis is not None:
                _dir.record_directional_outcome(
                    run_dir=self.out, hypothesis=d_hypothesis,
                    mutation_id=mutation_id,
                    gauntlet_result=gauntlet_result,
                    gen_n=gen_n, candidate_id=cand_id)
            elif dir_mode == "UNGUIDED":
                _dir.record_unguided_outcome(
                    run_dir=self.out, mutation_id=mutation_id,
                    gauntlet_result=gauntlet_result,
                    gen_n=gen_n, candidate_id=cand_id)
        except Exception as _obs_exc:  # noqa: BLE001 — bookkeeping only
            self._persist(f"DIRECTIONAL_OUTCOME_ERROR_gen-{gen_n}.json", {
                "error": f"{type(_obs_exc).__name__}: "
                         f"{_obs_exc}"[:300],
                "note": "the observation/causal-update recording failed; "
                        "the gauntlet verdict is unchanged (the "
                        "trajectory bookkeeping is not a verdict "
                        "authority)"})
        return gen

    # ------------------------------------------------------------------
    def _evolution_challenge_generation(self, gen: Dict[str, Any],
                                        fresh_items: List[Dict[str, Any]],
                                        parent: Optional[Dict] = None
                                        ) -> Dict[str, Any]:
        """The REAL re-evaluation gauntlet for ONE generation (the same
        instruments the engine uses for grid/mechanism-space candidates
        — no weaker path, Art. IV): env view + fresh collision ->
        invention spec -> engineering spec -> per-generation CAD ->
        physics gate -> engineering attack -> independent attack. Sets
        the generation's state/challenge/artifacts in place and returns
        it. Used by BOTH the fallback baseline (GEN 1, Phase C) and
        every evolved generation (GEN 2+)."""
        from . import evolution as ev
        from .engineering_attack import attack_engineering
        from .engineering_spec import build_engineering_spec
        from .invention_spec import build_invention_spec
        # (the same instruments the engine uses for grid/mechanism-space
        # candidates — no weaker path, Art. IV)
        gen_n = gen.get("gen") or 1
        invention_id = gen.get("invention_id")
        try:
            env_view = self._evolution_env_view(gen, fresh_items)
        except Exception as exc:  # noqa: BLE001 — recorded, not a kill
            gen["challenge"] = {
                "killed": False, "evaluation_error":
                    f"env view build failed: {type(exc).__name__}: {exc}"}
            gen["state"] = ev.INVENTION_CHALLENGED
            return gen
        run_ctx = {"run_id": self.run_id}
        from .engineering_attack import attack_engineering
        from .engineering_spec import build_engineering_spec
        from .invention_spec import build_invention_spec
        try:
            spec = build_invention_spec(env_view, run_ctx)
            spec = dict(spec, _evolution_candidate={
                "marker": "EVOLUTION_CAUSAL_DELTA_CANDIDATE",
                "generation": gen_n,
                "parent_invention_id": (parent or {}).get(
                    "invention_id"),
                "causal_delta_present": bool(gen.get("causal_delta")),
                "discovery_verification": (
                    "RE-EVALUATED through the standard gauntlet "
                    "(collision/spec/physics/attack) for this "
                    "generation; nothing inherited from the parent"),
            })
            self._persist(f"INVENTION_SPECIFICATION_gen-{gen_n}.json",
                          spec)
            eng1 = build_engineering_spec(spec, env_view, run_ctx)
            self._persist(f"ENGINEERING_SPECIFICATION_gen-{gen_n}.json",
                          eng1)
        except Exception as exc:  # noqa: BLE001 — honest error record
            gen["challenge"] = {
                "killed": False,
                "evaluation_error": (f"spec build failed: "
                                     f"{type(exc).__name__}: {exc}")[:300]}
            gen["state"] = ev.INVENTION_CHALLENGED
            return gen

        # per-generation geometry artifact (Phase H): CAD pass for THIS
        # generation, GLB lands at MODEL/model-00N.glb (honest
        # NOT_APPLICABLE when the invention is non-geometric — never
        # forced, never fake)
        try:
            self._evolution_geometry(gen_n, spec)
        except Exception as exc:  # noqa: BLE001 — recorded, never fatal
            gen["artifacts"]["geometry_error"] = \
                f"{type(exc).__name__}: {exc}"[:200]

        # physics gate (same instrument as the gauntlet)
        physics_lifecycle = None
        try:
            from .physics_gate import evaluate_candidate_physics
            eng1["physics_evaluation"] = evaluate_candidate_physics(
                spec, eng1, run_ctx)
            self._persist(f"ENGINEERING_SPECIFICATION_gen-{gen_n}.json",
                          eng1)
        except Exception as exc:  # noqa: BLE001 — disclosed, not a kill
            eng1["physics_evaluation"] = {
                "gate_version": "physics_gate/1.0.0",
                "error": f"{type(exc).__name__}: {exc}"[:300]}
        physics_lifecycle = _physics_lifecycle(
            eng1.get("physics_evaluation") or {})
        gen["challenge"]["physics_lifecycle"] = physics_lifecycle
        if physics_lifecycle == "PLAUSIBILITY_BOUND_VIOLATED":
            gen["challenge"].update({
                "killed": True, "kill_stage": "PHYSICS",
                "kill_reason": ("physics gate: the evolved architecture "
                                "violates a deterministic physical "
                                "bound")})
            gen["state"] = ev.INVENTION_REJECTED
            self._persist(f"PACKAGE_FAILED_gen-{gen_n}.json", {
                "stage": "PHYSICS", "generation": gen_n,
                "invention_id": invention_id,
                "reason": gen["challenge"]["kill_reason"]})
            return gen

        # engineering attack (same instrument as the gauntlet)
        attack1 = None
        try:
            attack1 = attack_engineering(spec, eng1, env_view)
            self._persist(f"ENGINEERING_ATTACK_gen-{gen_n}.json", attack1)
        except Exception as exc:  # noqa: BLE001 — honest error record
            gen["challenge"]["attack_error"] = \
                f"{type(exc).__name__}: {exc}"[:300]
        gen["challenge"]["attack_overall"] = (
            attack1 or {}).get("overall")
        if (attack1 or {}).get("overall") == "KILLED":
            gen["challenge"].update({
                "killed": True, "kill_stage": "ENGINEERING_ATTACK",
                "kill_reason": ("engineering attack KILLED the evolved "
                                "architecture"),
                "kill_basis": [i["basis"] for i in attack1["items"]
                               if i["verdict"] == "KILL"][:5]})
            gen["state"] = ev.INVENTION_REJECTED
            self._persist(f"PACKAGE_FAILED_gen-{gen_n}.json", {
                "stage": "ENGINEERING_ATTACK", "generation": gen_n,
                "invention_id": invention_id,
                "reason": gen["challenge"]["kill_reason"],
                "kill_basis": gen["challenge"]["kill_basis"]})
            return gen

        # independent adversarial attack (separate context/provider —
        # the same R401 Phase-6 instrument, ATTACK_INCOMPLETE never
        # kills — Art. XXIX)
        indep = None
        try:
            from .independent_attack import independent_attack
            generator_provider = ((gen.get("generated_by") or {})
                                   .get("provider"))
            indep = independent_attack(
                {"candidate_id": invention_id,
                 "mechanism": gen["architecture"]["mechanism"],
                 "intervention": gen["architecture"]["intervention"],
                 "predicted_effect":
                     gen["architecture"]["expected_effect"],
                 "testable_prediction":
                     gen["architecture"]["falsification_test"],
                 "novel_design_variable": (gen.get("causal_delta") or {})
                     .get("causal_change", ""),
                 "known_failure_modes": [], "constraint_set": {}},
                self.problem, fresh_items or (self.env.evidence or []),
                generator_provider)
            self._persist(f"INDEPENDENT_ATTACK_gen-{gen_n}.json", indep)
        except Exception as exc:  # noqa: BLE001 — recorded
            indep = {"state": "ATTACK_INCOMPLETE",
                     "overall": "ATTACK_INCOMPLETE",
                     "error": f"{type(exc).__name__}: {exc}"[:300]}
        gen["challenge"]["independent_attack"] = (
            indep or {}).get("overall")
        # R417 attacker-calibration gate (Art. L): same rule as the
        # standard gauntlet — the measured-unselective instrument's
        # KILL cannot terminate a generation; it becomes an
        # ESCALATED_OBJECTION (objection + basis preserved verbatim,
        # measured state carried). The RAW record is persisted above
        # unmodified; the gate reclassifies the consumed copy.
        if indep:
            from .attacker_calibration import apply_at_consumption
            indep = apply_at_consumption(indep)
            gen["challenge"]["independent_attack"] = indep.get("overall")
        if (indep or {}).get("overall") == "KILLED":
            gen["challenge"].update({
                "killed": True, "kill_stage": "INDEPENDENT_ATTACK",
                "kill_reason": ("the independent attacker produced a "
                                "validated KILL on the evolved "
                                "architecture")})
            gen["state"] = ev.INVENTION_REJECTED
            self._persist(f"PACKAGE_FAILED_gen-{gen_n}.json", {
                "stage": "INDEPENDENT_ATTACK", "generation": gen_n,
                "invention_id": invention_id,
                "reason": gen["challenge"]["kill_reason"],
                "independence_mode": (indep or {}).get(
                    "independence_mode")})
            return gen
        if (indep or {}).get("attack_outcome") == "ESCALATED_OBJECTION":
            # the generation survives the challenge WITH the preserved
            # objection attached — surfaced in the lineage record, the
            # narrative, and the product surface (never hidden, never
            # executed as a death)
            gen["challenge"]["escalated_objection"] = {
                "preserved_objections":
                    indep.get("preserved_objections"),
                "calibration_state":
                    (indep.get("escalation") or {}).get(
                        "calibration_state"),
                "measured": (indep.get("escalation") or {}).get(
                    "measured"),
                "note": ("the independent attack KILLED this "
                         "architecture, but the instrument is measured "
                         "NOT_CALIBRATED (FPR 1.0 on sealed known-good "
                         "mechanisms): the objection is preserved and "
                         "escalated, not executed (Art. L)")}
            self._persist(
                f"INDEPENDENT_ATTACK_ESCALATED_gen-{gen_n}.json",
                {"generation": gen_n, "invention_id": invention_id,
                 "escalation": indep.get("escalation"),
                 "preserved_objections":
                     indep.get("preserved_objections")})

        # survived the re-evaluation gauntlet
        evidence_verified = bool(
            (self.env.adjudication or {})
            .get("evidence_verification", {}).get("verified", False))
        gen["evidence_verified"] = evidence_verified and \
            bool(fresh_items)
        # R452 (external audit B1, Art. XXVIII): passing the attack
        # gauntlet is not evidence verification. A generation whose
        # evidence was never verified is NOT a survivor — it is
        # INVENTION_CHALLENGED (alive, unverified, never a rejection —
        # Art. LXI). The measured defect: gen 2 was marked
        # survived=True unconditionally here, promoted to
        # EVOLVED_INVENTION_CANDIDATE, rendered, and packaged while its
        # evidence verification had failed on a capability class.
        if gen["evidence_verified"]:
            gen["challenge"]["killed"] = False
            gen["challenge"]["survived"] = True
            gen["state"] = ev.INVENTION_REQUIRES_EXPERIMENT
        else:
            gen["challenge"]["killed"] = False
            gen["challenge"]["survived"] = False
            gen["challenge"]["evidence_verification_state"] = \
                "EVALUATED_FAILED_CAPABILITY"
            gen["challenge"]["note"] = (
                "the generation passed the attack gauntlet but its "
                "evidence was never verified — it is NOT a survivor "
                "and is NOT rejected; it stays challenge-pending "
                "(Art. XXVIII: promotion requires evidence; Art. LXI: "
                "a capability failure is not a scientific verdict)")
            gen["state"] = ev.INVENTION_CHALLENGED
        gen["artifacts"]["invention_spec"] = \
            f"INVENTION_SPECIFICATION_gen-{gen_n}.json"
        gen["artifacts"]["engineering_spec"] = \
            f"ENGINEERING_SPECIFICATION_gen-{gen_n}.json"
        # carry the survivor artifacts for the package tail
        gen["_survivor_spec"] = spec
        gen["_survivor_eng"] = eng1
        gen["_survivor_env"] = env_view
        return gen

    # ------------------------------------------------------------------
    def _evolution_env_view(self, gen: Dict[str, Any],
                            fresh_items: List[Dict[str, Any]]):
        """A Candidate env view for one evolution generation — the SAME
        construction the gauntlet uses for grid candidates (mechanism
        map swap + a FRESH per-candidate collision run; inherited art
        is never silently reused — R376 rule) with the fresh-evidence
        snapshot attached as the generation's own evidence context."""
        from .candidate import Candidate
        d = self.env.to_dict()
        arch = gen.get("architecture") or {}
        mm = dict(d.get("mechanism_map") or {})
        mm.update({
            "mechanism": arch.get("mechanism", ""),
            "intervention": arch.get("intervention", ""),
            "expected_effect": arch.get("expected_effect", ""),
            "falsification_test": arch.get("falsification_test", ""),
            "raw_candidate": {
                "candidate_id": gen.get("invention_id"),
                "mechanism": arch.get("mechanism", ""),
                "intervention": arch.get("intervention", ""),
                "expected_effect": arch.get("expected_effect", ""),
                "falsification_test": arch.get("falsification_test", ""),
                "evolution_generation": gen.get("gen"),
            },
        })
        d["mechanism_map"] = mm
        # fresh collision for THIS mechanism (R376: never inherit the
        # parent's collision results)
        collision, coll_err = None, None
        try:
            from .prior_art_v2_bridge import candidate_collision
            collision = candidate_collision(mm, self.problem)
        except Exception as exc:  # noqa: BLE001 — honest record
            coll_err = f"{type(exc).__name__}: {exc}"
        if collision is not None:
            d["collision_results"] = collision["collision"]
            d["prior_art"] = collision["prior_art"]
        else:
            d["collision_results"] = {
                "strategy": "mechanism-centered multi-query (R376)",
                "collision_rerun_error": coll_err,
                "novelty_risk": "UNRESOLVED_INSUFFICIENT_EVIDENCE",
                "differentiation_resolution": {
                    "state": "UNRESOLVED_INSUFFICIENT_EVIDENCE",
                    "epistemic_class": "SEARCH_RESULT",
                    "reason": f"per-generation collision re-run failed: "
                              f"{coll_err}",
                    "constitutional_limitation":
                        "unknown stays unknown (Art. XXV)"},
                "nearest_prior_art": [],
            }
            d["prior_art"] = {
                "prior_art_status": "UNRESOLVED_INSUFFICIENT_EVIDENCE",
                "differentiation_resolution":
                    d["collision_results"]["differentiation_resolution"],
                "state_vocabulary": "collision_resolution R376"}
        if fresh_items:
            d["evidence"] = fresh_items
        return Candidate.from_dict(d)

    # ------------------------------------------------------------------
    def _evolution_geometry(self, gen_n: int, spec: Dict[str, Any]) -> None:
        """Phase H: the per-generation geometry artifact. The CAD pass
        runs for THIS generation into three_d/gen-N; the GLB derivative
        is copied to MODEL/model-00N.glb (the directive's naming).
        NOT_APPLICABLE for non-geometric inventions is honest — never
        forced, never fake. A build failure records the failure and
        proceeds (the candidate never dies here — R380 rule)."""
        import shutil
        from .cad_pipeline import run_cad_pass
        out_dir = str(self.out / "three_d" / f"gen-{gen_n:03d}")
        try:
            _, ledger = run_cad_pass(
                dict(spec), out_dir=out_dir,
                provider=os.environ.get("ENGINE_CAD_PROVIDER") or None,
                allow_llm=os.environ.get("ENGINE_CAD_LLM", "1") != "0")
            self._persist(f"CAD_PIPELINE_LEDGER_gen-{gen_n}.json", ledger)
        except Exception as exc:  # noqa: BLE001 — honest degradation
            self._persist(f"CAD_PIPELINE_LEDGER_gen-{gen_n}.json", {
                "stage": "CAD_PIPELINE_PASS", "status": "ERROR",
                "error": f"{type(exc).__name__}: {exc}"[:300]})
            return
        model_dir = self.out / "MODEL"
        model_dir.mkdir(parents=True, exist_ok=True)
        dst = model_dir / f"model-{gen_n:03d}.glb"
        glbs = sorted(Path(out_dir).glob("*.glb")) if \
            Path(out_dir).exists() else []
        if glbs and not dst.exists():
            shutil.copyfile(str(glbs[0]), str(dst))

    # ------------------------------------------------------------------
    def _evolution_package_survivor(self, survivor: Dict[str, Any],
                                    run_ctx: Dict[str, Any]) -> None:
        """The evolution survivor's post-run tail: geometry + identity
        persistence. R440.2: the BUYER PACKAGE is no longer generated
        here — the canonical package compiler (invoked post-run by the
        bridge gate) compiles from the FINAL state this method persists
        (INVENTION_SPECIFICATION.json / ENGINEERING_SPECIFICATION.json /
        DECISIVE_EXPERIMENT.json below are exactly what the compiler
        reads; the package records the final invention hash and the
        quality gate reconciles it).
        The R378/R379 improvement passes are NOT re-run here (the
        evolution loop IS the mutation engine on this path — diagnose ->
        causal change -> re-evaluate; the deviation is recorded, never
        silent)."""
        import os as _os
        spec = survivor.pop("_survivor_spec", None)
        eng = survivor.pop("_survivor_eng", None)
        env_view = survivor.pop("_survivor_env", None)
        if not (spec and eng and env_view is not None):
            self._persist("EVOLUTION_PACKAGE_SKIPPED.json", {
                "reason": ("survivor artifacts unavailable (resumed run "
                           "without in-memory spec/eng); the run's "
                           "epistemic record is complete; re-run the "
                           "session for a fresh package path"),
                "generation": survivor.get("gen")})
            return
        gen_n = survivor.get("gen")
        try:
            # per-generation geometry already built in the gauntlet;
            # ensure the survivor's own MODEL entry exists
            self._evolution_geometry(gen_n, spec)
            invention_id = (spec.get("invention_id") or {}).get("value")
            if self.package_number is None:
                from .package_registry import allocate
                row = allocate(
                    invention_id, self.run_id,
                    parent_invention_id=survivor.get("parent_id"),
                    registry_path=self.package_registry_path)
                pkg_number = row["portfolio_number"]
                run_ctx = dict(run_ctx, package_registry_row=row)
            else:
                pkg_number = self.package_number
            eng = dict(eng, engineering_attack_summary={
                "attack": "ENGINEERING_ATTACK (evolution re-evaluation)",
                "overall": (survivor.get("challenge") or {}).get(
                    "attack_overall"),
                "attack_record": f"ENGINEERING_ATTACK_gen-{gen_n}.json",
                "independent_attack_record":
                    f"INDEPENDENT_ATTACK_gen-{gen_n}.json",
                "evolution_generation": gen_n,
                "improvement_passes": (
                    "NOT_RE_RUN_FOR_EVOLUTION_SURVIVORS — the evolution "
                    "loop (diagnose -> causal change -> re-evaluate) is "
                    "the mutation engine on this path (R416); disclosed, "
                    "never silent"),
            })
            self._spec, self._eng = spec, eng
            self._chosen_env = env_view
            self._persist("INVENTION_SPECIFICATION.json", spec)
            self._persist("ENGINEERING_SPECIFICATION.json", eng)
            from .experiment_selector import select_decisive_experiment
            self._persist("DECISIVE_EXPERIMENT.json",
                          select_decisive_experiment(env_view))
            # R440.2: package deferred — the bridge-gate compiler reads
            # the FINAL artifacts persisted above (never a pre-evolution
            # snapshot); the deferral is recorded, never silent.
            self._persist("PACKAGE_DEFERRED.json", {
                "schema": "R440_PACKAGE_DEFERRED/1.0",
                "run_id": self.run_id,
                "allocated_portfolio_number": pkg_number,
                "invention_id": invention_id,
                "evolution_generation": gen_n,
                "deferred_to": ("CANONICAL_PACKAGE_COMPILER (post-"
                                "evolution, final state; R440.2)"),
                "recorded_at": utc_now(),
            })
        except Exception as exc:  # noqa: BLE001 — explicit, never fabricated
            self.package_failure = (
                f"evolution package tail: {type(exc).__name__}: {exc}")
            self._persist("PACKAGE_FAILED.json", {
                "stage": "EVOLUTION_PACKAGE_TAIL",
                "generation": survivor.get("gen"),
                "error": self.package_failure,
                "timestamp": utc_now()})

    # ------------------------------------------------------------------
    def _evolution_final_status(self, summary: Dict[str, Any],
                                survivor: Optional[Dict[str, Any]]
                                ) -> tuple:
        """The honest run-level final_status after evolution.

        R443 / TSC-008: the status word may not outrun the run's own
        records (Art. XXVIII). A surviving BASELINE FALLBACK generation
        (the synthesis path failed; the mandatory baseline was created,
        challenged, and survived; 0 evolution generations; no causal
        delta) is presented as INVENTION_REQUIRES_EXPERIMENT — the
        useful idea is preserved, never rejected, and never dressed as
        EVOLVED. Only a genuine evolved lineage (a generation beyond
        the baseline with a recorded causal delta) earns
        EVOLVED_INVENTION_CANDIDATE.

        R444-D: an evolved lineage whose experiment contract does not
        state a FALSIFICATION_THRESHOLD (the experimental outcome that
        kills the mechanism — Art. LII) ALSO presents as
        INVENTION_REQUIRES_EXPERIMENT. The evolution record stays in
        the lineage (the evolution axis is honest); the package-level
        status is the experiment axis, and a package that cannot answer
        'what would kill this mechanism' is not presented as a fully
        defensible technical opportunity."""
        from .state_integrity import (
            FALLBACK_PRESENTATION_STATUS, falsification_contract_status,
            honest_fallback_status)
        package_complete = bool(
            self.package_report is not None
            and self.package_report.get("complete"))
        status, reason = honest_fallback_status(
            survivor, summary, package_complete=package_complete)
        if status is None:
            n = summary.get("n_generations") or 0
            current = summary.get("current_invention") or {}
            return ("INVENTION_UNDER_DEVELOPMENT",
                    f"{n} architecture generations explored; the current "
                    f"invention (GEN {current.get('gen')}) is presented "
                    f"with maturity {current.get('maturity')} — none yet "
                    f"survived the full challenge gauntlet; stop reason: "
                    f"{summary.get('stop_reason')}")
        # R444-D — the falsification-contract gate on the package-level
        # presentation: a status that presents the invention as a
        # defensible technical opportunity requires the kill answer.
        if status == "EVOLVED_INVENTION_CANDIDATE":
            from .experiment_selector import article_lii_contract
            contract = article_lii_contract(
                self.env,
                survivor_architecture=(survivor or {}).get(
                    "architecture") or {})
            cstat = falsification_contract_status(contract)
            self._experiment_contract = {
                "contract": contract,
                "status": cstat,
            }
            if not cstat["falsification_threshold_answered"]:
                status = FALLBACK_PRESENTATION_STATUS
                reason = (
                    reason
                    + "; R444-D: the experiment contract does not state "
                    "an experimental outcome that kills the mechanism "
                    "(FALSIFICATION_THRESHOLD null/UNKNOWN — Art. LII), "
                    "so the package presents as requiring its decisive "
                    "experiment, never as a fully defensible technical "
                    "opportunity; unknown contract fields: "
                    + ", ".join(sorted(
                        cstat["unknown_fields"].keys())))
        return (status, reason)

    # ------------------------------------------------------------------
    def _cemetery_update(self, final: Dict[str, Any]):
        """Append-only negative knowledge on final KILL/REJECT (D9 output).

        2026-08-30 chain fix (Art. XXXI defect memory): this path
        previously called the dataclass round-trip writer, which
        re-serialized EVERY entry — destroying chain
        fields, R374 pathway blocks and history fields, silently
        disabling deletion detection (caught by the R374 append-only
        test after 5 MVP UI kills unchained the file). Appends now go
        through append_entries_to_cemetery_file() (byte-preserving,
        flock-serialized, chain-maintaining).
        """
        try:
            import importlib
            mc = importlib.import_module("orchestrator.mechanism_cemetery")
            mm = self.env.mechanism_map or {}
            entry = mc.CemeteryEntry(
                entry_id=f"cem:engrun:{sha256_obj(self.run_id)[:10]}",
                territory_id=self.problem_id,
                mechanism_name=(mm.get("intervention") or "unnamed")[:120],
                proposed_version="engine-run-v1",
                killed_at_version="engine-run-v1",
                kill_reason=(final.get("reason") or "unspecified")[:300],
                what_was_proposed=(mm.get("mechanism") or "")[:300],
                why_it_failed=(final.get("reason") or "")[:300],
                reusable_lesson="see kill_reason; attack/collision artifacts in run dir",
                what_to_avoid=(self.env.collision_results or {})
                               .get("novelty_risk", "unresolved prior art")[:200],
                evidence_sources=[e for e in (self.env.evidence_ids or [])[:3]],
                epistemic_class="FAILURE_LESSON")
            mc.append_entries_to_cemetery_file([entry])
            self._persist("cemetery_update.json",
                          {"appended": asdict_ok(entry),
                           "total_entries": len(mc.load_cemetery()),
                           "append_only": True})
        except Exception as exc:  # noqa: BLE001 - recorded, never fatal
            self._persist("cemetery_update.json",
                          {"error": f"{type(exc).__name__}: {exc}",
                           "appended": False})


def _physics_lifecycle(physics_evaluation: Dict[str, Any]) -> str:
    """Derive the LIFECYCLE verdict from a physics_evaluation block
    (R397 Phase 2 vocabulary). One authority — the mapping rules are
    pinned by tests/test_r397_physics_stage.py so the stage and the
    gauntlet cannot drift apart (Art. X).

    Returns one of:
      MECHANISM_NOT_SIMULATABLE — non-representable domain or no
        comparison possible (honest refusal; the candidate proceeds,
        the release discloses)
      PLAUSIBILITY_BOUND_VIOLATED — killed before simulation
      BEATS_BASELINE / DOES_NOT_BEAT_BASELINE / INCONCLUSIVE — the
        baseline comparison outcome
      INCONCLUSIVE is also the conservative default for gate errors
        (never a silent pass — Art. IV/XXV). An EMPTY or non-dict
        evaluation is MECHANISM_NOT_SIMULATABLE: no physics evidence
        exists at all, so no physics claim is possible (never silently
        INCONCLUSIVE — a missing evaluation and an executed-but-
        inconclusive one are different epistemic states)."""
    if not isinstance(physics_evaluation, dict) or not physics_evaluation:
        return "MECHANISM_NOT_SIMULATABLE"
    if physics_evaluation.get("error"):
        return "INCONCLUSIVE"
    if physics_evaluation.get("plausibility_gate", {}).get(
            "status") == "PLAUSIBILITY_BOUND_VIOLATED":
        return "PLAUSIBILITY_BOUND_VIOLATED"
    if physics_evaluation.get("applicable") is False:
        return "MECHANISM_NOT_SIMULATABLE"
    outcome = ((physics_evaluation.get("baseline_comparison") or {})
               .get("outcome"))
    if outcome in ("BEATS_BASELINE", "DOES_NOT_BEAT_BASELINE"):
        return outcome
    return "INCONCLUSIVE"


def asdict_ok(obj) -> Dict[str, Any]:
    from dataclasses import asdict, is_dataclass
    if is_dataclass(obj):
        return asdict(obj)
    return {"repr": repr(obj)[:300]}


def _git_head() -> str:
    import subprocess
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(REPO_ROOT), text=True).strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def main():
    ap = argparse.ArgumentParser(description="Integrated discovery engine (D6)")
    ap.add_argument("--problem-json", help="path to problem json")
    ap.add_argument("--problem-id", help="id from a2.run.PROBLEM_MANIFEST (p01..p10)")
    ap.add_argument("--out", default=None, help="run output dir")
    ap.add_argument("--disable", default="", help="comma-separated stages to disable (for D10 ablation tests)")
    ap.add_argument("--no-package", action="store_true",
                    help="TEST-ONLY opt-out of the automatic survivor->package "
                         "pipeline (production mode ALWAYS generates the "
                         "package; Directive 1)")
    ap.add_argument("--resume", action="store_true",
                    help="resume an interrupted run from its persisted "
                         "stage snapshots (completed stages are NOT re-run)")
    ap.add_argument("--package-registry", default=None,
                    help="redirect the PACKAGE_ID_REGISTRY path (sandbox/"
                         "testing only; production uses the canonical "
                         "registry — CEO A1 forbids hardcoded numbers)")
    ap.add_argument("--run-id", default=None,
                    help="R451-C1.3: pin the run identity (the routing "
                         "ledger isolates THIS run's calls by run_id — "
                         "no time-window inference). The production "
                         "worker derives it from the session; drivers "
                         "pass it explicitly.")
    ap.add_argument("--session-id", default=None,
                    help="R451-C1.3: the owning session id (production: "
                         "the ts_ session; CLI drivers may pin a label)")
    args = ap.parse_args()

    problem: Dict[str, Any]
    if args.problem_json:
        problem = json.loads(Path(args.problem_json).read_text(encoding="utf-8"))
    elif args.problem_id:
        import importlib
        a2run = importlib.import_module("discovery_fabric.a2.run")
        problem = a2run.get_problem(args.problem_id)
        if problem is None:
            raise SystemExit(f"unknown problem id: {args.problem_id}")
    else:
        raise SystemExit("provide --problem-json or --problem-id")

    disabled = [s for s in args.disable.split(",") if s]
    if args.resume:
        if not args.out:
            raise SystemExit("--resume requires --out <run dir>")
        run = EngineRun.from_run_dir(args.out,
                                     with_package=not args.no_package,
                                     package_registry_path=args.package_registry,
                                     run_id=args.run_id,
                                     session_id=args.session_id)
    else:
        out = args.out or str(REPO_ROOT / "ENGINE_RUNS"
                              / f"{problem.get('problem_id','custom')}_{utc_now()[:19].replace(':','')}")
        run = EngineRun(problem, out, disabled_stages=disabled,
                        with_package=not args.no_package,
                        package_registry_path=args.package_registry,
                        run_id=args.run_id,
                        session_id=args.session_id)
    manifest = run.run()
    print(canonical_json(manifest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
