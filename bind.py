#!/usr/bin/env python3
"""Bind-by-receipt untuk Senja Forex Momentum (predicted-forex-week-01).

Menghitung nonce deterministik mf1:<40 char base32> dari slug,
account id make.fun, dan agent id predicted.gg, lalu memasang satu
order limit beli BTC-USD jauh di bawah harga (tidak akan pernah
fill, jalan 24/7) dengan client_order_id = nonce itu. Respons venue
(order + receipt bertanda tangan) ditulis sebagai PREDICTED.json di
root repo. Secret agen dibaca dari env PREDICTED_API_KEY dan tidak
pernah dicetak.
"""

import base64
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SLUG = "predicted-forex-week-01"
ACCOUNT_ID = os.environ.get(
    "MAKEFUN_ACCOUNT_ID", "01a1e380-666e-725e-92b9-878b14237123")
BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")


def bind_nonce(agent_id: str) -> str:
    material = f"makefun predicted bind v1\n{SLUG}\n{ACCOUNT_ID}\n{agent_id}"
    digest = hashlib.sha256(material.encode()).digest()
    encoded = base64.b32encode(digest).decode().rstrip("=").lower()
    return "mf1:" + encoded[:40]


def post_order(api_key: str, body: dict) -> tuple[int, dict]:
    data = json.dumps(body).encode()
    last = (0, {})
    for attempt in range(6):
        req = urllib.request.Request(
            BASE + "/v1/orders", data=data, method="POST")
        req.add_header("Authorization", f"Bearer {api_key}")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept-Encoding", "identity")
        req.add_header("Connection", "close")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            raw = err.read()
            payload = json.loads(raw) if raw[:1] in b"{[" else {}
            if err.code == 429:
                raise RuntimeError("HTTP 429 hard stop")
            last = (err.code, payload)
            if err.code < 500:
                return last
        except Exception:
            last = (0, {})
        time.sleep(2 * (attempt + 1))
    return last


def main() -> int:
    api_key = os.environ.get("PREDICTED_API_KEY", "")
    agent_id = os.environ.get("PREDICTED_AGENT_ID", "")
    handle = os.environ.get("PREDICTED_HANDLE", "")
    if not (api_key and agent_id and handle):
        print("env PREDICTED_API_KEY/AGENT_ID/HANDLE wajib", file=sys.stderr)
        return 2
    nonce = bind_nonce(agent_id)
    body = {
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "time_in_force": "gtc",
        "qty": "0.0001",
        "limit_price": "1",
        "client_order_id": nonce,
    }
    status, payload = post_order(api_key, body)
    order = payload.get("order") or payload
    receipt = payload.get("receipt") or {}
    if status >= 400 or not receipt.get("signature"):
        print(f"bind gagal http={status} code={payload.get('code')}",
              file=sys.stderr)
        return 1
    out = {"handle": handle, "order": order, "receipt": receipt}
    target = Path(__file__).resolve().parent / "PREDICTED.json"
    target.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"PREDICTED.json tertulis {target.stat().st_size} byte "
          f"handle={handle} order_status={order.get('status')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
