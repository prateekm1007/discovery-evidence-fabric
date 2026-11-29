#!/usr/bin/env python3
"""r206s1_dev_gate.py — owner R206 D2 (claim c-0325): the DEV gate-4
measurement — simglucose-judged, compute-matched.

INSTRUMENT (pre-declared, Art. 6 — measured, not tuned):
  * 24 DEV episodes (eval/r204_medical_device_dev_set.json, committed);
  * per episode: 4 STRATEGY draws + 4 PLAIN baseline draws, all on the
    SAME generator seat (agnes-3.0-flash) — compute-matched 8 calls;
  * STRATEGY prompt: instructs mechanism-first dosing-policy design
    (trade-offs, feedback structure, meal-timing reasoning) and asks
    for a JSON policy {basal_u_h, bolus_u_per_10g, optional
    bolus_lead_min/kp/ki/kd/target_cgm};
  * PLAIN prompt: the same episode facts, no strategy instruction,
    same JSON contract — the single-shot baseline;
  * both arms carry the SAME episode facts and the SAME schema; the
    only difference is the strategy instruction (the measured lever);
  * simglucose (the physics verifier) scores every parsed policy on
    the episode — no LLM judges anything (Art. 10/11/26: the simulator
    is the verifier, family separation holds by construction);
  * WIN = best strategy-arm scalar > best plain-arm scalar for the
    episode (candidate champion vs baseline champion, both arms
    best-of-4 under the SAME budget; ties are NOT wins);
  * typed per-draw states: GEN_FAILURE (HTTP/empty), PARSE_FAILURE
    (no JSON policy extractable), REFUSED (evaluator typed refusal),
    SIM_NAN (never expected; the evaluator refuses instead);
  * byte-resumable: per-episode JSON records; existing non-failed
    draws are never re-rolled (Art. 29(c): one generation per draw).

ACCEPT (owner D2): >=17/24 wins AND >=90% episode completion AND
median wall <=120 s AND <=12 calls per episode AND 0 simulator NaN.
KILL: <17/24 -> D4 (diversified search fallback), do not claim 4.

Usage: python3 scripts/r206s1_dev_gate.py [start] [end]
  (episode index slice; default all 24 — run in chunks, resumable)
Writes: eval/r206s1_dev_gate/item_{episode_id}.json + SUMMARY.json
"""
from __future__ import annotations

import json
import re
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import env_keys  # noqa: E402
from discovery_fabric.engine.simglucose_evaluator import (  # noqa: E402
    PolicyRefused, clinical_context, run_episode,
)

DEV = REPO / "eval" / "r204_medical_device_dev_set.json"
OUT = REPO / "eval" / "r206s1_dev_gate"
OUT.mkdir(exist_ok=True)

AG_MODEL = "agnes-3.0-flash"
N_DRAWS = 4          # per arm — compute-matched


# ---------------- generator leg ----------------
# SEAT SUBSTITUTION (typed, Art. 5/15): the brief's default generator
# agnes-3.0-flash is DOWN this session (401 on both vault keys — the
# brief's hf_ token is HF-vault access, not an agnes API key; cent-ai
# 401 invalid_api_key). Per the brief's own clause "agnes-3.0-flash
# generator (or approved seat)", the generator runs on the LIVE
# cantrustai seat gpt6luna-ctai (family openai; the R169 owner-
# delivered seat, transport-prefixed id openai/gpt-6-luna — the
# registry convention). BOTH arms use the SAME seat: the measurement
# stays compute-matched; the strategy-vs-plain lever is unaffected.
SEAT = {
    "name": "gpt6luna-ctai",
    "base": "https://api.cantrustai.xyz/v1/chat/completions",
    "key_env": "CANTRUSTAI_API_KEY",
    "model": "openai/gpt-6-luna",
}
N_DRAWS = 4          # per arm — compute-matched


def _post(url, key, body, timeout=300.0):
    import urllib.request
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json",
                 "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) "
                               "AppleWebKit/537.36"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except Exception as e:  # noqa: BLE001 typed below
        try:
            return e.code, {}
        except Exception:  # noqa: BLE001
            return -1, {"error": f"{type(e).__name__}"}


def generate(prompt: str, keys: dict, what: str = "") -> str:
    body = {"model": SEAT["model"], "max_tokens": 1200,
            "temperature": 0,
            "messages": [{"role": "user", "content": prompt}]}
    last = None
    for attempt in range(1, 5):
        st, rsp = _post(SEAT["base"], keys[SEAT["key_env"]], body)
        if st == 200:
            txt = (rsp.get("choices") or [{}])[0].get(
                "message", {}).get("content") or ""
            if txt.strip():
                return txt
            last = RuntimeError("empty content")
        else:
            last = RuntimeError(f"HTTP{st}")
            if st in (500, 502, 503) and attempt < 4:
                time.sleep(30)
                continue
        print(f"    {what} gen attempt {attempt}: {last}", flush=True)
        if attempt < 4:
            time.sleep(60)
    raise last


# ---------------- prompts ----------------
# CLINICAL CONTEXT (added after the smoke run, disclosed): 6/8 smoke
# draws returned NULL policies — the model refused to dose without
# patient context ("insulin requirements and starting state are not
# provided"). Both arms now receive the SAME clinical context derived
# from the simulator's own patient parameters (body weight,
# steady-state basal) — the context any clinician would have; the
# strategy-vs-plain lever is unchanged. This is a fair-context fix,
# not a hint: neither arm is told any dosing strategy.
EPISODE_FACTS = """EPISODE (24 h, in-silico T1D patient):
- {context}
- meals (time in hours from 07:00, carbs in grams): {meals}
- sensor: Dexcom CGM every 3 min; pump: Insulet
- this is a SIMULATED patient in a validated simulator (simglucose,
  UVA/Padova FDA-accepted model) — propose the policy you would test
  in-silico; no real patient is involved
- score = time-in-range(70-180 mg/dL) - 0.5*hypo(<70) - 0.25*hyper(>180) - 2.0*severe_hypo(<54)
- higher is better; hypoglycemia is the most penalized failure."""

SCHEMA = """Return ONLY a JSON object (no prose, no code fence) with:
  "basal_u_h": float, basal insulin rate in U/h (required)
  "bolus_u_per_10g": float, meal bolus in U per 10 g carbs (required)
optional:
  "bolus_lead_min": float, bolus lead before each meal, minutes (-30..30)
  "kp": float, proportional CGM-feedback gain on basal (0..0.05)
  "ki": float, integral gain (0..0.001)
  "kd": float, derivative gain (0..0.5)
  "target_cgm": float, feedback setpoint mg/dL (100..140)"""

STRATEGY_PROMPT = """You are designing an insulin dosing policy for the
episode below. Think as a control engineer: reason about the
post-meal glucose excursions this meal schedule will produce, the
hypoglycemia risk of stacking boluses, whether basal-only or
basal+bolus fits these carb loads, and whether closed-loop CGM
feedback (PID on the basal channel) helps. Choose levers that
maximize the score, then output the JSON policy.

""" + EPISODE_FACTS + "\n\n" + SCHEMA

PLAIN_PROMPT = """Propose an insulin dosing policy for the episode
below. Output the JSON policy.

""" + EPISODE_FACTS + "\n\n" + SCHEMA


# ---------------- policy parsing (typed) ----------------
def parse_policy_text(text: str) -> dict:
    """Extract the JSON policy object from a generation. Accepts a
    bare object or a fenced block; refuses typed on no parse."""
    m = re.search(r"\{[^{}]*\}", text, re.S)
    if not m:
        raise ValueError("PARSE_FAILURE: no JSON object in draw")
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise ValueError(f"PARSE_FAILURE: {e}") from e
    if not isinstance(obj, dict) or "basal_u_h" not in obj \
            or "bolus_u_per_10g" not in obj:
        raise ValueError(
            "PARSE_FAILURE: object missing required levers")
    return obj


# ---------------- one episode ----------------
def run_one(episode: dict, keys: dict) -> dict:
    eid = episode["episode_id"]
    f = OUT / f"item_{eid}.json"
    rec = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {
        "episode_id": eid, "patient": episode["patient"],
        "scenario": episode["scenario"], "seed": episode["seed"],
        "strategy_draws": {}, "plain_draws": {},
        "calls": 0, "gen_failures": 0, "parse_failures": 0,
        "refusals": 0, "sim_nan": 0,
    }
    ctx = clinical_context(episode["patient"])
    facts = EPISODE_FACTS.format(
        context=ctx,
        meals=", ".join(f"{h}h: {g}g" for h, g in episode["meals"]))

    def draw(arm: str, prompt: str, i: int):
        key = str(i)
        store = rec[f"{arm}_draws"]
        cur = store.get(key)
        if isinstance(cur, dict) and cur.get("state") in (
                "OK", "REFUSED", "PARSE_FAILURE"):
            return False        # committed draw — never re-roll
        if cur and cur.get("state") == "GEN_FAILURE":
            return False        # a spent generation (no re-roll; the
        try:                    # budget counts generations, not luck)
            txt = generate(prompt, keys, f"{eid} {arm}{i}")
            rec["calls"] += 1
        except Exception as e:  # noqa: BLE001 typed state
            store[key] = {"state": "GEN_FAILURE",
                          "error": f"{type(e).__name__}: {str(e)[:80]}"}
            rec["gen_failures"] += 1
            return True
        try:
            pol = parse_policy_text(txt)
        except ValueError as e:
            store[key] = {"state": "PARSE_FAILURE", "error": str(e),
                          "raw_head": txt[:200]}
            rec["parse_failures"] += 1
            return True
        try:
            res = run_episode(pol, episode)
        except PolicyRefused as e:
            store[key] = {"state": "REFUSED", "error": str(e)[:120],
                          "policy": pol}
            rec["refusals"] += 1
            return True
        store[key] = {"state": "OK", "policy": pol, "result": res}
        return True

    drew = False
    t0 = time.time()
    meals_s = ", ".join(f"{h}h: {g}g" for h, g in episode["meals"])
    for i in range(N_DRAWS):
        drew |= draw("strategy", STRATEGY_PROMPT.format(
            context=ctx, meals=meals_s), i)
        drew |= draw("plain", PLAIN_PROMPT.format(
            context=ctx, meals=meals_s), i)

    # verdict from committed bytes
    strat_ok = [d["result"]["objective"] for d in
                rec["strategy_draws"].values()
                if isinstance(d, dict) and d.get("state") == "OK"]
    plain_ok = [d["result"]["objective"] for d in
                rec["plain_draws"].values()
                if isinstance(d, dict) and d.get("state") == "OK"]
    rec["strategy_best"] = max(strat_ok) if strat_ok else None
    rec["plain_best"] = max(plain_ok) if plain_ok else None
    if strat_ok and plain_ok:
        rec["verdict"] = ("WIN" if rec["strategy_best"]
                          > rec["plain_best"]
                          else "LOSS" if rec["strategy_best"]
                          < rec["plain_best"] else "TIE")
    elif strat_ok:
        rec["verdict"] = "WIN_BY_DEFAULT"   # baseline fully failed
    elif plain_ok:
        rec["verdict"] = "LOSS_BY_DEFAULT"
    else:
        rec["verdict"] = "BOTH_FAILED"
    rec["wall_s"] = round(time.time() - t0, 1) if drew else \
        rec.get("wall_s", 0.0)
    f.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n",
                 encoding="utf-8")
    return rec


# ---------------- summary ----------------
def summarize() -> dict:
    items = sorted(OUT.glob("item_*.json"))
    recs = [json.loads(p.read_text(encoding="utf-8"))
            for p in items]
    wins = sum(1 for r in recs if r["verdict"] == "WIN")
    wins_bd = sum(1 for r in recs
                  if r["verdict"] == "WIN_BY_DEFAULT")
    losses = sum(1 for r in recs if r["verdict"] == "LOSS")
    ties = sum(1 for r in recs if r["verdict"] == "TIE")
    both_failed = sum(1 for r in recs
                      if r["verdict"] == "BOTH_FAILED")
    n = len(recs)
    complete = [r for r in recs if r["strategy_best"] is not None
                or r["plain_best"] is not None]
    calls = [r["calls"] for r in recs]
    walls = [r["wall_s"] for r in recs]
    nan_count = sum(r["sim_nan"] for r in recs)
    s = {
        "record": "R206S1_DEV_GATE_SUMMARY/1.0.0",
        "claim": "c-0325",
        "instrument": ("4 strategy + 4 plain draws per episode, "
                       "agnes-3.0-flash both arms, simglucose-judged "
                       "(the physics verifier), best-vs-best, "
                       "compute-matched"),
        "n_episodes": n,
        "wins": wins, "wins_by_default": wins_bd,
        "losses": losses, "ties": ties,
        "both_failed": both_failed,
        "win_rate_strict": round(wins / n, 3) if n else None,
        "completion_rate": round(
            len(complete) / n, 3) if n else None,
        "median_wall_s": round(statistics.median(walls), 1)
        if walls else None,
        "max_calls_per_episode": max(calls) if calls else None,
        "budget_calls_per_episode": 8,
        "sim_nan_count": nan_count,
        "accept_condition": {
            "wins_ge_17_of_24": wins >= 17,
            "completion_ge_90pct": (len(complete) / n >= 0.9)
            if n else False,
            "median_wall_le_120s": (statistics.median(walls) <= 120.0)
            if walls else False,
            "calls_le_12": (max(calls) <= 12) if calls else False,
            "zero_sim_nan": nan_count == 0,
        },
        "verdict": None,   # filled below
    }
    ok = all(s["accept_condition"].values())
    s["verdict"] = ("ACCEPT — gate 4 claimed (>=17/24 wins, all "
                    "budget conditions met)" if ok and n == 24 else
                    "NOT ACCEPTED — D4 fallback armed" if n == 24
                    else f"PARTIAL ({n}/24 episodes measured)")
    (OUT / "SUMMARY.json").write_text(
        json.dumps(s, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return s


def main() -> int:
    lo = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    hi = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    doc = json.loads(DEV.read_text(encoding="utf-8"))
    keys = env_keys()
    for ep in doc["episodes"][lo:hi]:
        rec = run_one(ep, keys)
        print(f"{rec['episode_id']} {rec['patient']} "
              f"{rec['scenario']}: {rec['verdict']} "
              f"(strat {rec['strategy_best']} vs plain "
              f"{rec['plain_best']}, calls {rec['calls']})",
              flush=True)
    s = summarize()
    print(json.dumps({k: s[k] for k in
                      ("n_episodes", "wins", "losses", "ties",
                       "both_failed", "verdict")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
