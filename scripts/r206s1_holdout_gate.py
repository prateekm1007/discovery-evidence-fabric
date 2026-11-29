#!/usr/bin/env python3
"""r206s1_holdout_gate.py — owner R206 D3: the sealed-holdout custody
gate (typed BLOCKED until the owner releases the plaintext).

CUSTODY (Art. 28 addendum (a)): the holdout was AUTHORED by the
auditor (24 adult#001-008 episodes, DISJOINT from the DEV adolescent
patients); the plaintext stays in the AUDITOR's custody; only its
SHA-256 (327fda62...) is committed. This gate is the run-time
integrity check: when the owner releases the plaintext at the one-shot
run, this script verifies it against the committed SHA and refuses on
mismatch (fail-closed, Art. 3). No plaintext is ever committed.

ONE-SHOT DISCIPLINE (Art. 29(c)): a holdout evaluation consumes the
seal. This gate writes a consumption marker BEFORE any evaluation
runs; a second evaluation attempt is REFUSED (HOLDOUT_ALREADY_
CONSUMED). The DEV-tuned recipe runs ONCE, no tuning, no re-roll.

Usage:
  python3 scripts/r206s1_holdout_gate.py verify <path-to-released-plaintext>
  python3 scripts/r206s1_holdout_gate.py status
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SHA_FILE = REPO / "eval" / "r204_medical_device_holdout_sha.json"
CONSUMPTION = REPO / "eval" / "r206s1_holdout_consumption.json"
EXPECTED_SHA = ("327fda6243c163dd8d811848b030ede043d4c939d873ed702"
                "1c1ff8b59ff7d59")
EXPECTED_N = 24


class GateRefused(Exception):
    """A typed refusal from the holdout custody gate (Art. 3)."""

    def __init__(self, state: str, detail: str):
        self.state = state
        self.detail = detail
        super().__init__(f"{state}: {detail}")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def status() -> dict:
    consumed = CONSUMPTION.exists()
    return {
        "expected_sha256": EXPECTED_SHA,
        "plaintext_released_and_verified": False,   # set by verify()
        "consumed": consumed,
        "consumption_record": json.loads(
            CONSUMPTION.read_text(encoding="utf-8")) if consumed
        else None,
        "state": ("CONSUMED — the one-shot seal is spent; further "
                  "evaluation refused" if consumed else
                  "SEALED — awaiting the owner's plaintext release at "
                  "the one-shot run (only after the DEV gate passes)"),
    }


def verify(plaintext_path: str, consume: bool = False) -> dict:
    """Verify the released holdout plaintext against the committed
    SHA; with consume=True, mark the seal spent (the one-shot run).
    TYPED REFUSALS: missing file, SHA mismatch, bad schema, already
    consumed. On success returns the episode list for the harness."""
    p = Path(plaintext_path)
    if not p.exists():
        raise GateRefused("HOLDOUT_PLAINTEXT_MISSING",
                          f"{plaintext_path} does not exist — the "
                          "owner's release is required (Art. 28 "
                          "addendum (a); the builder never authors "
                          "holdout content)")
    digest = _sha256_file(p)
    if digest != EXPECTED_SHA:
        raise GateRefused(
            "HOLDOUT_SHA_MISMATCH",
            f"released plaintext sha256={digest} != committed "
            f"{EXPECTED_SHA} — fail closed; never evaluate "
            "unverified bytes (the owner's kill condition for D3)")
    if CONSUMPTION.exists():
        raise GateRefused(
            "HOLDOUT_ALREADY_CONSUMED",
            "the one-shot seal is spent — a second evaluation is "
            "refused (Art. 29(c) one generation for one-shot work)")
    doc = json.loads(p.read_text(encoding="utf-8"))
    episodes = doc.get("episodes") if isinstance(doc, dict) else doc
    if not isinstance(episodes, list) or len(episodes) != EXPECTED_N \
            or not all(isinstance(e, dict) and e.get("patient")
                       for e in episodes):
        raise GateRefused(
            "HOLDOUT_SCHEMA_INVALID",
            f"expected {EXPECTED_N} episode objects with patient "
            f"fields; got {type(episodes).__name__}"
            f" len={len(episodes) if isinstance(episodes, list) else '?'}")
    # the patients must be DISJOINT from the DEV set (the committed
    # freshness axis, Art. 13)
    dev = json.loads((REPO / "eval" / "r204_medical_device_dev_set.json")
                     .read_text(encoding="utf-8"))
    dev_patients = {e["patient"] for e in dev["episodes"]}
    hold_patients = {e["patient"] for e in episodes}
    if hold_patients & dev_patients:
        raise GateRefused(
            "HOLDOUT_NOT_DISJOINT",
            f"patient overlap with the DEV set: "
            f"{sorted(hold_patients & dev_patients)} — the holdout "
            "must be fresh problems (Art. 13)")
    if consume:
        CONSUMPTION.write_text(json.dumps({
            "state": "CONSUMED",
            "consumed_at": datetime.now(
                timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "verified_sha256": digest,
            "n_episodes": len(episodes),
            "by": "r206s1_holdout_gate (claim c-0325)",
            "note": "one-shot marker written BEFORE evaluation; the "
                    "DEV-tuned recipe runs once, no tuning, no re-roll",
        }, indent=1) + "\n", encoding="utf-8")
    return {"sha256": digest, "n_episodes": len(episodes),
            "patients": sorted(hold_patients),
            "consumed_marker_written": consume}


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] == "status":
        print(json.dumps(status(), indent=1))
        return 0
    if sys.argv[1] == "verify":
        consume = "--consume" in sys.argv
        try:
            res = verify(sys.argv[2], consume=consume)
        except GateRefused as e:
            print(json.dumps({"state": e.state, "detail": e.detail},
                             indent=1))
            return 1
        print(json.dumps(res, indent=1))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
