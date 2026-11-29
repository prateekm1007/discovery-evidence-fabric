#!/usr/bin/env python3
"""r201s2_gpt_slice_resume.py — owner R200 D3 (claims c-0307/c-0315):
resume the gpt-6-luna 4+4 DEV slice now that the ctai balance is live.

STATE (typed, from committed bytes): the parallel r201s1 run measured
the balance restore as sub-cent residue — 18-token probes 200/PONG but
47/48 strat draws 402 need-1000-have-0 (eval/r201s1_round_status.json,
INFRA_BLOCKED). THIS session's probes (eval/r201s2_seat_probe.json +
the claim note) measured the seat LIVE again: 200 on real generation-
shaped calls — AND diagnosed why the instrument's generate() would
still fail: gpt-6-luna burns the FULL max_tokens on invisible
reasoning (finish=length, ZERO visible content — the same class that
falsified command-a-plus in r64s4). The measured transport fix:
body["reasoning"]={"effort":"none"} -> 2708-3512 visible chars,
finish=stop. Transport only (the route_adapter thinking_disabled
precedent): same prompts, same seeds, same instrument.

RESUME DISCIPLINE (Art. 29(d), byte-resume): items already committed
under eval/r201s1_gpt_auditor_panel/ are NOT re-run (a re-run would be
a second generation on a one-shot surface); the run resumes the
missing items and re-draws only the arms whose committed value is a
TYPED_GEN_FAILURE RouteRefused(payment_required) — the 402 legs were
never generations (they burned no draw), so completing them is the
SAME one run, not a re-roll. The one landed baseline draw
(r176i-01 baseline-1) is kept byte-identical.

ROLE GATE (problem_router/2.2.0): every completed item's champion
record now carries the typed physics role (bind/UNBOUND/CONTRADICTED/
NO_NUMBERS) via genuine_win_role — the champion's own numbers through
the frozen physics_checks registry, dimensional binding only.

Machine judge: deepseek-tr (family deepseek != openai generator; the
auditor Claude leg is external and PENDING — never counted here).
Art. 26 family check runs BEFORE any call. No GPU rental; judge-queue
seats only.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import (  # noqa: E402
    blind_prompt, env_keys, judge_leg, plain_prompt, verify,
)
from r176_invention_run import strat_prompts  # noqa: E402
from discovery_fabric.engine import auditor_panel as ap  # noqa: E402
from discovery_fabric.engine import route_adapter as ra  # noqa: E402
from discovery_fabric.engine.problem_router import (  # noqa: E402
    genuine_win_role)

CORPUS = REPO / "eval" / "r176_invention_corpus" / "items.jsonl"
CALIB = REPO / "eval" / "judge_calibration.json"
OUT = REPO / "eval" / "r201s1_gpt_auditor_panel"   # byte-resume target
OUT.mkdir(exist_ok=True)
POOL = ("departure", "relaxation", "contradiction", "plain")
NOVEL = ("departure", "relaxation", "contradiction")
GEN = "gpt6luna-ctai"
MACHINE = "deepseek-tr"
N_SLICE = 8

# the measured transport knob (r201s2_seat_probe + claim c-0315 note):
# gpt-6-luna consumes the whole completion budget on reasoning_content
# and returns empty content; reasoning effort none restores visible
# generation. TRANSPORT ONLY — no prompt, seed or epistemic change.
_TRANSPORT = {"reasoning": {"effort": "none"}}


def generate(prompt: str) -> str:
    """One gpt-6-luna draw with the measured reasoning-effort knob.
    Reuses route_adapter's typed transport (RouteRefused carries the
    HTTP class; 402 => typed, no re-roll)."""
    messages = [{"role": "user", "content": prompt}]
    seat = ra.ALTERNATE_GENERATORS[GEN]
    key = ra.resolve_vault_key(seat["key_env"])
    body = {"model": seat["model"], "messages": messages,
            "max_tokens": 3000, "temperature": 0.0}
    body.update(_TRANSPORT)
    req = urllib.request.Request(
        seat["base"].rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {key or ''}",
                 "Content-Type": "application/json",
                 "User-Agent": ra.BROWSER_UA})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=240.0) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8")[:160]
        except Exception:  # noqa: BLE001
            pass
        raise ra.RouteRefused(
            {402: "payment_required", 401: "auth", 403: "auth",
             429: "rate_limited"}.get(e.code, f"http_{e.code}"),
            GEN, f"HTTP {e.code}: {detail} ({time.time()-t0:.1f}s)")
    except Exception as e:  # noqa: BLE001
        raise ra.RouteRefused("transport", GEN,
                              f"{type(e).__name__}: {str(e)[:140]}")
    text = str(((data.get("choices") or [{}])[0].get("message") or {})
               .get("content") or "")
    if not text.strip():
        raise ra.RouteRefused("empty_content", GEN,
                              "empty visible content (reasoning-budget "
                              "class — the measured knob should prevent "
                              "this; typed, never silent)")
    return text


def machine_verdict(prob: dict, a: str, b: str, keys: dict,
                    tag: str) -> str:
    vals = []
    for order in ("XY", "YX"):
        x, y = (a, b) if order == "XY" else (b, a)
        try:
            v = judge_leg(MACHINE, blind_prompt(prob, x, y), keys,
                          f"{tag} {order}")
        except Exception as e:  # noqa: BLE001 typed, no re-roll
            v = f"TYPED_FAILURE {type(e).__name__}"
        vals.append(v if order == "XY" else
                    ("X" if v == "Y" else "Y" if v == "X" else v))
    return ("WIN" if all(x in ("X", "TIE") for x in vals) and "X" in vals
            else "LOSS" if all(x in ("Y", "TIE") for x in vals)
            and "Y" in vals else "TIE")


def needs_draw(v) -> bool:
    """A committed arm value needs (re)drawing iff it is a typed
    generation failure — the parallel run's 402 window legs (the
    committed bytes label them 'TYPED_GEN_FAILURE RouteRefused', the
    r201s1 record types all 47 as payment_required; those legs never
    generated anything, so completing them is the SAME one run, not a
    re-roll). A landed text is never redrawn."""
    return isinstance(v, str) and v.startswith("TYPED_GEN_FAILURE")


def run_one(prob: dict, keys: dict) -> dict:
    pid = prob["problem_id"]
    f = OUT / f"item_{pid}.json"
    rec = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {
        "problem_id": pid, "draws": {}, "baseline_draws": {},
        "calls": {"generator": 0, "critic": 0}}
    t0 = time.time()
    prompts = strat_prompts(prob)
    drew = 0
    for arm in POOL:
        cur = rec["draws"].get(arm)
        if cur and not needs_draw(cur):
            continue
        try:
            rec["draws"][arm] = generate(prompts[arm])
            drew += 1
        except Exception as e:  # noqa: BLE001 typed, no re-roll
            rec["draws"][arm] = f"TYPED_GEN_FAILURE {e}"
    for i in range(4):
        cur = rec["baseline_draws"].get(str(i))
        if cur and not needs_draw(cur):
            continue
        try:
            rec["baseline_draws"][str(i)] = generate(plain_prompt(prob))
            drew += 1
        except Exception as e:  # noqa: BLE001
            rec["baseline_draws"][str(i)] = f"TYPED_GEN_FAILURE {e}"
    rec["calls"]["generator"] = rec["calls"].get("generator", 0) + drew
    gate = {a: verify(rec["draws"][a]) for a in POOL}
    rec["gate"] = {a: gate[a]["reason"] for a in POOL}
    passing = [a for a in POOL if gate[a]["ok"]
               and not str(rec["draws"][a]).startswith("TYPED_GEN_FAILURE")]
    champ = max(passing, key=lambda a: (len(rec["draws"][a]),
                                        -POOL.index(a))) if passing else None
    bpass = [i for i in range(4)
             if verify(rec["baseline_draws"][str(i)])["ok"]
             and not str(rec["baseline_draws"][str(i)])
             .startswith("TYPED_GEN_FAILURE")]
    bchamp = max(bpass, key=lambda i: (len(rec["baseline_draws"][str(i)]),
                                       -i)) if bpass else None
    rec.update({"champion_arm": champ, "baseline_pick": bchamp})
    machine = panel = None
    role_record = None
    if champ is not None and bchamp is not None:
        machine = machine_verdict(prob, rec["draws"][champ],
                                  rec["baseline_draws"][str(bchamp)],
                                  keys, pid)
        panel = ap.panel_record(
            pid, ra.ALTERNATE_GENERATORS[GEN]["family"], MACHINE, machine,
            None)
        role_record = genuine_win_role(
            prob, rec["draws"][champ], machine)
        rec["candidate_for_genuine"] = bool(
            champ in NOVEL and machine == "WIN")
    else:
        rec["candidate_for_genuine"] = False
    rec.update({
        "status": "JUDGED_PENDING_AUDITOR",
        "generator_family": ra.ALTERNATE_GENERATORS[GEN]["family"],
        "generator_model": ra.ALTERNATE_GENERATORS[GEN]["model"],
        "machine_judge_seat": MACHINE,
        "panel": panel, "machine_verdict": machine,
        "physics_role_record": role_record,
        "transport": ("reasoning-effort-none (the r201s2 measured "
                      "knob; transport only, no prompt change)"),
        "wall_s": round(time.time() - t0, 1),
    })
    f.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n",
                 encoding="utf-8")
    print(f"  {pid}: champ={champ} machine={machine} "
          f"role={role_record['physics_role'] if role_record else '-'} "
          f"draws={drew} {rec['wall_s']}s", flush=True)
    return rec


def main() -> None:
    keys = env_keys()
    fam = ra.judge_family_check(
        ra.ALTERNATE_GENERATORS[GEN]["family"],
        [ap.JUDGE_FAMILIES.get(MACHINE, MACHINE), "anthropic"])
    if not fam["ok"]:
        raise SystemExit(f"Art.26 family check failed: {fam}")
    rows = [json.loads(l) for l in
            CORPUS.read_text(encoding="utf-8").splitlines()
            if l.strip()][:N_SLICE]
    # control pairs already committed by the parallel run; keep bytes
    if not (OUT / "control_pairs.json").exists():
        calib = json.loads(CALIB.read_text(encoding="utf-8"))
        controls = ap.build_win_tie_controls(calib, n_each=6)
        (OUT / "control_pairs.json").write_text(
            json.dumps({"record": ap.AUDITOR_PANEL_VERSION,
                        "pairs": controls}, indent=1, ensure_ascii=False)
            + "\n", encoding="utf-8")
    for prob in rows:
        f = OUT / f"item_{prob['problem_id']}.json"
        complete = False
        if f.exists():
            r = json.loads(f.read_text(encoding="utf-8"))
            complete = (r.get("machine_verdict") is not None
                        or r.get("champion_arm") is None
                        and not any(needs_draw(v)
                                    for v in r.get("draws", {}).values()))
        if complete and f.exists():
            r = json.loads(f.read_text(encoding="utf-8"))
            if r.get("machine_verdict") is not None:
                print(f"  {prob['problem_id']}: already complete "
                      "(kept byte-identical, no re-roll)")
                continue
        run_one(prob, keys)
    done = [json.loads((OUT / f"item_{p['problem_id']}.json").read_text(
        encoding="utf-8")) for p in rows
        if (OUT / f"item_{p['problem_id']}.json").exists()]
    gen402 = sum(1 for r in done for v in
                 list((r.get("draws") or {}).values())
                 + list((r.get("baseline_draws") or {}).values())
                 if isinstance(v, str) and v.startswith("TYPED_GEN_FAILURE"))
    summary = {
        "record": "R201S2_GPT_SLICE_RESUME/1.0.0",
        "generator": ra.ALTERNATE_GENERATORS[GEN]["family"],
        "generator_model": ra.ALTERNATE_GENERATORS[GEN]["model"],
        "machine_judge": MACHINE,
        "auditor_leg": "anthropic (Claude) — PENDING, supplied "
                       "externally on the committed texts",
        "art26_family_check": fam,
        "transport": "reasoning-effort-none (the measured r201s2 knob)",
        "n": len(done),
        "machine_wins": sum(1 for r in done
                            if r.get("machine_verdict") == "WIN"),
        "candidate_genuine": sum(1 for r in done
                                 if r.get("candidate_for_genuine")),
        "physics_roles": {
            r["problem_id"]: ((r.get("physics_role_record") or {})
                              .get("physics_role"))
            for r in done},
        "residual_402_legs": gen402,
        "median_wall_s": round(statistics.median(
            [r.get("wall_s", 0) for r in done]), 1) if done else 0,
        "status": "PENDING_AUDITOR — no two-family verdict until the "
                  "Anthropic leg lands on the committed texts",
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps({k: summary[k] for k in
                      ("n", "machine_wins", "candidate_genuine",
                       "residual_402_legs", "median_wall_s")},
                     indent=1))


if __name__ == "__main__":
    main()
