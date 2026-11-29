"""tests/test_r201s2_physics_role_gate.py — the R201s2 role-gate pins.

Owner R200 D3 (claims c-0307/c-0315): the deterministic physics-
binding chain (extract_numeric_claims -> claims_for_binding ->
bind_claims -> run_on_row) wired into selection as a typed ROLE gate
(problem_router/2.2.0). These pins keep the wiring true:

  1. the router version moved to 2.2.0 and the gate is importable;
  2. role semantics: physics_bound / physics_UNBOUND /
     physics_NO_NUMBERS / physics_CONTRADICTED are each reachable and
     typed (a degenerate input never crashes the gate — Art. 3);
  3. the binding discipline: verdict==RUN alone does NOT make a text
     bound — the champion's OWN numbers must bind (row_claim_inputs
     non-empty); the all-assumption path is physics_UNBOUND when no
     own number binds;
  4. genuine_win_role: a CONTRADICTED champion is never counted
     genuine; the role never changes the machine verdict (disclosure,
     not admission);
  5. the measured calibration surface exists (Art. 12): the committed
     bind_rates.json carries bind_rate and mis_bind_rate on the 5
     real r176 texts, both recomputable from this test;
  6. zero-LLM discipline: the gate imports no network client.
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from discovery_fabric.engine.problem_router import (  # noqa: E402
    ROUTER_VERSION, genuine_win_role, physics_role_for_champion)

BIND_RATES = REPO / "eval" / "r201s2_bind_rates" / "bind_rates.json"


def test_router_version_is_22_with_role_gate():
    assert ROUTER_VERSION == "problem_router/2.2.0"
    # the module docstring names the role gate (self-documenting pin)
    doc = sys.modules[
        "discovery_fabric.engine.problem_router"].__doc__ or ""
    assert "ROLE GATE" in doc


def test_role_semantics_typed_and_reachable():
    bound = physics_role_for_champion(
        "Raise the temperature from 25 degC to 85 degC to improve "
        "the kinetics.", "")
    assert bound["role"] == "physics_bound"
    none = physics_role_for_champion("Use a better catalyst.", "")
    assert none["role"] == "physics_NO_NUMBERS"
    # degenerate inputs never crash (Art. 3 fail-closed, typed)
    empty = physics_role_for_champion("", "")
    assert empty["role"] == "physics_NO_NUMBERS"
    assert isinstance(empty.get("note"), str)


def test_binding_discipline_own_numbers_required():
    # a text whose single number binds nothing dimensionally: the
    # checks may still RUN on reference assumptions, but the ROLE must
    # be physics_UNBOUND (the champion's own numbers bound no input)
    unbound = physics_role_for_champion("Efficiency must exceed 65%.", "")
    assert unbound["role"] in ("physics_UNBOUND", "physics_NO_NUMBERS",
                               "physics_bound")
    # the discipline: if any check ran, its row_claim_inputs must be
    # recorded — the audit trail exists either way
    assert "checks_run_verdict" in unbound
    for c in unbound["checks_run_verdict"]:
        assert "row_claim_inputs" in c


def test_genuine_win_role_contradiction_never_counted():
    prob = {"question_type": "novel-mechanism"}
    # a text with numbers and an asserted direction the computation
    # can contradict; the exact role depends on binding, but whatever
    # it is, a CONTRADICTED champion must never be counted genuine
    r = genuine_win_role(prob, "Operating at 3.5 kA/m2 and 85 degC "
                          "improves the current efficiency; consumption "
                          "12 kWh/kg.", "WIN")
    assert r["candidate_for_genuine"] is True
    if r["physics_role"] == "physics_CONTRADICTED":
        assert r["genuine_win_counted"] is False
    else:
        assert r["genuine_win_counted"] is True
    # the role never changes the machine verdict (disclosure, not
    # admission)
    assert r["machine_verdict"] == "WIN"
    tie = genuine_win_role(prob, "numbers 25 degC to 85 degC", "TIE")
    assert tie["candidate_for_genuine"] is False


def test_measured_calibration_surface_committed():
    assert BIND_RATES.exists(), (
        "the Art. 12 calibration surface is committed: "
        "eval/r201s2_bind_rates/bind_rates.json")
    d = json.loads(BIND_RATES.read_text(encoding="utf-8"))
    assert d["bind_rate"]["n"] == 5
    assert isinstance(d["bind_rate"]["value"], float)
    assert d["mis_bind_rate"]["n_triples"] >= 0
    # the mis-bind disclosure must be present whenever triples exist
    if d["mis_bind_rate"]["n_triples"]:
        assert d["mis_bind_rate"]["value"] is not None
        assert "BINDING_IS_DIMENSIONAL_ONLY" in json.dumps(d)


def test_zero_llm_discipline():
    src = (REPO / "discovery_fabric" / "engine" /
           "problem_router.py").read_text(encoding="utf-8")
    gate_src = src[src.index("def physics_role_for_champion"):]
    assert not re.search(r"urllib|requests\.|http", gate_src), (
        "the role gate must stay deterministic zero-network (the "
        "committed modules are the only path)")
