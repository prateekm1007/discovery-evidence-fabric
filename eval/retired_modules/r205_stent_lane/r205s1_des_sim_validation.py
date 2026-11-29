#!/usr/bin/env python3
"""r205s1_des_sim_validation.py — Direction 1 validation.

Runs the committed drug-eluting-stent simulator on its OWN typed
controls (never invented DEV items) and verifies the owner-declared DEV
set by SHA before using it. A missing DEV file is typed
MISSING_OWNER_INPUT — no dataset is fabricated to satisfy an accept
condition.
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from discovery_fabric.engine import drug_eluting_stent_simulator as des  # noqa: E402

DEV = REPO / "eval" / "r204_medical_device_dev_set.json"
DEV_SHA = "ad19cdaa99d6e7b2f1e92993a0c46b408fb92003ecd3444c48bbc3809a0116b1"
OUT = REPO / "eval" / "r205s1_des_sim_validation"
OUT.mkdir(exist_ok=True)


def main() -> None:
    dev_status = {"present": DEV.exists(), "declared_sha256": DEV_SHA}
    if DEV.exists():
        got = hashlib.sha256(DEV.read_bytes()).hexdigest()
        dev_status["actual_sha256"] = got
        dev_status["sha_match"] = (got == DEV_SHA)
    else:
        dev_status.update({"actual_sha256": None, "sha_match": False,
                           "status": "MISSING_OWNER_INPUT"})

    t0 = time.perf_counter()
    controls = des.controls()
    wall = time.perf_counter() - t0
    scalars = {k: v.get("score") for k, v in controls.items()
               if isinstance(v, dict)}
    nan = any(v is None for v in scalars.values())
    record = {
        "record": "R205S1_DES_SIM_VALIDATION/1.0.0",
        "simulator": des.SIM_VERSION,
        "dev_set": dev_status,
        "controls": controls,
        "control_wall_s": round(wall, 4),
        "per_sim_wall_s": round(wall / max(1, len(controls)), 4),
        "wall_budget_s": 5.0,
        "within_budget": wall <= 5.0,
        "no_nan": not nan,
        "separation": controls.get("separation", False),
        "accepted": (dev_status.get("sha_match", False)
                     and wall <= 5.0 and not nan
                     and controls.get("separation", False)),
        "kill_conditions": "simulator fails all 24 DEV items within 120 s "
                           "OR emits NaN -> retire",
        "disclosure": "DEV set not committed at this SHA — accept condition "
                      "on 24 real problems NOT executed; only typed engine "
                      "controls were run. No dataset fabricated.",
    }
    (OUT / "SUMMARY.json").write_text(
        json.dumps(record, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(json.dumps({k: v for k, v in record.items() if k != "controls"},
                     indent=1))


if __name__ == "__main__":
    main()
