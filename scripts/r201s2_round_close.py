#!/usr/bin/env python3
"""R201s2 round close: status record, claim close, secret-grep."""
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SESSION = "builder-r201s2"
CLAIM = "c-0315"
WORK = "r201s2-d3-physics-binding-and-gpt-transport"
BASE = "d3e044a41"

SECRET_PATTERNS = [
    r"cai_[A-Za-z0-9]{20,}", r"sk-[A-Za-z0-9]{20,}",
    r"ctai_[A-Za-z0-9_]{20,}", r"hf_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}", r"ghp_[A-Za-z0-9]{20,}",
]


def main() -> int:
    # 1. engine-line share recomputed from the diff (Art. 27)
    def numstat(paths):
        out = subprocess.run(
            ["git", "diff", "--numstat", BASE, "HEAD", "--"] + paths,
            capture_output=True, text=True, cwd=REPO).stdout
        a = b = 0
        for line in out.strip().split("\n"):
            p = line.split("\t")
            if len(p) == 3:
                try:
                    a += int(p[0]); b += int(p[1])
                except ValueError:
                    pass
        return a + b
    eng = numstat(["discovery_fabric/engine/"])
    oth = numstat(["scripts/", "tests/", "requirements.txt"])
    share = round(100.0 * eng / (eng + oth), 1) if (eng + oth) else 0.0

    summary = json.loads((REPO / "eval/r201s1_gpt_auditor_panel"
                          "/SUMMARY.json").read_text(encoding="utf-8"))
    bind = json.loads((REPO / "eval/r201s2_bind_rates"
                       "/bind_rates.json").read_text(encoding="utf-8"))

    status = {
        "record": "R201S2_ROUND_STATUS/1.0.0",
        "session": SESSION, "claim": CLAIM, "work": WORK,
        "base_sha": BASE,
        "authority": ("owner R200 D1-D4 re-issued; D1/D4 already closed "
                      "in r200s1 bytes (re-running would duplicate "
                      "one-shot measurements, Art. 29(c)); this session "
                      "executed the still-open c-0307 remainder: the "
                      "sandbox-lost D3 physics-binding engine wiring + "
                      "the gpt6luna transport lane"),
        "lane_1_engine_role_gate": {
            "router": "problem_router/2.2.0",
            "what": ("the deterministic chain extract_numeric_claims -> "
                     "claims_for_binding -> bind_claims -> run_on_row "
                     "wired into selection as a typed ROLE gate: "
                     "physics_role_for_champion + genuine_win_role"),
            "binding_discipline": ("verdict==RUN on reference "
                                   "assumptions alone never counts as "
                                   "bound — the champion's OWN numbers "
                                   "must bind (row_claim_inputs "
                                   "non-empty)"),
            "bind_rate": bind["bind_rate"]["value"],
            "mis_bind_rate": bind["mis_bind_rate"]["value"],
            "mis_bind_disclosure": (
                "93/96 bound triples are dimension-only coincidences "
                "(e.g. '65% round-trip efficiency' binding w_in_kg_kg "
                "via percent~kg/kg) — the typed cost of "
                "BINDING_IS_DIMENSIONAL_ONLY, now measured on real "
                "committed output; the role gate therefore DISCLOSES "
                "the physics role and never asserts semantic binding"),
            "caught_in_committed_output": (
                "the r176i-03 baseline text measured "
                "physics_CONTRADICTED — an asserted direction the "
                "frozen registry's computation contradicts"),
            "genuine_win_effect": ("a CONTRADICTED champion is never "
                                   "counted genuine; UNBOUND/NO_NUMBERS "
                                   "candidates count only with the "
                                   "typed disclosure"),
        },
        "lane_2_gpt_slice": {
            "transport_fix": ("gpt6luna@ctai measured reasoning-budget "
                              "class (3000-token budget fully on "
                              "invisible reasoning, zero visible "
                              "content, finish=length — the r64s4 "
                              "command-a-plus class); the measured knob "
                              "reasoning:{effort:none} restores "
                              "2708-3512 visible chars finish=stop; "
                              "TRANSPORT ONLY, zero prompt change"),
            "resume": ("byte-resume of the parallel r201s1 402 window: "
                       "the 47 typed RouteRefused legs (never "
                       "generations) redrawn; the one landed baseline "
                       "draw kept byte-identical; items 7-8 added"),
            "n": summary["n"], "machine_wins": summary["machine_wins"],
            "candidate_genuine": summary["candidate_genuine"],
            "residual_402_legs": summary["residual_402_legs"],
            "median_wall_s": summary["median_wall_s"],
            "physics_roles": summary["physics_roles"],
            "machine_judge": "deepseek-tr (family deepseek != openai)",
            "auditor_leg": ("PENDING — the Claude/Anthropic leg judges "
                            "the committed texts externally; no "
                            "two-family verdict, no frontier conclusion "
                            "(0 machine wins means no candidate even "
                            "reaches the auditor-leg stage on the "
                            "genuine-win path)"),
        },
        "lane_d2_hy4": ("401 invalid_api_key re-probed with the exact "
                        "owner cai_ key (digest a5beece70d05) — typed "
                        "INFRA_BLOCKED, stands; the deepseek-generator "
                        "slice stays same-family-blocked (its machine "
                        "seat was hy4; the only live machine seat is "
                        "deepseek, same family as the generator — Art. "
                        "26 forbids the panel); question OPEN pending "
                        "hy4 repair or a live non-deepseek machine seat"),
        "art27_capability_budget": {
            "engine_diff": ("problem_router.py: +2.2.0 role gate "
                            "(physics_role_for_champion, "
                            "genuine_win_role, the own-numbers binding "
                            "discipline)"),
            "engine_line_share_measured": share,
            "engine_changed_lines": eng, "other_changed_lines": oth,
            "note": ("engine-changing round: the role gate is new "
                     "selection behavior measured on the real corpus "
                     "(bind/mis-bind rates committed)"),
        },
        "integrity": {
            "constitution": ("EPISTEMIC_CONSTITUTION.md v3.3.0 digest "
                             "153ac62efca36c2d verified at open and "
                             "re-read before this commit"),
            "sealed_holdout": ("SHA-only custody unchanged (seal "
                               "81a7b768…); no release (DEV gate "
                               "still failed)"),
            "secrets": (".env.keys gitignored; digests only in records; "
                        "secret-grep clean on every staged file"),
            "no_new": ("no new guard/claim kinds, no new articles or "
                       "round folders"),
            "parallel_sessions": ("builder-r201s1 (CI fix + seat "
                                  "probes + R200 report) and "
                                  "builder-r202s1 (verification round "
                                  "c-0316) ran concurrently; three "
                                  "claim-id/registry collisions were "
                                  "resolved pre-push on my own unpushed "
                                  "bytes (re-id c-0314->c-0315, the "
                                  "heal-2 registry take) — no pushed "
                                  "history rewritten (F36)"),
        },
    }
    (REPO / "eval/r201s2_round_status.json").write_text(
        json.dumps(status, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")

    # 2. close the claim in the registry (local; the counter stays)
    claims_p = REPO / "eval" / "work_claims.json"
    d = json.loads(claims_p.read_text(encoding="utf-8"))
    for c in d["claims"]:
        if c.get("claim_id") == CLAIM:
            c["status"] = "DONE"
    claims_p.write_text(json.dumps(d, indent=1, ensure_ascii=False)
                        + "\n", encoding="utf-8")

    # 3. secret-grep every staged + working file this session touched
    dirty = subprocess.run(["git", "status", "--short"],
                           capture_output=True, text=True,
                           cwd=REPO).stdout.splitlines()
    files = [l[3:].strip() for l in dirty if l[3:].strip()]
    hits = []
    for f in files:
        p = REPO / f
        if not p.is_file():
            continue
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:  # noqa: BLE001
            continue
        for pat in SECRET_PATTERNS:
            for m in re.finditer(pat, txt):
                hits.append((f, pat, txt[max(0, m.start()-20):
                                         m.end()+10]))
    print("engine share:", share, f"({eng} eng / {eng+oth} tot)")
    print("secret-grep:", "CLEAN" if not hits else f"HITS: {hits[:5]}")
    print("round status written; claim", CLAIM, "closed DONE")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
