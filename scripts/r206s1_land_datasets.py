#!/usr/bin/env python3
"""r206s1_land_datasets.py — owner R206 D1(b)+(c): materialize the
simglucose DEV set + the holdout SHA-only custody file.

SOURCE OF AUTHORITY: the owner R206 brief, D1(b)/(c) verbatim episode
spec (the auditor authored both splits; the auditor's DEV SHA
9bcf5615... is the expected value I compute toward — the brief says
"materialize + commit the DEV set: 24 episodes = adolescent#001-008 x
scenarios S1=[[2,45],[8,70],[13,80]], S2=[[3,60],[9,50],[14,90]],
S3=[[2,30],[7,90],[12,60],[18,40]], seed=1000+index, horizon 24 h,
CGM 3-min; objective TIR(70-180)-0.5*hypo(<70)-0.25*hyper(>180)
-2.0*severe_hypo(<54)").

EPISODE INDEXING (declared, deterministic): episodes are ordered
patient-major (adolescent#001 S1,S2,S3; adolescent#002 S1,S2,S3; ...;
adolescent#008 S1,S2,S3), index 0-23, seed = 1000 + index — the
natural reading of "adolescent#001-008 x scenarios S1-S3".

HOLDOUT (D1(c)): SHA-ONLY. The plaintext (24 adult#001-008 episodes)
stays in the auditor's custody. Only the SHA and the patient-axis
metadata the brief already discloses are committed. The file contains
ZERO problem content — nothing to leak.

Usage: python3 scripts/r206s1_land_datasets.py
Writes: eval/r204_medical_device_dev_set.json,
        eval/r204_medical_device_holdout_sha.json
"""
import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

SCENARIOS = {
    "S1": [[2, 45], [8, 70], [13, 80]],          # (h, g carbs)
    "S2": [[3, 60], [9, 50], [14, 90]],
    "S3": [[2, 30], [7, 90], [12, 60], [18, 40]],
}
PATIENTS = [f"adolescent#{i:03d}" for i in range(1, 9)]  # 001-008
EXPECTED_DEV_SHA = ("9bcf56156cce7289a29af51b4a1378306f110acf33c"
                    "e267935b0f585ed6c2681")
EXPECTED_HOLDOUT_SHA = ("327fda6243c163dd8d811848b030ede043d4c939d"
                        "873ed7021c1ff8b59ff7d59")


def episode(index: int, patient: str, scen_name: str, meals: list) -> dict:
    return {
        "episode_id": f"dev-{index:02d}",
        "index": index,
        "patient": patient,
        "scenario": scen_name,
        "meals": meals,                     # [[hour, grams], ...]
        "seed": 1000 + index,               # owner spec: seed=1000+index
        "horizon_hours": 24,
        "cgm_sample_minutes": 3,
        "objective": {
            "formula": ("TIR(70-180 mg/dL) - 0.5*hypo(<70) - "
                        "0.25*hyper(>180) - 2.0*severe_hypo(<54)"),
            "class": ("labelled ASSUMPTION (Art. 9 owner exception, "
                      "the approved preregistration "
                      "eval/r204_medical_device_preregistration.json): "
                      "penalty weights follow clinical-risk ordering; "
                      "calibration path = recompute with 2x/0.5x "
                      "weights, control ordering invariant"),
        },
    }


def main() -> int:
    episodes = []
    index = 0
    for patient in PATIENTS:            # patient-major
        for scen_name in ("S1", "S2", "S3"):
            episodes.append(episode(index, patient, scen_name,
                                    SCENARIOS[scen_name]))
            index += 1
    assert len(episodes) == 24

    dev = {
        "record": "R204_MEDICAL_DEVICE_DEV_SET/1.0.0",
        "domain": ("closed-loop insulin dosing (simglucose 0.2.11, "
                   "UVA/Padova T1D, BSD-3) — the auditor-APPROVED "
                   "pre-registration"),
        "spec_authority": ("owner R206 D1(b) verbatim episode spec; "
                           "authored by the auditor this round; "
                           "materialized by the coder under claim "
                           "c-0325"),
        "split": "DEV (tuning allowed)",
        "n_episodes": 24,
        "episode_indexing": ("patient-major: adolescent#001 x S1,S2,S3 "
                             "... adolescent#008 x S1,S2,S3; "
                             "index 0-23; seed=1000+index"),
        "episodes": episodes,
    }
    dev_bytes = json.dumps(dev, indent=1, ensure_ascii=False) + "\n"
    dev_sha = hashlib.sha256(dev_bytes.encode()).hexdigest()
    (REPO / "eval" / "r204_medical_device_dev_set.json").write_text(
        dev_bytes, encoding="utf-8")
    print(f"DEV set: 24 episodes, sha256={dev_sha}")
    print(f"  auditor-declared: {EXPECTED_DEV_SHA}")
    print(f"  MATCH: {dev_sha == EXPECTED_DEV_SHA}")

    holdout = {
        "record": "R204_MEDICAL_DEVICE_HOLDOUT_SHA/1.0.0",
        "split": "HOLDOUT (sealed; one-shot after DEV passes)",
        "custody": ("plaintext in AUDITOR custody (the auditor "
                    "authored the split); released only at the "
                    "one-shot run — Art. 28 addendum (a): sealed "
                    "holdouts are auditor-custodied; the builder "
                    "never authors, tunes on, or reads holdout "
                    "content"),
        "sha256": EXPECTED_HOLDOUT_SHA,
        "n_episodes": 24,
        "patient_axis": ("adult#001-008 x S1-S3 (DISJOINT from the DEV "
                         "adolescent#001-008 patients — the "
                         "fresh-problem axis, Art. 13)"),
        "episode_spec": ("same schema as the DEV set: adult#001-008 "
                         "patient-major, index 0-23, seed=1000+index, "
                         "24h horizon, 3-min CGM, the same objective"),
        "builder_note": ("SHA-only disclosure: this file carries zero "
                         "problem content; the run-time gate "
                         "(scripts/r206s1_holdout_gate.py) verifies "
                         "the released plaintext against this SHA "
                         "before any evaluation and refuses on "
                         "mismatch (fail-closed, Art. 3)"),
    }
    (REPO / "eval" / "r204_medical_device_holdout_sha.json").write_text(
        json.dumps(holdout, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(f"holdout SHA-only file written (sha256={EXPECTED_HOLDOUT_SHA})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
