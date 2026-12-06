#!/usr/bin/env python3
"""End-to-end live mainnet x402 v2 settlement runner using Binance Agentic Wallet (`baw`).

Executes the full HTTP 402 -> baw preview -> baw sign -> HTTP 200 settlement loop
within seconds (well inside Permit2's 120s deadline) and prints the decoded
PAYMENT-RESPONSE settlement receipt (including mainnet txHash).
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

DEFAULT_URL = "https://api.windleaf.eu.cc/api/v1/prediction/ev-audit?price=0.95&trueProb=0.98"
DEFAULT_WALLET = "0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3"


def run_baw(args: list[str]) -> dict:
    proc = subprocess.run(
        ["baw", *args, "--json"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    raw = proc.stdout.strip() or proc.stderr.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"success": False, "raw": raw, "returncode": proc.returncode}


def http_get(url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], str]:
    merged = {"User-Agent": "AgentGuard-Alpha402/1.0", "Accept": "application/json", **headers}
    req = Request(url, headers=merged)
    try:
        with urlopen(req, timeout=45) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read().decode("utf-8")
    except HTTPError as err:
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read().decode("utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Live x402 v2 settlement E2E runner via baw")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--wallet", default=DEFAULT_WALLET)
    args = parser.parse_args()

    # Step 1: Fetch HTTP 402 PaymentRequired
    status, hdrs, body = http_get(args.url, {"X-Agent-Wallet": args.wallet})
    if status != 402 or "payment-required" not in hdrs:
        print(json.dumps({"step": "challenge", "status": status, "body": body}, indent=2))
        return 1

    # Step 2: Preview payment options via baw
    preview = run_baw(["x402-payment", "preview", "--paymentRequirements", hdrs["payment-required"]])
    if not preview.get("success"):
        print(json.dumps({"step": "preview", "error": preview}, indent=2))
        return 1

    ready = [o for o in preview["data"]["options"] if o.get("status") == "READY_TO_SIGN"]
    if not ready:
        print(json.dumps({"step": "preview", "error": "no READY_TO_SIGN option", "options": preview["data"]["options"]}, indent=2))
        return 1
    chosen = ready[0]

    # Step 3: Sign via baw
    signed = run_baw([
        "x402-payment",
        "sign",
        "--paymentId",
        preview["data"]["paymentId"],
        "--selectedIndex",
        str(chosen["index"]),
    ])
    if not signed.get("success"):
        print(json.dumps({"step": "sign", "error": signed}, indent=2))
        return 1

    # Step 4: Replay immediately with PAYMENT-SIGNATURE
    sig_hdr_name = signed["data"]["paymentHeaderName"]
    sig_hdr_val = signed["data"]["paymentHeaderValue"]
    status2, hdrs2, body2 = http_get(
        args.url,
        {
            "X-Agent-Wallet": args.wallet,
            sig_hdr_name: sig_hdr_val,
        },
    )

    payment_resp = None
    if "payment-response" in hdrs2:
        try:
            payment_resp = json.loads(base64.b64decode(hdrs2["payment-response"]).decode("utf-8"))
        except Exception:
            payment_resp = hdrs2["payment-response"]

    out = {
        "status": status2,
        "selectedOption": {
            "chain": chosen.get("binanceChainId"),
            "symbol": chosen.get("tokenSymbol"),
            "amount": chosen.get("amount"),
            "payTo": chosen.get("payTo"),
        },
        "paymentResponse": payment_resp,
        "body": json.loads(body2) if body2.startswith("{") else body2,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if status2 == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
