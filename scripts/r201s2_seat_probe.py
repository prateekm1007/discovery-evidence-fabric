#!/usr/bin/env python3
"""r201s2_seat_probe.py — session-open seat health check (builder-r201s2).

Probes every judge/generator seat with a 1-token completion so this
session's lanes know which transports are live before any quota is
spent. Art. 15: infra failure is typed, never a scientific result.
Digests only in records; key values never printed or committed.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import JUDGES, env_keys, _post  # noqa: E402

OUT = REPO / "eval" / "r201s2_seat_probe.json"


def probe(base: str, key: str, model: str) -> dict:
    body = {"model": model, "max_tokens": 8, "temperature": 0,
            "messages": [{"role": "user", "content": "ping"}]}
    if "deepseek" in model:
        body["thinking"] = {"type": "disabled"}
    st, rsp = _post(base.rstrip("/") + "/chat/completions", key, body,
                    timeout=60.0)
    if st == 200:
        txt = (rsp.get("choices") or [{}])[0].get("message", {}).get(
            "content") or ""
        return {"status": 200, "ok": bool(txt.strip())}
    detail = ""
    if isinstance(rsp, dict):
        detail = str(rsp.get("error", rsp))[:140]
    return {"status": st, "ok": False, "detail": detail}


def main() -> None:
    keys = env_keys()
    out = {"record": "R201S2_SEAT_PROBE/1.0.0",
           "probes": {}, "key_digests": {}}
    # hy4@cent-ai re-probe (owner D2): the owner re-sent the exact cai_ key.
    out["probes"]["hy4-centai"] = probe(
        "https://api.cent-ai.dev/v1",
        keys.get("CENT_AI_API_KEY", ""), "hy4-flash:free")
    for seat, j in JUDGES.items():
        out["probes"][seat] = probe(j["base"], keys.get(j["key_env"], ""),
                                    j["model"])
    # agnes generator (both keys, rotation order)
    for name in ("AGNES_API_KEY", "AGNES_API_KEY_2"):
        if keys.get(name):
            out["probes"][f"agnes[{name[-1:]}]"] = probe(
                keys.get("AGNES_BASE_URL", "https://apihub.agnes-ai.com/v1"),
                keys[name], "agnes-3.0-flash")
    # digests only (Art. 17: key values never in records)
    for name in ("CENT_AI_API_KEY", "TOKENROUTER_API_KEY", "CTAI_API_KEY",
                 "AGNES_API_KEY", "AGNES_API_KEY_2"):
        if keys.get(name):
            out["key_digests"][name] = hashlib.sha256(
                keys[name].encode()).hexdigest()[:12]
    out["consequence"] = {
        "D2_hy4": ("live => deepseek-generator 4+4 slice with machine "
                   "judge hy4 + auditor Claude; 401 => INFRA_BLOCKED "
                   "(typed, stands from R200)"),
        "D3_gpt_gen": ("gpt6luna-ctai live (funded) => generator slice "
                       "resumes; 402 => INFRA_BLOCKED typed, no "
                       "frontier conclusion"),
        "D3_physics_binding": ("deterministic, zero-LLM, zero seats — "
                              "runnable regardless of probe outcomes"),
    }
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
