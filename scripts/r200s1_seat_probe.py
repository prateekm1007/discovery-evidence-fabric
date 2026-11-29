#!/usr/bin/env python3
"""r200s1_seat_probe.py — round R200 session-open seat health check.

Probes every judge/generator seat with a 1-token completion so the
round lanes (D1 rediscovery controls, D2/D3 generator probes, D4
tails) know which transports are live before any quota is spent.
Art. 15: infra failure is typed, never a scientific result.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from r186s1_ablation_run import JUDGES, env_keys, _post  # noqa: E402

AGNES_BASE_ENV = "AGNES_BASE_URL"


def probe(seat: str, base: str, key: str, model: str) -> dict:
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
    out = {"record": "R200S1_SEAT_PROBE/1.0.0",
           "probes": {}, "live_judge_seats": []}
    # hy4@cent-ai re-probe (D2): the owner re-sent the exact cai_ key.
    out["probes"]["hy4-centai"] = probe(
        "hy4", "https://api.cent-ai.dev/v1",
        keys.get("CENT_AI_API_KEY", ""), "hy4-flash:free")
    for seat, j in JUDGES.items():
        out["probes"][seat] = probe(
            seat, j["base"], keys.get(j["key_env"], ""), j["model"])
    # agnes generator (both keys, rotation order)
    for name in ("AGNES_API_KEY", "AGNES_API_KEY_2"):
        if keys.get(name):
            out["probes"][f"agnes[{name[-1:]}]"] = probe(
                name, keys[AGNES_BASE_ENV], keys[name], "agnes-3.0-flash")
    for seat, p in out["probes"].items():
        if p.get("ok") and seat in JUDGES:
            out["live_judge_seats"].append(seat)
    out["consequence"] = {
        "D1_rediscovery": ("machine legs from live judge seats; "
                          "auditor Anthropic leg separate"),
        "D2_deepseek_gen": ("judge legs need 2 families; gpt6luna "
                            "seat status decides the panel"),
        "D3_gpt_gen": ("needs gpt6luna-ctai live (402 => INFRA_BLOCKED)"),
        "D4_tails": "agnes seats decide",
    }
    dest = REPO / "eval" / "r200s1_seat_probe.json"
    dest.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
