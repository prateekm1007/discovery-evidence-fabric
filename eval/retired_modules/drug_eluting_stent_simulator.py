"""RETIRED (R206, owner retraction) — archive/stent-lent-r205.

The stent redirect had NO owner authority (the owner decision gives the
sub-domain choice to the CODER, who pre-registered simglucose), and the
bespoke simulator is NOT open-source (owner clause b). This module is
kept ONLY as tagged archive evidence (Art. 16 accounting); it is NOT on
any production path and no new run may consume it. The compliant domain
is simglucose in eval/r204_medical_device_preregistration.json.

discovery_fabric/engine/drug_eluting_stent_simulator.py — R205
medical-device physics simulator (drug-eluting coronary stents).

Deterministic, CPU-only, no external solver, no network, no GPU. Three
coupled parts, each with an explicit physical parameter and provenance:

  1. POLYMER RELEASE KINETICS: a burst fraction F_b released with first-
     order rate k_b, plus the remainder released by a diffusion-limited
     (sqrt-time / Higuchi-like) law with rate k_d.
  2. TISSUE TRANSPORT: explicit 1-D diffusion--clearance in the arterial
     wall, C_t = D*C_xx - k_clear*C, driven by the release flux at the
     luminal boundary (x=0). Output is C(t, depth).
  3. THERAPEUTIC-WINDOW SCORE: a scalar in [0,1] rewarding time at the
     target depth inside [C_low, C_high], penalising toxic excursions
     and sub-therapeutic gaps.

Every input is validated; a non-finite state is a typed REFUSED verdict,
never a NaN score (the owner's kill condition). No LLM calls; no new
guard/claim kind — it is an in-tree deterministic evaluator.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List

SIM_VERSION = "drug_eluting_stent_simulator/1.0.0"

DEFAULTS: Dict[str, float] = {
    "M0_ug": 100.0,          # total drug load in the coating
    "F_burst": 0.25,         # fraction released in the initial burst
    "k_burst_per_day": 2.0,  # first-order burst rate
    "k_diff_per_sqrtday": 0.55,  # Higuchi-like diffusion rate
    "D_tissue_mm2_per_day": 0.012,  # drug diffusivity in the wall
    "k_clear_per_day": 0.35,  # tissue clearance
    "wall_depth_mm": 0.60,   # thickness of the modelled wall
    "C_low": 0.10,           # therapeutic window (normalised units)
    "C_high": 1.50,
    "target_depth_mm": 0.30,
}
_NX = 24        # depth nodes
_NT = 1600      # time steps over 30 days (explicit-Euler stability)
_T_END_DAYS = 30.0


def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and math.isfinite(float(v))


def cumulative_release(t_days: float, p: Dict[str, float]) -> float:
    """Fraction of the drug load released by day t (0..1)."""
    burst = p["F_burst"] * (1.0 - math.exp(-p["k_burst_per_day"] * t_days))
    diff = (1.0 - p["F_burst"]) * p["k_diff_per_sqrtday"] * \
        math.sqrt(max(0.0, t_days))
    return min(1.0, max(0.0, burst + diff))


def tissue_profile(p: Dict[str, float]) -> List[List[float]]:
    """C[t][x]: explicit Euler diffusion-clearance field. The luminal
    node is driven by the instantaneous release rate; the outer wall
    is a zero-flux boundary. Grid and step are fixed (deterministic)."""
    dx = p["wall_depth_mm"] / (_NX - 1)
    dt = _T_END_DAYS / (_NT - 1)
    D, k = p["D_tissue_mm2_per_day"], p["k_clear_per_day"]
    if dx <= 0 or dt <= 0 or D <= 0 or D * dt / (dx * dx) > 0.45:
        raise ValueError("unstable diffusion grid (D*dt/dx^2 must be <=0.45)")
    c = [[0.0] * _NX for _ in range(_NT)]
    prev_release = 0.0
    for i in range(_NT):
        t = i * dt
        rel = cumulative_release(t, p)
        flux = max(0.0, (rel - prev_release) / dt) * p["M0_ug"] / 100.0
        prev_release = rel
        c[i][0] = c[i - 1][0] if i else 0.0
        c[i][0] += dt * (flux * 100.0 - k * c[i][0])
        for j in range(1, _NX - 1):
            lap = (c[i - 1][j + 1] - 2 * c[i - 1][j]
                   + c[i - 1][j - 1]) / (dx * dx)
            c[i][j] = c[i - 1][j] + dt * (D * lap - k * c[i - 1][j])
        c[i][_NX - 1] = c[i][_NX - 2]
        for j in range(_NX):
            if not _finite(c[i][j]):
                raise ValueError("non-finite tissue concentration")
    return c


def score(p: Dict[str, float]) -> Dict[str, Any]:
    """Scalar therapeutic-window score with typed refusal on bad input."""
    try:
        params = dict(DEFAULTS)
        params.update({k: v for k, v in p.items() if k in DEFAULTS})
        for k, v in params.items():
            if not _finite(v) or v < 0:
                raise ValueError(f"non-finite or negative parameter {k}")
        if params["C_high"] <= params["C_low"]:
            raise ValueError("C_high must exceed C_low")
        c = tissue_profile(params)
        x_idx = min(_NX - 1, int(round(params["target_depth_mm"] /
                                       params["wall_depth_mm"] * (_NX - 1))))
        series = [row[x_idx] for row in c]
        in_window = sum(1 for v in series
                        if params["C_low"] <= v <= params["C_high"])
        toxic = sum(1 for v in series if v > params["C_high"])
        gap = sum(1 for v in series if v < params["C_low"])
        scalar = (in_window - 0.5 * toxic - 0.5 * gap) / _NT
        # A stent that never releases enough drug cannot suppress
        # restenosis, however comfortable its concentration profile is.
        release = cumulative_release(_T_END_DAYS, params)
        scalar *= min(1.0, release / 0.70)
        scalar = max(0.0, min(1.0, scalar))
        if not _finite(scalar):
            raise ValueError("non-finite score")
        return {
            "status": "OK", "version": SIM_VERSION,
            "score": round(scalar, 6),
            "time_in_window": round(in_window / _NT, 4),
            "toxic_fraction": round(toxic / _NT, 4),
            "subtherapeutic_fraction": round(gap / _NT, 4),
            "day30_release_fraction": round(cumulative_release(
                _T_END_DAYS, params), 4),
            "peak_tissue_concentration": round(max(series), 4),
        }
    except Exception as e:  # noqa: BLE001 typed, never a NaN score
        return {"status": "REFUSED", "version": SIM_VERSION,
                "reason": f"{type(e).__name__}: {str(e)[:160]}",
                "score": None}


def controls() -> Dict[str, Any]:
    """Known-good / known-bad parameter controls, both computed by the
    same simulator (not hand-set scalars)."""
    good = score({"M0_ug": 50.0, "F_burst": 0.10,
                  "k_burst_per_day": 1.0, "k_diff_per_sqrtday": 0.15,
                  "k_clear_per_day": 0.35})
    burst_bad = score({"M0_ug": 100.0, "F_burst": 0.95,
                       "k_burst_per_day": 12.0, "k_diff_per_sqrtday": 0.05})
    slow_bad = score({"M0_ug": 20.0, "F_burst": 0.02,
                      "k_burst_per_day": 0.1, "k_diff_per_sqrtday": 0.04})
    return {"good": good, "burst_bad": burst_bad, "slow_bad": slow_bad,
            "separation": bool(good["score"] is not None
                               and burst_bad["score"] is not None
                               and slow_bad["score"] is not None
                               and good["score"] > burst_bad["score"]
                               and good["score"] > slow_bad["score"])}
