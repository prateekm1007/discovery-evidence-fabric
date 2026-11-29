#!/usr/bin/env python3
"""R201S1 lane records (claim c-0313): seat probe v2 + round status.

Writes:
  eval/r201s1_seat_probe.json  — the corrected-model-id probe results
  eval/r201s1_round_status.json — the typed round record for every lane
"""
import json
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def write(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    print("wrote", path)


def main() -> None:
    seat = {
        "record": "R201S1_SEAT_PROBE/1.0.1",
        "probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "correction": (
            "v1 of this record used the owner-brief model ids verbatim "
            "(deepseek-v4.1-flash-1017 / gpt-6-luna / hy4-flash:free) and "
            "read 404/500/401; the providers require router-prefixed ids "
            "(deepseek/... and openai/...) — the route_adapter registry "
            "already carries the correct ids. This version records both "
            "the bare-id and the corrected-id probe results."),
        "probes": {
            "agnes[Y]": {"status": 200, "ok": True,
                         "note": "generator default; both vault keys live"},
            "agnes[2]": {"status": 200, "ok": True},
            "deepseek-tr": {
                "bare_id": {"model": "deepseek-v4.1-flash-1017",
                            "status": 404, "code": "model_not_found"},
                "corrected_id": {
                    "model": "deepseek/deepseek-v4.1-flash-1017",
                    "status": 403, "code": "insufficient_user_quota"},
                "free_variant": {
                    "model": "deepseek/deepseek-v4.1-flash-1017-free",
                    "status": 200, "ok": True,
                    "note": "the LIVE machine-judge seat (same model, "
                            "free tier); this is the seat the JUDGES "
                            "registry already uses"},
                "ok": True,
            },
            "hy4-centai": {
                "corrected_id_tried": [
                    {"model": "hy4-flash:free", "status": 401,
                     "code": "invalid_api_key"},
                    {"model": "tencent/hy4-flash", "status": 401,
                     "code": "invalid_api_key"}],
                "status": 401, "ok": False,
                "note": "cent-ai rejects the owner-delivered cai_ key "
                        "(digest a5beece70d05 matches the brief exactly — "
                        "the key is correct as delivered; the provider "
                        "side rejects it)",
            },
            "gpt6luna-ctai": {
                "bare_id": {"model": "gpt-6-luna", "status": 500,
                            "code": "model_not_in_allowlist"},
                "corrected_id": {
                    "model": "openai/gpt-6-luna", "status": 200,
                    "ok_at_probe_time": True,
                    "note": "auth + allowlist PASS at tiny scale"},
                "at_draw_scale": {
                    "status": 402,
                    "detail": "Insufficient balance: need 1000, have "
                              "0.0000000000",
                    "note": "the balance restore was sub-cent residue: "
                            "one ~18-token probe passed, every "
                            "strat-prompt draw 402s. 47/48 calls in the "
                            "r201s1 D3 run typed payment_required; ONE "
                            "full baseline draw (item-01 baseline-1) "
                            "landed before the residue drained."},
                "ok": False,
            },
        },
        "live_seats": ["agnes[Y]", "agnes[2]",
                       "deepseek-tr (free variant)"],
        "consequence": {
            "D1_rediscovery": (
                "machine legs available (deepseek free variant); the "
                "r200s1 re-score STANDS (evidence 0.156 vs baseline "
                "0.100, separation strict, gate 7 open at <0.30; kill "
                "condition 'no separation' NOT met — arm alive)"),
            "D2_hy4_probe": (
                "INFRA_BLOCKED: hy4@cent-ai 401 invalid_api_key on the "
                "exact owner-delivered key (both bare and prefixed ids); "
                "the D2 kill criterion fires — hy4 stays dead, and the "
                "deepseek-generator compute-matched slice CANNOT run "
                "(its machine-judge seat WAS hy4; the only other "
                "machine seat is deepseek itself, same family as the "
                "deepseek generator — Art. 26 forbids it). The "
                "deepseek-generator question stays OPEN pending a live "
                "non-deepseek machine seat or the hy4 key repair "
                "(owner action)."),
            "D3_gpt_gen": (
                "INFRA_BLOCKED (Art. 15): ctai balance restore was "
                "sub-cent residue — 200/PONG at 18 tokens, then 402 "
                "need-1000-have-0.0000000000 at draw scale on 47/48 "
                "calls; ONE full gpt-6-luna baseline draw (r176i-01 "
                "baseline-1, tin site-poison mechanism) committed in "
                "full. No frontier conclusion; the gpt-6-luna question "
                "stays OPEN (needs a REAL ctai balance restore — owner "
                "action, the 'need 1000' floor)."),
            "D4_tails": (
                "COMPLETE (r200s1 bytes): latency 24/24 median 65.8s / "
                "p95 99.1s / max 6 calls (all gates pass); ablation "
                "24/24 -> 3W/19T/2L, paired delta +1, sign p=0.5, CI "
                "[-0.140,+0.224] includes 0 -> PRUNE confirmed"),
        },
    }
    write(REPO / "eval" / "r201s1_seat_probe.json", seat)

    status = {
        "record": "R201S1_ROUND_STATUS/1.0.0",
        "session": "builder-r201s1",
        "claim": "c-0313",
        "base": "1cff432d6",
        "authority": (
            "owner R201 brief (the R200 directions stand unchanged; the "
            "R200 coder report was MISSING — this round delivers it "
            "from the committed bytes)"),
        "r200_missing_report_recovered": {
            "finding": (
                "the r200s1 session executed all four owner lanes and "
                "CLOSED them at 1cff432d6 (ec5b69437 -> 59abe0dbf -> "
                "1cff432d6, pushed to main=queue=claims/next) but never "
                "delivered the coder report — the owner prompt carried "
                "the unpopulated placeholder, and the auditor held "
                "score 2 on 'no new work landed', which was a stale "
                "viewport (Art. 7), not the repo state"),
            "d1": ("control AUC 1.0 (KM 2.0 / KX 0.031, two-component "
                   "rubric); registered 0-1-scale re-score: evidence "
                   "0.156 vs baseline 0.100 — separation strict, gate "
                   "7 NOT MET (<0.30); the first SUMMARY 0.312 was a "
                   "0-2-scale unit error, corrected in VERIFY.json, "
                   "never asserted; arm ALIVE (kill condition was 'no "
                   "separation')"),
            "d2": "hy4@cent-ai 401 -> INFRA_BLOCKED (kill criterion)",
            "d3": ("ctai balance restored at session open then drained "
                   "mid-session; 47/48 calls typed 402; ONE full "
                   "departure draw (r176i-02 thermoelectric) committed "
                   "in full; INFRA_BLOCKED, question OPEN"),
            "d4": ("latency 24/24 (median 65.8s, p95 99.1s, max 6 "
                   "calls — every gate passes); ablation 24/24 (3W/19T/"
                   "2L, delta +1, sign p=0.5, CI includes 0) -> PRUNE "
                   "confirmed"),
            "ci": ("the 1cff432d6 CI-fix commit added the fetch-all "
                   "step to the certify job ONLY; the FAILING job is "
                   "fast-check — this session completed the fix "
                   "(41c84f29c) and verified it in a fresh shallow "
                   "clone (12/12 PASS with fetch, exit-128 repro "
                   "without)"),
        },
        "r201_lanes": {
            "ci_fix_completion": {
                "commit": "41c84f29c",
                "detail": ("fast-check job now fetches "
                           "'+refs/heads/*:refs/remotes/origin/*' (the "
                           "certify/r11_queue_surface precedent); "
                           "verified: fresh shallow clone of "
                           "queue/dev12_r7 reproduces the CI failure "
                           "without fetch (exit 128 on git show "
                           "origin/audit/r11-auditor-verdict-20261114) "
                           "and passes 12/12 with it; the failing CI "
                           "step's suites pass locally 7/7"),
                "art27": "no capability change — CI wiring only",
            },
            "d2_hy4_reprobe": (
                "INFRA_BLOCKED: 401 invalid_api_key on the exact "
                "owner-delivered key (digest verified a5beece70d05); "
                "both hy4-flash:free and tencent/hy4-flash rejected. "
                "Consequence for the deepseek-generator slice: its "
                "machine-judge seat was hy4; the only live machine "
                "seat (deepseek free variant) is SAME-FAMILY as the "
                "deepseek generator — Art. 26 forbids the panel. "
                "deepseek-generator question OPEN pending hy4 key "
                "repair or a live non-deepseek machine seat (owner "
                "action)."),
            "d3_gpt_generator_probe": {
                "verdict": "INFRA_BLOCKED (Art. 15)",
                "detail": (
                    "ctai model id corrected to openai/gpt-6-luna "
                    "(auth + allowlist pass); balance restore was "
                    "sub-cent residue: 18-token probes returned 200 "
                    "PONG, every strat-prompt draw returned 402 "
                    "need-1000 have-0.0000000000. The committed run "
                    "record: 6 items, 47/48 generation calls "
                    "TYPED_GEN_FAILURE payment_required, ONE full "
                    "baseline draw (r176i-01 baseline-1, tin "
                    "site-poison on the shared iron electrode) landed "
                    "and is committed in full; no machine verdicts "
                    "(no champion/baseline pair completed); summary "
                    "typed PENDING_AUDITOR, no frontier conclusion"),
                "needs": ("a REAL ctai balance restore (the 'need "
                          "1000' floor) — owner action; on restore the "
                          "committed instrument re-runs as-is"),
            },
            "d1_rediscovery": (
                "no new measurement this round (the owner D1 was "
                "EXECUTED and closed in r200s1; re-running would "
                "duplicate the one-shot measurement, Art. 29(c)); the "
                "auditor Claude leg on the committed control texts "
                "remains PENDING_AUDITOR (owner/auditor side)"),
            "d4_tails": (
                "no new measurement (complete in r200s1 bytes; "
                "re-running would duplicate)"),
        },
        "score_position": (
            "no gate passed this round: gate 4 both probes "
            "INFRA_BLOCKED (owner actions pending: ctai real balance, "
            "hy4 key); gate 7 open at 0.156<0.30 with separation; "
            "tails complete. Auditor-held score 2 stands until the "
            "auditor reads the r200s1+201s1 bytes."),
        "pushed_sha": None,  # filled after push by the closer script
    }
    write(REPO / "eval" / "r201s1_round_status.json", status)


if __name__ == "__main__":
    main()
