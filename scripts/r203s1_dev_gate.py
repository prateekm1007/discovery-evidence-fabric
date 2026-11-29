#!/usr/bin/env python3
"""r203s1_dev_gate.py — owner R203 D1(a), claim c-0319: the FULL n=24
compute-matched DEV gate on the gpt-6-luna generator.

INSTRUMENT (the committed r195s1 dev-gate class, byte-resumed):
  * 24 r176 DEV items; per item 4 strategy draws (departure /
    relaxation / contradiction / plain) + 4 plain baseline draws —
    compute-matched 8 generator calls per item;
  * generator gpt6luna-ctai (family openai) with the r201s2 measured
    transport knob reasoning:{effort:none} (transport only, zero
    prompt change);
  * machine judge deepseek-tr (family deepseek != openai, != auditor
    anthropic — Art. 26 family check runs before any call);
  * blind order-swapped XY/YX machine verdicts; the auditor
    (Claude/Anthropic) blind-reads the SAME committed texts as the
    second family leg — PENDING here, never counted in this script;
  * champion selection: the longest verifier-passing draw (the
    committed pick rule; owner-fixed order breaks ties);
  * physics role typed per champion (problem_router/2.2.0);
  * AM53 genuine win = novel-strategy champion (departure/relaxation/
    contradiction) + blind machine WIN.

BYTE-RESUME (Art. 29(d), one generation per item):
  * items 1-8: EXIST as committed r201s1/r201s2 slice bytes with
    deepseek machine verdicts (8/8 TIE) — kept byte-identical, never
    re-rolled; the physics_role_record is COMPUTED onto the in-memory
    copy for the summary only if absent, and the item file is not
    rewritten;
  * items 9-24: the new measurement (16 items x 8 calls).

GATE: >=17/24 genuine AM53 wins. HONEST ARITHMETIC UP FRONT: items
1-8 measured 0 wins (all TIE), so even 16/16 on the remaining items
gives 16 < 17 — the gate is ALREADY mathematically unreachable from
the committed bytes. The measurement is run to completion anyway per
the owner brief ("execute to completion"): the full n=24 number is
the deliverable either for a pass or for the archive decision's
measured basis. This pre-declared arithmetic is disclosed here
BEFORE the run (Art. 6: never optimize for the gate; the run measures
truth).

Usage: python3 scripts/r203s1_dev_gate.py
Writes: eval/r203s1_dev_gate/item_{pid}.json + SUMMARY.json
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
    genuine_win_role, physics_role_for_champion)

CORPUS = REPO / "eval" / "r176_invention_corpus" / "items.jsonl"
SLICE = REPO / "eval" / "r201s1_gpt_auditor_panel"   # items 1-8 source
OUT = REPO / "eval" / "r203s1_dev_gate"
OUT.mkdir(exist_ok=True)
POOL = ("departure", "relaxation", "contradiction", "plain")
NOVEL = ("departure", "relaxation", "contradiction")
GEN = "gpt6luna-ctai"
MACHINE = "deepseek-tr"
N_TOTAL = 24
N_RESUMED = 8

_TRANSPORT = {"reasoning": {"effort": "none"}}


def generate(prompt: str) -> str:
    """One gpt-6-luna draw with the measured reasoning-effort knob
    (r201s2 transport fix; RouteRefused carries the HTTP class)."""
    seat = ra.ALTERNATE_GENERATORS[GEN]
    key = ra.resolve_vault_key(seat["key_env"])
    body = {"model": seat["model"],
            "messages": [{"role": "user", "content": prompt}],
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
                              "class; typed, never silent)")
    return text


def machine_verdict(prob, a, b, keys, tag):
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


def run_one(prob, keys):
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
        if cur and not str(cur).startswith("TYPED_GEN_FAILURE"):
            continue
        try:
            rec["draws"][arm] = generate(prompts[arm])
            drew += 1
        except Exception as e:  # noqa: BLE001 typed, no re-roll
            rec["draws"][arm] = f"TYPED_GEN_FAILURE {e}"
    for i in range(4):
        cur = rec["baseline_draws"].get(str(i))
        if cur and not str(cur).startswith("TYPED_GEN_FAILURE"):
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
    machine = panel = role_record = None
    if champ is not None and bchamp is not None:
        machine = machine_verdict(prob, rec["draws"][champ],
                                  rec["baseline_draws"][str(bchamp)],
                                  keys, pid)
        panel = ap.panel_record(
            pid, ra.ALTERNATE_GENERATORS[GEN]["family"], MACHINE,
            machine, None)
        role_record = genuine_win_role(prob, rec["draws"][champ], machine)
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
          f"role={(role_record or {}).get('physics_role')} "
          f"draws={drew} {rec['wall_s']}s", flush=True)
    return rec


def main():
    keys = env_keys()
    fam = ra.judge_family_check(
        ra.ALTERNATE_GENERATORS[GEN]["family"],
        [ap.JUDGE_FAMILIES.get(MACHINE, MACHINE), "anthropic"])
    if not fam["ok"]:
        raise SystemExit(f"Art.26 family check failed: {fam}")
    rows = [json.loads(l) for l in
            CORPUS.read_text(encoding="utf-8").splitlines()
            if l.strip()][:N_TOTAL]

    # BYTE-RESUME items 1-8: copy the committed slice bytes verbatim
    # (never re-rolled); compute only the missing physics role onto
    # the copy. Items whose slice record is already complete (has a
    # machine verdict) are copied as-is.
    copied = 0
    for prob in rows[:N_RESUMED]:
        pid = prob["problem_id"]
        dst = OUT / f"item_{pid}.json"
        src = SLICE / f"item_{pid}.json"
        if dst.exists() or not src.exists():
            continue
        rec = json.loads(src.read_text(encoding="utf-8"))
        if rec.get("physics_role_record") is None \
                and rec.get("champion_arm") is not None \
                and rec.get("machine_verdict") is not None:
            rec["physics_role_record"] = genuine_win_role(
                prob, rec["draws"][rec["champion_arm"]],
                rec["machine_verdict"])
            rec["resumed_from"] = ("eval/r201s1_gpt_auditor_panel "
                                   "(byte-identical draws/verdicts; the "
                                   "physics role computed on the "
                                   "committed champion text)")
        dst.write_text(json.dumps(rec, indent=1, ensure_ascii=False)
                       + "\n", encoding="utf-8")
        copied += 1
    print(f"byte-resumed {copied} slice items (never re-rolled)",
          flush=True)

    # items 9-24: the new measurement (byte-resume within the run too)
    for prob in rows[N_RESUMED:]:
        f = OUT / f"item_{prob['problem_id']}.json"
        if f.exists():
            r = json.loads(f.read_text(encoding="utf-8"))
            if r.get("machine_verdict") is not None \
                    or r.get("champion_arm") is None:
                print(f"  {prob['problem_id']}: already complete "
                      "(kept, no re-roll)", flush=True)
                continue
        run_one(prob, keys)

    # SUMMARY from the committed item bytes
    done = []
    for p in rows:
        f = OUT / f"item_{p['problem_id']}.json"
        if f.exists():
            done.append(json.loads(f.read_text(encoding="utf-8")))
    n = len(done)
    wins = sum(1 for r in done if r.get("machine_verdict") == "WIN")
    ties = sum(1 for r in done if r.get("machine_verdict") == "TIE")
    losses = sum(1 for r in done if r.get("machine_verdict") == "LOSS")
    genuine = sum(1 for r in done if r.get("candidate_for_genuine"))
    gen_fail = sum(
        1 for r in done for v
        in list((r.get("draws") or {}).values())
        + list((r.get("baseline_draws") or {}).values())
        if isinstance(v, str) and v.startswith("TYPED_GEN_FAILURE"))
    roles = {}
    for r in done:
        roles[r["problem_id"]] = (
            (r.get("physics_role_record") or {}).get("physics_role"))
    summary = {
        "record": "R203S1_DEV_GATE/1.0.0",
        "claim": "c-0319",
        "generator": ra.ALTERNATE_GENERATORS[GEN]["family"],
        "generator_model": ra.ALTERNATE_GENERATORS[GEN]["model"],
        "machine_judge": MACHINE,
        "auditor_leg": ("anthropic (Claude) — PENDING, supplied "
                        "externally on the committed texts"),
        "art26_family_check": fam,
        "transport": "reasoning-effort-none (the measured r201s2 knob)",
        "resume": (f"items 1-{N_RESUMED} byte-resumed from "
                   "eval/r201s1_gpt_auditor_panel (0 wins / 8 TIE "
                   "committed; never re-rolled)"),
        "pre_declared_arithmetic": (
            "items 1-8 measured 0 wins, so >=17/24 requires 17 of the "
            "remaining 16 — mathematically unreachable BEFORE the run; "
            "disclosed per Art. 6 (the run measures truth, it does not "
            "optimize the gate)"),
        "n": n, "wins": wins, "ties": ties, "losses": losses,
        "genuine_AM53": genuine,
        "gate_ge_17": genuine >= 17,
        "gen_failures_typed": gen_fail,
        "physics_roles": roles,
        "median_wall_s": round(statistics.median(
            [r.get("wall_s", 0) for r in done]), 1) if done else 0,
        "status": "PENDING_AUDITOR — the two-family verdict requires "
                  "the Anthropic leg on the committed texts; no "
                  "frontier conclusion from the machine leg alone",
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps({k: summary[k] for k in
                      ("n", "wins", "ties", "losses", "genuine_AM53",
                       "gate_ge_17", "gen_failures_typed",
                       "median_wall_s")}, indent=1))


if __name__ == "__main__":
    main()
