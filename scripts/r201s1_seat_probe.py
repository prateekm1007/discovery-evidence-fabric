#!/usr/bin/env python3
"""R201S1 seat probe (owner D2/D3 gate; claim c-0313).

Re-probes every judge/generator seat with the EXACT owner-delivered keys
(read from the gitignored .env.keys vault — values never printed, digests
only) and writes eval/r201s1_seat_probe.json. Decides:
  - D2: hy4@cent-ai alive? (200 -> the deepseek-generator slice is runnable)
  - D3: ctai funded?       (200 -> the gpt-6-luna probe is runnable)
  - D1 tails/machine legs: deepseek-tr + agnes status

Art. 15: infra status is typed, never a scientific verdict.
Art. 17: keys from the vault only; this record carries digests only.
"""
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

VAULT = REPO / ".env.keys"


def load_vault() -> dict:
    vals = {}
    for line in VAULT.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.strip().split("=", 1)
            vals[k] = v
    return vals


def digest(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()[:12]


def probe(name: str, base_url: str, key: str, model: str,
          extra_headers: dict | None = None) -> dict:
    """One minimal chat completion; typed statuses, no values in the record."""
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": "pong"}],
        "max_tokens": 8,
    }).encode()
    headers = {"Content-Type": "application/json",
               "Authorization": f"Bearer {key}"}
    if extra_headers:
        headers.update(extra_headers)
    t0 = time.time()
    try:
        req = urllib.request.Request(url, data=body, headers=headers,
                                     method="POST")
        with urllib.request.urlopen(req, timeout=45) as r:
            payload = json.loads(r.read().decode())
            text = (payload.get("choices") or [{}])[0].get(
                "message", {}).get("content", "")
            return {
                "status": r.status,
                "ok": True,
                "latency_s": round(time.time() - t0, 1),
                "reply_chars": len(text or ""),
                "key_digest": digest(key),
            }
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode()[:300]
        except Exception:
            pass
        return {
            "status": e.code,
            "ok": False,
            "latency_s": round(time.time() - t0, 1),
            "detail": detail,
            "key_digest": digest(key),
        }
    except Exception as e:  # network, timeout, DNS — typed infra
        return {
            "status": None,
            "ok": False,
            "error": type(e).__name__,
            "latency_s": round(time.time() - t0, 1),
            "key_digest": digest(key),
        }


def main() -> int:
    v = load_vault()
    probes = {}

    # agnes (generator default) — two keys, base from vault
    agnes_base = v.get("AGNES_BASE_URL", "https://api.agnes.ai/v1")
    if v.get("AGNES_API_KEY"):
        probes["agnes[Y]"] = probe("agnes", agnes_base,
                                   v["AGNES_API_KEY"], "agnes-3.0-flash")
    if v.get("AGNES_API_KEY_2"):
        probes["agnes[2]"] = probe("agnes", agnes_base,
                                   v["AGNES_API_KEY_2"], "agnes-3.0-flash")

    # deepseek via tokenrouter
    if v.get("TOKENROUTER_API_KEY"):
        probes["deepseek-tr"] = probe(
            "deepseek", "https://api.tokenrouter.com/v1",
            v["TOKENROUTER_API_KEY"], "deepseek-v4.1-flash-1017")

    # hy4 via cent-ai (the D2 question; exact cai_ key)
    if v.get("CENT_AI_API_KEY"):
        probes["hy4-centai"] = probe(
            "hy4", "https://api.cent-ai.dev/v1",
            v["CENT_AI_API_KEY"], "hy4-flash:free")

    # gpt-6-luna via cantrustai (the D3 question; exact ctai_ token)
    if v.get("CTAI_API_KEY"):
        probes["gpt6luna-ctai"] = probe(
            "gpt6luna", "https://api.cantrustai.xyz/v1",
            v["CTAI_API_KEY"], "gpt-6-luna")

    live = [k for k, p in probes.items() if p.get("ok")]
    record = {
        "record": "R201S1_SEAT_PROBE/1.0.0",
        "probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "probes": probes,
        "live_seats": live,
        "consequence": {
            "D1_rediscovery": (
                "machine legs from live judge seats; auditor Anthropic leg "
                "separate (the r200s1 re-score stands: evidence 0.156 vs "
                "baseline 0.100, gate 7 open)"),
            "D2_hy4_probe": (
                "hy4-centai 200 -> the deepseek-generator compute-matched "
                "4+4 DEV slice is runnable (machine hy4 + auditor Claude); "
                "401/other -> typed INFRA_BLOCKED, deepseek frontier "
                "confirmed per the D2 kill criterion"),
            "D3_gpt_gen": (
                "gpt6luna-ctai 200 with balance -> re-run the committed "
                "probe; 402 -> typed INFRA_BLOCKED (needs owner balance "
                "restore), no frontier conclusion (Art. 15)"),
            "D4_tails": "complete (r200s1: latency 24/24, ablation 24/24)",
        },
    }
    out = REPO / "eval" / "r201s1_seat_probe.json"
    out.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    print(json.dumps({k: {kk: vv for kk, vv in p.items() if kk != "detail"}
                      for k, p in probes.items()}, indent=1))
    print("live seats:", live)
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
