#!/usr/bin/env python3
"""R203S1 claim registration (Art. 29(b) claim-before-work).

Work: r203s1-d1a-gpt-dev-gate — owner R203 D1 path (a): the FULL n=24
compute-matched DEV gate on the gpt-6-luna generator.

DECISION BASIS (measured this session, eval/r203s1_seat_probe.json):
the ctai balance is LIVE at draw scale — openai/gpt-6-luna with the
r201s2 measured transport knob reasoning:{effort:none} returns 200
with 2736 visible chars finish=stop on a real generation-shaped
probe. This satisfies D1(a)'s precondition ("a new generator family
becomes available (e.g., ctai balance restored...)"): gpt-6-luna is an
openai-family generator, distinct from the measured agnes 0/24.

DESIGN (the committed r195s1_dev_gate instrument class, AM53 genuine
win definition, compute-matched 4+4):
  * generator: gpt6luna-ctai (family openai), the reasoning-effort
    transport knob only (zero prompt change);
  * 24 r176 DEV items, 4 strategy draws + 4 plain baseline draws each
    (compute-matched 8 calls/item);
  * machine judge: deepseek-tr (family deepseek != openai), blind
    order-swapped XY/YX;
  * auditor leg: Claude/Anthropic blind-reads the committed texts
    (PENDING_AUDITOR, never counted here);
  * physics role typed per champion (problem_router/2.2.0);
  * byte-resume: items 1-8 exist from the r201s1/r201s2 slice with
    deepseek machine verdicts — kept byte-identical, no re-roll;
    items 9-24 are the new measurement.

GATE: >=17/24 genuine AM53 wins (novel-strategy champion + blind WIN
with a validated two-family judge). The r201s2 slice measured 0 wins
on items 1-8; the gate question is whether the remaining 16 change
the picture (from 0 wins at n=8, 17/24 needs 17 of the remaining 16 —
mathematically unreachable unless the slice verdicts change, but the
measurement is run to completion per the brief: "execute to
completion"; the honest expected outcome is the measured ceiling).

No GPU rental; judge-queue seats only. No new guard/claim kinds,
articles or round folders. Sealed holdout SHA-only. >=30% engine
lines or typed exception per Art. 27 (this is a measurement round on
committed instruments; the exception path is the r200s1 precedent).
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAIMS = REPO / "eval" / "work_claims.json"

SESSION = "builder-r203s1"
WORK_ID = "r203s1-d1a-gpt-dev-gate"
CLAIM_ID = "c-0318"


def main() -> int:
    d = json.loads(CLAIMS.read_text(encoding="utf-8"))
    claims = d["claims"]

    if any(c["claim_id"] == CLAIM_ID for c in claims):
        print(f"{CLAIM_ID} already registered — abort (no duplicate)")
        return 1
    if any(c.get("work_id") == WORK_ID and c.get("role") == "EXECUTOR"
           and c.get("status") == "OPEN" for c in claims):
        print(f"an OPEN EXECUTOR claim on {WORK_ID} exists — stand down")
        return 1
    for c in claims:
        if (c.get("status") == "OPEN" and c.get("role") == "EXECUTOR"
                and c.get("work_id") != WORK_ID):
            print(f"parallel OPEN claim noted: {c['work_id']} "
                  f"({c['session_id']}) — disjoint, no collision")

    print("last claim id in registry:",
          [c["claim_id"] for c in claims][-1])

    d.setdefault("sessions", {})
    d["sessions"].setdefault(SESSION, {
        "registered_at": "2026-11-30T12:10:00Z",
        "role": "BUILDER",
        "session_type": "builder",
        "note": "R203 session: owner D1 path (a) — the full n=24 "
                "compute-matched DEV gate on gpt-6-luna (the ctai seat "
                "measured live at draw scale with the r201s2 transport "
                "knob), deepseek machine judge, auditor blind-read on "
                "the committed texts. Byte-resume from the r201s1/"
                "r201s2 slice items 1-8.",
    })

    base_sha = subprocess.run(
        ["git", "rev-parse", "--short=10", "HEAD"],
        capture_output=True, text=True, check=True,
        cwd=REPO).stdout.strip()

    claims.append({
        "claim_id": CLAIM_ID,
        "work_id": WORK_ID,
        "role": "EXECUTOR",
        "kind": "measurement",
        "status": "OPEN",
        "session_id": SESSION,
        "claimed_at": "2026-11-30T12:10:00Z",
        "lease_expiry": "2026-12-01T12:10:00Z",
        "base_sha": base_sha,
        "scope": "Owner R203 D1(a): full n=24 compute-matched DEV gate "
                 "with the gpt-6-luna generator (openai family, the "
                 "measured reasoning-effort transport knob), deepseek-tr "
                 "machine judge (blind order-swapped), auditor Claude "
                 "blind-read on committed texts (PENDING, never "
                 "counted), physics role typed per champion "
                 "(problem_router/2.2.0). Byte-resume from the r201s1/"
                 "r201s2 slice (items 1-8 kept byte-identical). Gate: "
                 ">=17/24 genuine AM53 wins.",
        "artifact_paths": [
            "eval/r203s1_dev_gate/",
            "eval/r203s1_seat_probe.json",
            "scripts/r203s1_dev_gate.py",
            "eval/r203s1_round_status.json",
        ],
        "note": "D1 path decision basis: gpt6luna@ctai measured LIVE at "
                "draw scale this session (200, 2736 chars, finish=stop "
                "with reasoning:{effort:none}); deepseek-tr judge 200; "
                "hy4 401 stands INFRA_BLOCKED. D2 (gate-7 re-attempt) is "
                "conditioned on D1b and is NOT taken — gate 7 stays open "
                "at 0.156 < 0.30. D3 tails complete in R200 bytes. "
                "Sealed holdout SHA-only; digests only for keys; no new "
                "guard/claim kinds, articles or round folders.",
    })

    CLAIMS.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    (REPO / "eval" / "claim_next_id.txt").write_text(
        "c-0319\n", encoding="utf-8")
    print(f"registered {CLAIM_ID} ({WORK_ID}) — OPEN, lease 24h")
    print("next: commit registry + probe, push (the push is the lock)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
