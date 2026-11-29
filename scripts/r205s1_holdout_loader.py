#!/usr/bin/env python3
"""r205s1_holdout_loader.py — Direction 3: sealed holdout integrity.

The loader NEVER prints or copies holdout plaintext. It reads the file
only to compute its SHA-256 and to count records when the SHA matches.
An absent file or a mismatch is a typed INFRA/MISSING state (Art. 3),
not a failed gate and never a scientific result.

The one-shot harness is deliberately a STUB: it refuses to run until
(a) the SHA verifies and (b) the owner supplies the run authorization
record. No tuning, no re-roll, no second pass.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HOLDOUT = REPO / "eval" / "r204_medical_device_holdout_set.json"
EXPECTED = "d987c9f06acef3bc55337d01078d6d2ad5fc9b6960ee703e42a907c257678582"
AUTH = REPO / "eval" / "r205s1_holdout_authorization.json"
OUT = REPO / "eval" / "r205s1_holdout_loader"
OUT.mkdir(exist_ok=True)


def verify() -> dict:
    if not HOLDOUT.exists():
        return {"status": "MISSING_OWNER_INPUT", "path": str(HOLDOUT.relative_to(REPO)),
                "declared_sha256": EXPECTED, "actual_sha256": None,
                "n_items": None}
    digest = hashlib.sha256(HOLDOUT.read_bytes()).hexdigest()
    if digest != EXPECTED:
        return {"status": "SHA_MISMATCH", "declared_sha256": EXPECTED,
                "actual_sha256": digest, "n_items": None}
    doc = json.loads(HOLDOUT.read_text(encoding="utf-8"))
    items = doc["items"] if isinstance(doc, dict) and "items" in doc else doc
    return {"status": "VERIFIED", "declared_sha256": EXPECTED,
            "actual_sha256": digest, "n_items": len(items),
            "n_expected": 24, "n_ok": len(items) == 24}


def one_shot_harness() -> dict:
    v = verify()
    if v["status"] != "VERIFIED" or not v.get("n_ok"):
        return {"status": "REFUSED", "reason": "holdout not verified",
                "verification": v}
    if not AUTH.exists():
        return {"status": "REFUSED",
                "reason": "owner run authorization absent — one-shot "
                          "holdout is owner-gated (Art. 28 addendum)",
                "verification": v}
    return {"status": "READY", "verification": v,
            "note": "single pass, no tuning, no re-roll — harness body "
                    "must be supplied by the owner-authorized run record"}


def main() -> None:
    v = verify()
    h = one_shot_harness()
    (OUT / "verification.json").write_text(
        json.dumps({"verification": v, "harness": h}, indent=1,
                   ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"verification": v, "harness_status": h["status"]},
                     indent=1))


if __name__ == "__main__":
    main()
