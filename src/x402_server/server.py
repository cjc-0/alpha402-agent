#!/usr/bin/env python3
"""x402 v2 / B402 Paid Intelligence API Server (MVP) for the 50U AI Agent Project.

Implements HTTP 402 Payment Required flow compatible with `baw x402-payment`:
- Returns HTTP 402 + base64 `PAYMENT-REQUIRED` header (x402Version=2) when unpaid.
- Accepts `PAYMENT-SIGNATURE` header, verifies via pluggable Facilitator verifier,
  and returns HTTP 200 + base64 `PAYMENT-RESPONSE` settlement header.
- Zero third-party dependencies (Python stdlib only) for fast, portable deployment.
"""

from __future__ import annotations

import base64
import json
import os
import sys
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import urlparse

BSC_USDT = "0x55d398326f99059fF775485246999027B3197955"
BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"


def b64_encode_json(obj: dict[str, Any]) -> str:
    raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def b64_decode_json(token: str) -> dict[str, Any]:
    raw = base64.b64decode(token.encode("ascii"))
    return json.loads(raw.decode("utf-8"))


def build_payment_requirements(
    *,
    resource_url: str,
    pay_to: str,
    price_usd: str = "0.02",
) -> dict[str, Any]:
    """Build x402 v2 PaymentRequired payload accepting BSC USDT and Base USDC."""
    # BSC USDT has 18 decimals; Base USDC has 6 decimals.
    from decimal import Decimal

    usd = Decimal(price_usd)
    bsc_amount = str(int(usd * Decimal("1000000000000000000")))
    base_amount = str(int(usd * Decimal("1000000")))

    return {
        "x402Version": 2,
        "resource": {
            "url": resource_url,
            "description": "AgentGuard Alpha402 — Prediction Market & Risk Intelligence Feed",
            "mimeType": "application/json",
        },
        "accepts": [
            {
                "scheme": "exact",
                "network": "eip155:56",
                "asset": BSC_USDT,
                "amount": bsc_amount,
                "payTo": pay_to,
                "extra": {"name": "Tether USD", "version": "1"},
            },
            {
                "scheme": "exact",
                "network": "eip155:8453",
                "asset": BASE_USDC,
                "amount": base_amount,
                "payTo": pay_to,
                "extra": {"name": "USD Coin", "version": "2"},
            },
        ],
    }


def default_facilitator_verifier(payment_signature_header: str) -> dict[str, Any]:
    """Verify x402 PAYMENT-SIGNATURE payload.

    In production, forward `payment_signature_header` to a B402 / x402 Facilitator
    endpoint for on-chain EIP-3009 / Permit2 settlement verification.
    Here we validate structural integrity so local MVP & tests work deterministically.
    """
    try:
        decoded = b64_decode_json(payment_signature_header)
    except Exception as exc:
        return {"verified": False, "reason": f"invalid_base64_json: {exc}"}

    if decoded.get("x402Version") != 2:
        return {"verified": False, "reason": "unsupported_x402_version"}
    if not decoded.get("payload") or not decoded.get("accepted"):
        return {"verified": False, "reason": "missing_payload_or_accepted"}

    return {
        "verified": True,
        "settlement": {
            "success": True,
            "network": decoded["accepted"].get("network", "eip155:56"),
            "txHash": decoded.get("mockTxHash", "0x" + "0" * 64),
            "settledAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
    }


def make_handler(
    *,
    pay_to: str,
    price_usd: str = "0.02",
    verifier: Callable[[str], dict[str, Any]] = default_facilitator_verifier,
) -> type[BaseHTTPRequestHandler]:
    class X402Handler(BaseHTTPRequestHandler):
        def _send_json(
            self,
            status: int,
            body: dict[str, Any],
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "service": "agentguard-alpha402",
                        "x402Version": 2,
                        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    },
                )
                return

            if parsed.path == "/api/v1/prediction/endgame-signals":
                sig = self.headers.get("PAYMENT-SIGNATURE")
                resource_url = f"http://{self.headers.get('Host', 'localhost')}{parsed.path}"

                if not sig:
                    req_obj = build_payment_requirements(
                        resource_url=resource_url,
                        pay_to=pay_to,
                        price_usd=price_usd,
                    )
                    self._send_json(
                        HTTPStatus.PAYMENT_REQUIRED,
                        {
                            "error": "Payment Required",
                            "x402Version": 2,
                            "paymentRequirements": req_obj,
                        },
                        extra_headers={"PAYMENT-REQUIRED": b64_encode_json(req_obj)},
                    )
                    return

                verification = verifier(sig)
                if not verification.get("verified"):
                    self._send_json(
                        HTTPStatus.PAYMENT_REQUIRED,
                        {
                            "error": "Invalid Payment Signature",
                            "reason": verification.get("reason", "verification_failed"),
                        },
                    )
                    return

                settlement_hdr = b64_encode_json(verification["settlement"])
                signals_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    "data",
                    "live_signals.json",
                )
                live_signals: list[Any] = []
                scanned_at: str | None = None
                if os.path.exists(signals_path):
                    try:
                        with open(signals_path, "r", encoding="utf-8") as sf:
                            sdata = json.load(sf)
                            live_signals = sdata.get("signals") or []
                            scanned_at = sdata.get("scanned_at")
                    except Exception:
                        live_signals = []

                self._send_json(
                    HTTPStatus.OK,
                    {
                        "success": True,
                        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "signalsScannedAt": scanned_at,
                        "methodology": "End-Game Discount (<=7d) + Binary Rebalance (One-Leg Guard)",
                        "signalCount": len(live_signals),
                        "signals": live_signals,
                    },
                    extra_headers={"PAYMENT-RESPONSE": settlement_hdr},
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not Found"})

    return X402Handler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8402,
    pay_to: str | None = None,
    price_usd: str = "0.02",
) -> ThreadingHTTPServer:
    recipient = pay_to or os.environ.get(
        "X402_PAY_TO", "0x000000000000000000000000000000000000dEaD"
    )
    handler = make_handler(pay_to=recipient, price_usd=price_usd)
    return ThreadingHTTPServer((host, port), handler)


def main() -> int:
    port = int(os.environ.get("X402_PORT", "8402"))
    server = create_server(port=port)
    print(f"Alpha402 x402 v2 server listening on http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
