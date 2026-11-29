#!/usr/bin/env python3
"""R201S2 claim registration (Art. 29(b) claim-before-work).

Work: r201s2-d3-physics-binding + the gpt6luna transport fix under the
STILL-OPEN owner-R200 claim c-0307 (r200s1-d1d2d3-brief-execution, lease
live to 2026-11-30T03:00Z). The prior session's post-close work on
exactly this scope (commit 8d17d347d + the crashed D2 slice) was lost in
a sandbox recycle before push — this session re-derives it from tip.

Two lanes, one claim (the c-0307 scope names both):
  1. ENGINE (D3 physics binding): the deterministic binding chain
     (extract_numeric_claims -> claims_for_binding -> bind_claims ->
     run_on_row) exists as modules with NO production call site. Wire it
     into the dev-slice selection path as a typed ROLE gate (role check),
     measure bind-rate + mis-bind-rate on 5 committed real texts,
     problem_router/2.2.0. Zero LLM, zero network, zero quota.
  2. TRANSPORT (D3 generator slice): gpt6luna@ctai is FUNDED (200) but
     MEASURED reasoning-budget class — the full 3000-token budget
     consumed by invisible reasoning, ZERO visible chars, finish=length
     (the same class that falsified command-a-plus in r64s4).
     MEASURED FIX: body["reasoning"]={"effort":"none"} -> 2708-3512
     visible chars, finish=stop (probe bytes in the claim note). This is
     a TRANSPORT knob (the route_adapter thinking_disabled precedent),
     never a prompt/epistemic change. With the seat live, resume the
     gpt6luna 4+4 DEV slice (machine judge deepseek-tr; auditor Claude
     leg external, PENDING — never counted).

No new guard/claim kinds, no new articles or round folders; sealed
holdout untouched (SHA only); digests only for keys. Engine commits
carry >=30% changed engine lines (Art. 27).
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAIMS = REPO / "eval" / "work_claims.json"

SESSION = "builder-r201s2"
WORK_ID = "r201s2-d3-physics-binding-and-gpt-transport"
CLAIM_ID = "c-0314"


def main() -> int:
    d = json.loads(CLAIMS.read_text(encoding="utf-8"))
    claims = d["claims"]

    if any(c["claim_id"] == CLAIM_ID for c in claims):
        print(f"{CLAIM_ID} already registered — abort (no duplicate)")
        return 1
    # sanity: no other OPEN EXECUTOR claim on the same work_id (Art. 29(c))
    if any(c.get("work_id") == WORK_ID and c.get("role") == "EXECUTOR"
           and c.get("status") == "OPEN" for c in claims):
        print(f"an OPEN EXECUTOR claim on {WORK_ID} exists — stand down")
        return 1
    # the parallel session's open claim is on a DIFFERENT work_id (CI fix)
    for c in claims:
        if c.get("status") == "OPEN" and c.get("role") == "EXECUTOR" \
                and c.get("session_id") != SESSION:
            print(f"parallel OPEN claim noted: {c['work_id']} "
                  f"({c['session_id']}) — disjoint lanes, no collision")

    ids = [c["claim_id"] for c in claims]
    print("last claim id in registry:", ids[-1])

    d.setdefault("sessions", {})
    d["sessions"].setdefault(SESSION, {
        "registered_at": "2026-11-29T08:40:00Z",
        "note": "R201 second session: re-derives the sandbox-lost post-close "
                "work under the still-open owner-R200 claim c-0307 — the D3 "
                "physics-binding engine wiring (role gate, bind/mis-bind "
                "rates, router 2.2.0) and the gpt6luna reasoning-budget "
                "transport fix + generator slice resume. Parallel to "
                "builder-r201s1 (CI fix + seat probes + R200 report) on "
                "disjoint paths.",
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
        "claimed_at": "2026-11-29T08:40:00Z",
        "lease_expiry": "2026-11-30T08:40:00Z",
        "base_sha": base_sha,
        "scope": "Owner R200 D3 lanes under the still-open c-0307 scope: "
                 "(1) wire the deterministic physics-binding chain "
                 "(extract_numeric_claims -> claims_for_binding -> "
                 "bind_claims -> run_on_row) into the selection path as a "
                 "typed ROLE gate; measure bind-rate + mis-bind-rate on the "
                 "5 real committed r176 texts; problem_router/2.2.0. "
                 "(2) gpt6luna@ctai transport: the seat is funded but "
                 "reasoning-budget class on generation calls — apply the "
                 "measured reasoning-effort transport knob and resume the "
                 "4+4 DEV slice with machine judge deepseek-tr, full draw "
                 "texts committed, auditor leg PENDING. Zero-LLM lane 1; "
                 "lane 2 spends only the already-authorized slice calls.",
        "artifact_paths": [
            "discovery_fabric/engine/problem_router.py",
            "discovery_fabric/engine/route_adapter.py",
            "discovery_fabric/engine/onrow_physics.py",
            "scripts/r201s2_*.py",
            "eval/r201s2_*/",
            "eval/r201s2_*.json",
            "tests/test_r201s2_*.py",
            "eval/r201s2_round_status.json",
        ],
        "note": "Seat probe bytes (r201s2_seat_probe.json): hy4 401 "
                "(INFRA_BLOCKED typed, stands from R200); deepseek-tr 200 "
                "live; gpt6luna-ctai 200 FUNDED — pong at small budget, "
                "empty-content finish=length at 3000 on generation calls; "
                "reasoning:{effort:none} measured to restore 2708-3512 "
                "visible chars finish=stop (the route_adapter "
                "thinking_disabled precedent — transport only, no prompt "
                "change). agnes 200. Sealed holdout SHA-only; no new "
                "guard/claim kinds, articles or round folders; digests "
                "only for keys.",
    })

    CLAIMS.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    print(f"registered {CLAIM_ID} ({WORK_ID}) — status OPEN, lease 24h")
    print("next: commit work_claims.json, push queue (the push is the lock)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
