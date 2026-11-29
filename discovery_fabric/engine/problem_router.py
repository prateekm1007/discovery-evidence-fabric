"""discovery_fabric/engine/problem_router.py — R195 SHIP + R201s2
PHYSICS-BINDING ROLE GATE: every problem class routes to best-of-N +
the deterministic verifier (4 calls, ZERO LLM-critic calls), and a
champion that wants the genuine-win ROLE must additionally pass the
deterministic physics-binding chain (2.2.0). Supersedes
problem_router/2.1.0 (best-of-N + deterministic verifier, 4 calls —
the recipe and call budget are unchanged; 2.2.0 adds a ROLE gate on
top, never a new admission gate on candidates).

TWO MEASURED RETIREMENTS ride this version:
  * critique+revise PRUNED — eval/r192s2_dir4_prune_verdict.json,
    21 paired items 2W/17T/2L, paired delta exactly 0.000, registered
    keep-rule (Wilson lower > 0) not met -> PRUNE;
  * the LLM error critic RETIRED — owner method-9 all-variant recompute
    (eval/r190s1_critic_calibration/r194, label set v1.2.0): checklist
    TP39/FP9/TN0 (FP 1.0), R193 checklist 0.889, decomposition 0.800,
    union 1.0 — no variant clears FP<=0.25, the guards worsened FP.
    Its calibration bytes are frozen under the git tag
    offline-llm-critic-r194 as OFFLINE RESEARCH (never rewritten); the
    production selection path makes no LLM-critic call.
The deterministic verifier stays ON for every route (never a cost
lever). The byte-derived basis for the earlier kill is
eval/r183_kill_decision.json.

THE MEASURED BASIS (V138 / r177s1 DIR-3 record, all numbers recomputed
from the committed pair bytes of eval/r175s3_dir3/ + eval/r175_compute_
matched/): on MITIGATION problems (question_type
"intervention-proposal", the f31e shape) the multi-stage exploration
grid adds no measured value — genuine novel-candidate wins 1/12 (8.3%,
one contradiction win), departure 0/12, dominance ties 7/12 (the
pipeline emitted the baseline's own answer), plain best-of-N wins
2/12; the compute-matched non-loss (0.75 win+tie CI[0.428,0.945]) is
achieved by the best-of-N + critique + revise recipe itself at the
same 6-call budget. THE R183 KILL EXTENDS THIS TO THE INVENTION CLASS
(eval/r183_kill_decision.json, independent recompute
eval/r183_collider_run/tally.json): genuine 4/12 (33.3%, Wilson CI lower
0.138), paired collider delta 0.0, 0 collision champions; from 4 wins
at n=12 even 12/12 remaining gives 16/24 < 17, so the >=17/24 gate is
mathematically unreachable. Both measured classes now ship best-of-N +
critique + revise + verifier.

WHAT THIS MODULE DOES (deterministic, zero LLM):
  * classify(problem) -> a typed ROUTE verdict from the problem's own
    declared question_type — the author's classification is AUTHORITY
    (never re-derived or second-guessed here; a wrong class is fixed
    at the corpus, not silently re-routed);
  * route_for_problem(problem) -> {"route": "CHEAP_ARM"|"ARCHITECTURE",
    "problem_class": ..., "basis": ...} with a typed fallback for
    unknown/missing question_type (CHEAP_ARM — after the R183 kill there
    is no architecture class left; the missing class is still recorded
    as problem_class + known=False, never silently invented);
  * the grid-disable set the EngineRun conductor consumes: BOTH measured
    problem classes run with the exploration grid DISABLED (typed
    SKIPPED_ROUTE_MITIGATION_CHEAP_ARM — the historical label is kept for
    byte compatibility — persisted in the grid record with the measured
    basis) while ensemble + composer verifier stay on (the cheap arm);
    unclassified packets take the same cheap arm, with their missing
    class recorded typed (known=False).

WHAT IT DOES NOT DO: no routing on domain keywords, no heuristics, no
prompt changes, no verifier weakening (the composer's deterministic
contract + constraint + consistency checks run on EVERY route — the
verifier is not a stage you can save cost on; the DIR-4 ablation tests
stages, not the verifier legs).

R201s2 ROLE GATE (2.2.0, owner R200 D3 under claim c-0307/c-0315): a
champion text that wants the GENUINE-WIN role must run the
deterministic physics-binding chain on its own numbers —
extract_numeric_claims -> claims_for_binding -> bind_claims ->
run_on_row (the frozen physics_checks registry, dimensional binding
only). The gate is a ROLE gate, not an admission gate: a champion
that binds at least one registry check with verdict RUN and no
SIGN_CONTRADICTION earns the role claim "physics_bound"; a champion
whose numbers bind NO check, or whose asserted direction is
CONTRADICTED by the computation, is recorded "physics_UNBOUND"/"
physics_CONTRADICTED" typed — the champion still ships (the verifier
already admitted it), but the genuine-win record carries the typed
physics-role field and an UNBOUND/CONTRADICTED champion is never
counted as a genuine win without the auditor seeing the type. Zero
LLM, zero network: the whole chain is the committed deterministic
modules (numeric_claims + onrow_physics + physics_checks)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

ROUTER_VERSION = "problem_router/2.2.0"

#: the shipped recipe is 4 generator calls (best-of-N over 4 draws) +
#: the deterministic verifier. ZERO LLM-critic calls in production.
SELECTION_LLM_CALLS = 4
PRODUCTION_CRITIC_CALLS = 0
_SHIPPED_RECIPE = "best-of-N(4 draws) + deterministic verifier (4 calls, 0 LLM-critic calls)"

#: question_type -> route. BOTH measured classes are now CHEAP_ARM:
#: mitigation was retired at 1/12 genuine (8.3%, r177s1) and the
#: invention class at 4/12 genuine (33.3%, CI lower 0.138, paired
#: collider delta 0.0, 0 collision champions — eval/r183_kill_decision.json,
#: independently recomputed in eval/r183_collider_run/tally.json).
#: The >=17/24 gate was mathematically unreachable from the landed
#: bytes (4 + 12 remaining = 16 < 17). An UNCLASSIFIED packet takes the
#: same cheap arm (its missing class is recorded typed as known=False);
#: the verifier still runs on every problem (never a cost lever).
_KNOWN_ROUTES: Dict[str, str] = {
    "intervention-proposal": "CHEAP_ARM",
    "novel-mechanism": "CHEAP_ARM",
}

#: the grid-disable set per route. CHEAP_ARM disables the exploration
#: grid (the multi-candidate multi-angle generator — the measured
#: no-op leg on BOTH problem classes); ARCHITECTURE is retained only
#: as a typed legacy value (no problem class routes to it now; the
#: conductor's own disabled_stages list still applies on top).
_GRID_DISABLE: Dict[str, List[str]] = {
    "CHEAP_ARM": ["EXPLORATION_GRID"],
    "ARCHITECTURE": [],
}

#: the byte-derived basis carried in every typed skip record. Two
#: independent recomputes, one per problem class, both from committed
#: pair bytes; the auditor can re-derive from the cited artifacts.
_MITIGATION_BASIS = (
    "DIR-3 kill criterion (r177s1 eval/r177s1_dir3_keep_retire.json, "
    "V138): on mitigation problems the multi-stage exploration grid "
    "measured genuine novel-candidate wins 1/12 (8.3%), departure "
    "0/12, dominance ties 7/12, plain best-of-N wins 2/12 "
    "(eval/r175s3_dir3/ pair bytes); the compute-matched non-loss "
    "0.75 CI[0.428,0.945] is the best-of-N+critique+revise+verifier "
    "recipe's own at the same 6-call budget "
    "(eval/r175_compute_matched/SUMMARY.json) — the grid is RETIRED "
    "for this problem class and the cheap arm serves it; in 2.1.0 the "
    "cheap arm is best-of-N + verifier (4 calls, no LLM critic)"
)

_ARCHITECTURE_BASIS = (
    "R183 KILL (eval/r183_kill_decision.json, independent recompute "
    "eval/r183_collider_run/tally.json): the invention class is RETIRED "
    "too — genuine novel-candidate wins 4/12 (33.3%, Wilson CI "
    "[0.138,0.609]), paired collider delta 0.0, 0 collision champions, "
    "dominance ties 4/12 and plain best-of-N wins 4/12 excluded per "
    "AM53; from 4 wins at n=12 even 12/12 remaining gives 16/24 < 17, "
    "so the >=17/24 score-4 gate is mathematically unreachable. Ship "
    "best-of-N + deterministic verifier (4 calls) for every problem "
    "class; critique+revise pruned (PRUNE verdict), LLM critic retired."
)

_UNKNOWN_BASIS = (
    "question_type missing or not in the measured route table — after "
    "the R183 kill decision there is NO architecture class left: every "
    "problem, classified or not, routes to the cheap arm (best-of-N + "
    "verifier); the declared type is still recorded "
    "verbatim as problem_class and known=False (typed, never invented); "
    "the composer verifier runs on every problem"
)


def classify(problem: Dict[str, Any]) -> str:
    """Return the problem's declared class label (the author's
    question_type verbatim, lowercased; '' when absent). The declared
    type is authority — this function never re-derives it."""
    return str((problem or {}).get("question_type") or "").strip().lower()


def route_for_problem(problem: Dict[str, Any]) -> Dict[str, Any]:
    """Typed route verdict for one problem packet. Deterministic, zero
    LLM. Returns {"route", "problem_class", "known", "basis",
    "router_version"}."""
    qtype = classify(problem)
    if qtype in _KNOWN_ROUTES:
        route = _KNOWN_ROUTES[qtype]
        return {
            "route": route,
            "problem_class": qtype,
            "known": True,
            "basis": (_MITIGATION_BASIS if qtype == "intervention-proposal"
                      else _ARCHITECTURE_BASIS),
            "router_version": ROUTER_VERSION,
            "recipe": _SHIPPED_RECIPE,
            "critic_calls": PRODUCTION_CRITIC_CALLS,
        }
    return {
        "route": "CHEAP_ARM",
        "problem_class": qtype or "<unclassified>",
        "known": False,
        "basis": _UNKNOWN_BASIS,
        "router_version": ROUTER_VERSION,
        "recipe": _SHIPPED_RECIPE,
        "critic_calls": PRODUCTION_CRITIC_CALLS,
    }


def route_disabled_stages(problem: Dict[str, Any],
                          extra: Optional[List[str]] = None
                          ) -> Dict[str, Any]:
    """The conductor-facing decision: the effective disabled-stages set
    for a problem = (the route's grid-disable set) UNION (the caller's
    explicit disabled_stages). Returns {"disabled_stages", "route",
    "problem_class", "known", "basis", "router_version", "note"} — the
    conductor persists this into the run record (Art. XXV: a skip is a
    recorded refusal, never absence)."""
    verdict = route_for_problem(problem)
    disabled: List[str] = []
    for stage in _GRID_DISABLE.get(verdict["route"], []):
        if stage not in disabled:
            disabled.append(stage)
    for stage in (extra or []):
        if stage not in disabled:
            disabled.append(stage)
    note = ""
    if verdict["route"] == "CHEAP_ARM":
        note = ("kill criterion: the exploration grid is disabled on "
                "every problem class (the cheap arm — ensemble best-of-N "
                "+ the composer validate-repair verifier — serves this "
                "class); every verifier leg stays on")
    elif not verdict["known"]:
        note = ("unclassified problem: the cheap arm (the R183 kill "
                "retired the architecture for every packet; the missing "
                "class is recorded typed, never invented)")
    return {
        "disabled_stages": disabled,
        "route": verdict["route"],
        "problem_class": verdict["problem_class"],
        "known": verdict["known"],
        "basis": verdict["basis"],
        "router_version": ROUTER_VERSION,
        "recipe": _SHIPPED_RECIPE,
        "critic_calls": PRODUCTION_CRITIC_CALLS,
        "note": note,
    }


# ---------------------------------------------------------------------------
# R201s2 (owner R200 D3, claims c-0307/c-0315): the physics-binding
# ROLE GATE. Deterministic, zero LLM, zero network. The chain is the
# committed modules themselves — numeric_claims (number+unit extraction
# with pint discipline), onrow_physics (dimensional-only binding against
# the frozen physics_checks registry). A REFUSED chain leg is typed
# (UNKNOWN_CHECK / ONROW_UNITS_UNMAPPED / PENDING_INPUTS), never silent.
# ---------------------------------------------------------------------------

#: the registry checks the role gate may run (the frozen registry minus
#: the four checks whose kwargs INPUT_UNITS does not cover — those are
#: typed ONROW_UNITS_UNMAPPED by run_on_row itself and are excluded here
#: so the gate never fires a structurally-refused leg as a "bind").
def _role_gate_registry() -> List[str]:
    try:
        from . import onrow_physics as _orp
        from . import physics_checks as _pc
        return sorted(set(_pc.CHECKS) & set(_orp.INPUT_UNITS))
    except Exception:  # noqa: BLE001 — import-time safety, typed below
        return []


def physics_role_for_champion(champion_text: str,
                              direction_text: str = ""
                              ) -> Dict[str, Any]:
    """The 2.2.0 ROLE GATE: run the deterministic physics-binding chain
    on a champion's own text and return its typed physics role.

    Returns {"role": "physics_bound" | "physics_UNBOUND" |
    "physics_CONTRADICTED" | "physics_NO_NUMBERS",
    "checks_run": [...], "checks_run_verdict": [...],
    "sign_checks": [...], "n_numeric_claims": int,
    "router_version": ...}.

    role semantics (typed, never silent):
      physics_bound         >=1 registry check binds the text's own
                             numbers and runs (verdict RUN) with no
                             SIGN_CONTRADICTION;
      physics_CONTRADICTED  a bound check's computation contradicts an
                             unambiguous direction the text asserts;
      physics_UNBOUND       the text carries numbers but none bind any
                             registry check (dimensional-only binding:
                             no compatible unit anywhere);
      physics_NO_NUMBERS    extract_numeric_claims finds no number+unit
                             pair (nothing to bind — the F80 disclosure
                             class).

    The chain never kills a candidate (the verifier already admitted
    it); the role is recorded on the genuine-win path so an UNBOUND or
    CONTRADICTED champion is never silently counted as a genuine win.
    """
    out: Dict[str, Any] = {
        "router_version": ROUTER_VERSION,
        "role_gate": "physics-binding/1.0.0",
        "checks_run": [],
        "checks_run_verdict": [],
        "sign_checks": [],
        "n_numeric_claims": 0,
    }
    try:
        from .numeric_claims import extract_numeric_claims
        from .onrow_physics import run_on_row
    except Exception as e:  # noqa: BLE001 — typed import failure
        out.update({"role": "physics_UNBOUND",
                    "typed": f"ROLE_GATE_IMPORT_FAILURE {type(e).__name__}"})
        return out

    extraction = extract_numeric_claims(champion_text or "")
    claims = extraction.get("claims", [])
    out["n_numeric_claims"] = len(claims)
    if not claims:
        out["role"] = "physics_NO_NUMBERS"
        out["note"] = ("no number+unit pair in the champion text — "
                       "nothing to bind (the F80 disclosure class)")
        return out

    ran = 0
    contradicted = False
    for check_id in _role_gate_registry():
        res = run_on_row(check_id, extraction, direction_text)
        out["checks_run"].append(check_id)
        out["checks_run_verdict"].append(
            {"check_id": check_id, "verdict": res.get("verdict"),
             "typed": res.get("typed"),
             "row_claim_inputs": res.get("row_claim_inputs", [])})
        sc = res.get("sign_check") or {}
        if sc:
            out["sign_checks"].append(
                {"check_id": check_id, **sc})
        # ROLE-GATE BINDING DISCIPLINE: run_on_row fills unbound kwargs
        # with committed reference ASSUMPTIONS, so verdict==RUN alone
        # would make ANY number-carrying text trivially "bound". A check
        # counts for the role only when the champion's OWN numbers bound
        # at least one input (row_claim_inputs non-empty) — the
        # mis-bind-rate measurement (r201s2_bind_rates) exists to keep
        # this honest.
        if res.get("verdict") == "RUN" and res.get("row_claim_inputs"):
            ran += 1
            if sc.get("verdict") == "SIGN_CONTRADICTION":
                contradicted = True
    if contradicted:
        out["role"] = "physics_CONTRADICTED"
        out["note"] = ("a bound registry check contradicts an "
                       "unambiguous direction the text asserts — the "
                       "champion ships but the genuine-win count must "
                       "carry this type")
    elif ran > 0:
        out["role"] = "physics_bound"
        out["note"] = (f"{ran} registry check(s) bind the champion's "
                       "own numbers and run (dimensional binding only)")
    else:
        out["role"] = "physics_UNBOUND"
        out["note"] = ("the text carries numbers but none bind any "
                       "registry check (dimensional-only binding found "
                       "no compatible unit; PENDING_INPUTS legs are "
                       "typed in checks_run_verdict)")
    return out


def genuine_win_role(problem: Dict[str, Any], champion_text: str,
                     machine_verdict: str
                     ) -> Dict[str, Any]:
    """The selection-facing 2.2.0 composition: the AM53 genuine-win
    definition (novel-strategy champion + blind WIN) AND the physics
    role gate. Returns the typed record the slice/run persists with
    every genuine-win candidate — the champion's physics role is part
    of the candidate record, never a silent field.

    machine_verdict: the blind panel's verdict string ("WIN"/"TIE"/
    "LOSS"/None). The role gate does NOT change the verdict; it types
    the candidate so an UNBOUND/CONTRADICTED champion is counted as
    genuine only with its physics role disclosed."""
    route = route_for_problem(problem)
    role = physics_role_for_champion(champion_text or "",
                                     champion_text or "")
    novel_arm = route.get("problem_class") == "novel-mechanism"
    candidate = bool(novel_arm and machine_verdict == "WIN")
    return {
        "router_version": ROUTER_VERSION,
        "route": route["route"],
        "problem_class": route["problem_class"],
        "machine_verdict": machine_verdict,
        "novel_strategy_arm": novel_arm,
        "candidate_for_genuine": candidate,
        "physics_role": role["role"],
        "physics_role_detail": {
            "n_numeric_claims": role["n_numeric_claims"],
            "bound_checks": [c["check_id"] for c in
                             role["checks_run_verdict"]
                             if c.get("row_claim_inputs")],
            "sign_contradictions": [s for s in role["sign_checks"]
                                    if s.get("verdict")
                                    == "SIGN_CONTRADICTION"],
        },
        "genuine_win_counted": bool(
            candidate and role["role"] != "physics_CONTRADICTED"),
        "note": ("AM53 + physics role: a CONTRADICTED champion is "
                 "never counted genuine without the auditor seeing the "
                 "type; UNBOUND/NO_NUMBERS candidates are counted with "
                 "the typed disclosure (the role gate discloses, it "
                 "does not admit or kill)"),
    }
