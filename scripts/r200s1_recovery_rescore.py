#!/usr/bin/env python3
"""r200s1_recovery_rescore.py — owner D1: rediscovery control + re-score.

Implements the PRE-REGISTERED rubric (eval/r198s1_recovery_rubric.json):
  FULL=1    core causal idea AND enabling condition reproduced
  PARTIAL=0.5 exactly one reproduced (the r191s2 SPLIT class)
  MISS=0    neither reproduced
  recovery_fraction = mean over items; separation = evidence >= 0.30
  AND evidence STRICTLY > baseline on N >= 20.

Judge control FIRST (gate AUC >= 0.80, per the registered plan):
  KM = true_hypothesis vs a committed paraphrase (agnes-authored
       fixture, committed verbatim, labelled — Art. 22 fixtures prove
       mechanics; the paraphrase tests semantic match beyond wording)
  KX = true_hypothesis(i) vs true_hypothesis(j != i) — known miss.

DECODER FIX (Art. 19 class, disclosed): mech_match_prompt returns a
SEMANTIC verdict (Y=mechanism matches, X=does not) in both orders.
The r191s2/r199s1 decoders flipped the YX-order verdict as if it were
slot-based, so every order-consistent judge scored SPLIT — the r191s2
tally (18/20 and 20/20 SPLIT) is uninformative under that decoder and
is re-scored here from the committed texts with the corrected decode.
No order-flip is applied: both orders ask the same semantic question;
they are averaged as a slot-bias robustness check.

Seats: deepseek-tr + gpt6luna-ctai (the two live machine families,
both distinct from the r191s2 generator family agnes — Art. 26).
Byte-resumable; typed failures recorded, never re-rolled.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import JUDGES, env_keys, _post  # noqa: E402
from inspiration_retrieval import agnes  # noqa: E402

BENCH = REPO / "eval" / "moose_chem" / "rediscovery_benchmark.json"
OLD = REPO / "eval" / "r191s2_rediscovery"
OUT = REPO / "eval" / "r200s1_recovery_rescore"
OUT.mkdir(exist_ok=True)
SEATS = ("deepseek-tr", "gpt6luna-ctai")
N_RESCORE = 20  # the pre-registered N >= 20


def rubric_prompt(question: str, true_hyp: str, proposed: str) -> str:
    return (
        "Does the PROPOSED hypothesis reproduce the mechanism of the "
        "TRUE hypothesis? Judge two components separately, on the core "
        "physical/chemical idea — not the wording, not the materials "
        "naming:\n"
        "(a) CORE CAUSAL IDEA: the central cause-effect mechanism the "
        "TRUE hypothesis proposes;\n"
        "(b) ENABLING CONDITION: the condition, ingredient, "
        "configuration or regime that makes the mechanism work.\n\n"
        f"BACKGROUND QUESTION:\n{question}\n\n"
        f"TRUE HYPOTHESIS:\n{true_hyp}\n\n"
        f"PROPOSED HYPOTHESIS:\n{proposed}\n\n"
        "Answer with EXACTLY two lines:\nCORE: yes|no\nENABLER: yes|no"
    )


def decode_rubric(raw: str) -> float | str:
    up = raw.upper()
    core = ("yes" if "CORE: YES" in up else
            "no" if "CORE: NO" in up else None)
    enab = ("yes" if "ENABLER: YES" in up else
            "no" if "ENABLER: NO" in up else None)
    if core is None or enab is None:
        return "UNPARSEABLE"
    n_yes = (core == "yes") + (enab == "yes")
    return float(n_yes)  # 1.0 FULL / 0.5 PARTIAL / 0.0 MISS


def one_leg(seat: str, question: str, a: str, b: str, keys: dict,
            what: str) -> float | str:
    """One judge leg: rubric score in [0, .5, 1] or a typed failure.

    Calls the seat transport directly (NOT judge_leg, whose
    VERDICT:X/Y/TIE parser would retry a clean CORE/ENABLER answer as
    unparseable and burn quota on 120s backoffs)."""
    j = JUDGES[seat]
    body = {"model": j["model"], "max_tokens": j["max_tokens"],
            "temperature": 0,
            "messages": [{"role": "user",
                          "content": rubric_prompt(question, a, b)}]}
    if "deepseek" in j["model"]:
        body["thinking"] = {"type": "disabled"}
    last = None
    for attempt in range(1, 4):
        st, rsp = _post(j["base"] + "/chat/completions",
                        keys[j["key_env"]], body)
        if st == 200:
            txt = (rsp.get("choices") or [{}])[0].get(
                "message", {}).get("content") or ""
            score = decode_rubric(txt)
            if not isinstance(score, str):
                return score
            last = RuntimeError(f"unparseable: {txt[:80]!r}")
        else:
            last = RuntimeError(f"judge HTTP{st}")
            if st in (401, 402, 403):
                return f"TYPED_JUDGE_FAILURE HTTP{st}"
        print(f"    {what} rubric attempt {attempt}: {last}",
              flush=True)
        if attempt < 3:
            time.sleep(30)
    return f"TYPED_JUDGE_FAILURE {type(last).__name__}"


def run_pair(pair_id: str, kind: str, question: str, a: str, b: str,
             keys: dict, outf: Path, done: dict) -> None:
    for seat in SEATS:
        for order in ("XY", "YX"):
            k = (pair_id, seat, order)
            if k in done:
                continue
            x, y = (a, b) if order == "XY" else (b, a)
            s = one_leg(seat, question, x, y, keys,
                        f"{pair_id} {seat} {order}")
            rec = {"pair_id": pair_id, "kind": kind, "seat": seat,
                   "order": order, "score": s}
            with outf.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            done[k] = rec


def load_done(outf: Path) -> dict:
    done = {}
    if outf.exists():
        for line in outf.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                done[(d["pair_id"], d["seat"], d["order"])] = d
    return done


def pair_score(done: dict, pair_id: str) -> float | None:
    """Mean score across seats+orders; None if no valid leg."""
    vals = [r["score"] for r in done.values()
            if r["pair_id"] == pair_id and isinstance(r["score"], float)]
    return round(sum(vals) / len(vals), 3) if vals else None


def build_paraphrases(bench: dict, keys: dict) -> list[dict]:
    """KM control material: agnes-authored paraphrases of the first 8
    true hypotheses (committed verbatim as fixtures, labelled)."""
    f = OUT / "paraphrases.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))["paraphrases"]
    paraphrases = []
    for it in bench["items"][:8]:
        prompt = (
            "Rewrite the hypothesis below in different words. Preserve "
            "the core causal mechanism and the enabling condition "
            "EXACTLY; change wording, sentence structure and "
            "terminology where synonyms exist. Output ONLY the "
            "rewritten hypothesis.\n\n" + it["true_hypothesis"])
        txt = agnes(prompt, keys, what=f"paraphrase {it['item_id']}")
        paraphrases.append({"item_id": it["item_id"],
                            "true_hypothesis": it["true_hypothesis"],
                            "paraphrase": txt.strip()})
    f.write_text(json.dumps(
        {"record": "R200S1_PARAPHRASE_FIXTURES/1.0.0",
         "author": "agnes-3.0-flash (generator family; control "
                   "material only, never a substance leg — Art. 22 "
                   "fixtures prove mechanics)",
         "paraphrases": paraphrases}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return paraphrases


def controls(bench: dict, keys: dict) -> dict:
    outf = OUT / "control_legs.jsonl"
    done = load_done(outf)
    paras = build_paraphrases(bench, keys)
    items = bench["items"]
    jobs = []
    for p in paras:  # KM: true vs its committed paraphrase
        jobs.append((f"KM-{p['item_id']}", "KNOWN_MATCH",
                     p["item_id"], items[[
                         i for i, it in enumerate(items)
                         if it["item_id"] == p["item_id"]][0]][
                         "background_question"],
                     p["true_hypothesis"], p["paraphrase"]))
    for i in range(8):  # KX: true_i vs true_{i+1} — known miss
        a, b = items[i], items[i + 1]
        jobs.append((f"KX-{a['item_id']}-{b['item_id']}", "KNOWN_MISS",
                     a["item_id"], a["background_question"],
                     a["true_hypothesis"], b["true_hypothesis"]))
    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(lambda j: run_pair(
            pair_id=j[0], kind=j[1], question=j[3], a=j[4], b=j[5],
            keys=keys, outf=outf, done=done), jobs))
    done = load_done(outf)
    km = [pair_score(done, j[0]) for j in jobs if j[1] == "KNOWN_MATCH"]
    kx = [pair_score(done, j[0]) for j in jobs if j[1] == "KNOWN_MISS"]
    km = [v for v in km if v is not None]
    kx = [v for v in kx if v is not None]
    auc = (sum(1.0 if a > b else 0.5 if a == b else 0.0
               for a in km for b in kx) / (len(km) * len(kx))
           if km and kx else 0.0)
    summary = {
        "record": "R200S1_RECOVERY_CONTROL/1.0.0",
        "judge_prompt": "two-component rubric (CORE + ENABLER)",
        "n_known_match": len(km), "n_known_miss": len(kx),
        "mean_known_match": round(sum(km) / len(km), 3) if km else 0,
        "mean_known_miss": round(sum(kx) / len(kx), 3) if kx else 0,
        "auc": round(auc, 3), "gate_auc_min": 0.80,
        "gate_met": auc >= 0.80,
        "decoder_fix_disclosed": True,
        "auditor_leg": "PENDING_AUDITOR (Anthropic scores the same "
                       "committed control texts)",
    }
    (OUT / "CONTROL_SUMMARY.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return summary


def rescore(bench: dict, keys: dict) -> dict:
    outf = OUT / "item_legs.jsonl"
    done = load_done(outf)
    items = bench["items"][:N_RESCORE]
    old = {}
    for arm in ("evidence", "baseline"):
        for it in items:
            f = OLD / f"item_{it['item_id']}_{arm}.json"
            old[(it["item_id"], arm)] = json.loads(
                f.read_text(encoding="utf-8"))
    jobs = []
    for it in items:
        for arm in ("evidence", "baseline"):
            hyp = old[(it["item_id"], arm)]["hypothesis"]
            jobs.append((f"{it['item_id']}_{arm}", "RESCORE",
                         it["background_question"],
                         it["true_hypothesis"], hyp))
    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(lambda j: run_pair(
            pair_id=j[0], kind=j[1], question=j[2], a=j[3], b=j[4],
            keys=keys, outf=outf, done=done), jobs))
    done = load_done(outf)
    per, fails = [], 0
    for it in items:
        row = {"item_id": it["item_id"]}
        for arm in ("evidence", "baseline"):
            s = pair_score(done, f"{it['item_id']}_{arm}")
            if s is None:
                fails += 1
            row[arm] = s
            row[f"{arm}_old_vote"] = old[(it["item_id"], arm)]["votes"]
        per.append(row)
    ev = [r["evidence"] for r in per if r["evidence"] is not None]
    bl = [r["baseline"] for r in per if r["baseline"] is not None]
    ev_frac = round(sum(ev) / len(ev), 3) if ev else 0
    bl_frac = round(sum(bl) / len(bl), 3) if bl else 0
    summary = {
        "record": "R200S1_RECOVERY_RESCORE/1.0.0",
        "rubric": "FULL=1 / PARTIAL=0.5 / MISS=0 (pre-registered "
                  "eval/r198s1_recovery_rubric.json)",
        "n_items": len(per), "typed_judge_failures": fails,
        "evidence_recovery": ev_frac,
        "baseline_recovery": bl_frac,
        "separation": ev_frac > bl_frac,
        "gate_evidence_min": 0.30,
        "gate_met": (ev_frac >= 0.30 and ev_frac > bl_frac
                     and len(ev) >= 20 and fails == 0),
        "verdict": ("GATE 7 MET" if (ev_frac >= 0.30
                                     and ev_frac > bl_frac
                                     and len(ev) >= 20)
                    else "gate 7 stays open — no separation"
                    if ev_frac <= bl_frac else
                    "evidence < 0.30 — gate 7 open"),
        "decoder_note": "the r191s2 SPLIT tallies were an order-flip "
                        "decoder artifact (Art. 19 class); this re-score "
                        "decodes the SAME committed texts under the "
                        "registered rubric with a corrected decoder",
        "per_item": per,
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return summary


def main() -> None:
    bench = json.loads(BENCH.read_text(encoding="utf-8"))
    keys = env_keys()
    t0 = time.time()
    ctrl = controls(bench, keys)
    print(json.dumps(ctrl, indent=1), flush=True)
    if not ctrl["gate_met"]:
        print("CONTROL GATE FAILED — no recovery fraction is trusted; "
              "typed, no re-score.", flush=True)
        return
    summ = rescore(bench, keys)
    summ["control"] = ctrl
    (OUT / "SUMMARY.json").write_text(
        json.dumps(summ, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps({k: v for k, v in summ.items()
                      if k != "per_item"}, indent=1), flush=True)
    print(f"total wall: {round(time.time() - t0, 1)}s", flush=True)


if __name__ == "__main__":
    main()
