#!/usr/bin/env python3
"""x402 v2 / B402 Paid Intelligence API Server for the 50U AI Agent Project.

Implements HTTP 402 Payment Required flow compatible with `baw x402-payment`:
- Returns HTTP 402 + base64 `PAYMENT-REQUIRED` header (x402Version=2) when unpaid.
- Accepts `PAYMENT-SIGNATURE` header, verifies via pluggable Facilitator verifier
  (production HTTP `/verify` + `/settle` with strict requirement matching & replay
  protection, or local structural verifier for deterministic dev/unit tests),
  and returns HTTP 200 + base64 `PAYMENT-RESPONSE` settlement header.
- Zero third-party dependencies (Python stdlib only) for fast, portable deployment.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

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


class ReplayGuard:
    """Thread-safe TTL cache preventing reuse of identical PAYMENT-SIGNATURE tokens."""

    def __init__(self, ttl_seconds: int = 86400) -> None:
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._seen: dict[str, float] = {}

    def check_and_mark(self, fingerprint: str, now: float | None = None) -> bool:
        """Return True if fresh (and mark seen); return False if replayed."""
        ts = now if now is not None else time.time()
        with self._lock:
            expired = [k for k, exp in self._seen.items() if exp <= ts]
            for k in expired:
                del self._seen[k]
            if fingerprint in self._seen:
                return False
            self._seen[fingerprint] = ts + self.ttl_seconds
            return True


def _match_accepted_requirement(
    accepted: dict[str, Any],
    requirements: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate that the payer's `accepted` terms strictly satisfy server requirements."""
    network = str(accepted.get("network") or "")
    scheme = str(accepted.get("scheme") or "exact")
    if scheme != "exact":
        return None, "unsupported_scheme"

    matched_req: dict[str, Any] | None = None
    for req in requirements.get("accepts") or []:
        if req.get("network") == network:
            matched_req = req
            break
    if not matched_req:
        return None, f"unsupported_network:{network}"

    req_asset = str(matched_req["asset"]).lower()
    req_pay_to = str(matched_req["payTo"]).lower()
    req_amount = int(matched_req["amount"])

    acc_asset = str(accepted.get("asset") or "").lower()
    if acc_asset and acc_asset != req_asset:
        return None, "asset_mismatch"

    acc_pay_to = str(accepted.get("payTo") or "").lower()
    if acc_pay_to and acc_pay_to != req_pay_to:
        return None, "pay_to_mismatch"

    if "amount" in accepted and accepted["amount"] is not None:
        try:
            acc_amount = int(str(accepted["amount"]))
        except ValueError:
            return None, "invalid_amount"
        if acc_amount < req_amount:
            return None, "insufficient_amount"

    return matched_req, None


def _http_post_json(
    url: str,
    payload: dict[str, Any],
    *,
    timeout: float = 10.0,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    req_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Alpha402-x402-Server/2.0",
    }
    if headers:
        req_headers.update(headers)
    req = Request(url, data=data, headers=req_headers, method="POST")
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            body = {"raw": raw}
        return err.code, body
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        return 0, {"error": str(exc)}


class ProductionFacilitatorVerifier:
    """Production x402 v2 / B402 Facilitator verifier with strict matching & replay guard.

    Calls `{facilitator_url}/verify` followed by `{facilitator_url}/settle` (fail-closed).
    """

    def __init__(
        self,
        *,
        facilitator_url: str,
        pay_to: str,
        price_usd: str = "0.02",
        api_key: str | None = None,
        timeout: float = 10.0,
        replay_guard: ReplayGuard | None = None,
    ) -> None:
        self.facilitator_url = facilitator_url.rstrip("/")
        self.pay_to = pay_to
        self.price_usd = price_usd
        self.api_key = api_key
        self.timeout = timeout
        self.replay_guard = replay_guard or ReplayGuard()

    def _auth_headers(self) -> dict[str, str]:
        if not self.api_key:
            return {}
        return {"Authorization": f"Bearer {self.api_key}"}

    def __call__(self, payment_signature_header: str) -> dict[str, Any]:
        try:
            decoded = b64_decode_json(payment_signature_header)
        except Exception as exc:
            return {"verified": False, "reason": f"invalid_base64_json: {exc}"}

        if decoded.get("x402Version") != 2:
            return {"verified": False, "reason": "unsupported_x402_version"}
        if not decoded.get("payload") or not isinstance(decoded.get("accepted"), dict):
            return {"verified": False, "reason": "missing_payload_or_accepted"}

        # Enforce server-side payment requirements before touching Facilitator
        requirements = build_payment_requirements(
            resource_url=str((decoded.get("resource") or {}).get("url") or "https://alpha402.windleaf.ai/api/v1/prediction/endgame-signals"),
            pay_to=self.pay_to,
            price_usd=self.price_usd,
        )
        matched_req, err_reason = _match_accepted_requirement(decoded["accepted"], requirements)
        if err_reason or not matched_req:
            return {"verified": False, "reason": err_reason or "requirement_mismatch"}

        # Strict requirement: production mode must specify payTo, asset, and amount explicitly
        if not decoded["accepted"].get("payTo") or not decoded["accepted"].get("asset") or decoded["accepted"].get("amount") is None:
            return {"verified": False, "reason": "incomplete_accepted_fields"}

        # Replay protection (compute fingerprint over raw header)
        fingerprint = hashlib.sha256(payment_signature_header.encode("utf-8")).hexdigest()
        if not self.replay_guard.check_and_mark(fingerprint):
            return {"verified": False, "reason": "replayed_payment_signature"}

        fac_payload = {
            "x402Version": 2,
            "paymentPayload": decoded,
            "paymentRequirements": matched_req,
        }

        # Step 1: /verify
        v_status, v_body = _http_post_json(
            f"{self.facilitator_url}/verify",
            fac_payload,
            timeout=self.timeout,
            headers=self._auth_headers(),
        )
        if v_status != 200 or not v_body.get("isValid"):
            reason = v_body.get("invalidReason") or v_body.get("error") or f"facilitator_verify_http_{v_status}"
            return {"verified": False, "reason": str(reason)}

        # Step 2: /settle
        s_status, s_body = _http_post_json(
            f"{self.facilitator_url}/settle",
            fac_payload,
            timeout=self.timeout,
            headers=self._auth_headers(),
        )
        if s_status != 200 or not s_body.get("success"):
            reason = s_body.get("errorReason") or s_body.get("error") or f"facilitator_settle_http_{s_status}"
            return {"verified": False, "reason": str(reason)}

        return {
            "verified": True,
            "settlement": {
                "success": True,
                "network": s_body.get("network") or matched_req["network"],
                "txHash": s_body.get("transaction") or s_body.get("txHash") or "",
                "payer": s_body.get("payer") or v_body.get("payer") or "",
                "settledAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
        }


def default_facilitator_verifier(payment_signature_header: str) -> dict[str, Any]:
    """Local deterministic x402 PAYMENT-SIGNATURE verifier for MVP & unit tests."""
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
    verifier_mode: str = "local_mock",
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

        def _send_html(self, status: int, html: str) -> None:
            raw = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/":
                proto = self.headers.get("X-Forwarded-Proto", "http")
                base_url = f"{proto}://{self.headers.get('Host', 'localhost')}"
                root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                nav_str = "$50.06 USDT"
                hwm_str = "$50.06 USDT"
                signal_count = 0
                qualified_count = 0
                scanned_at = "live"
                try:
                    with open(os.path.join(root_dir, "data", "ledger.json"), "r", encoding="utf-8") as lf:
                        ldata = json.load(lf)
                        nav_val = sum(float(v) for v in (ldata.get("pools") or {}).values())
                        hwm_val = float(ldata.get("high_water_mark", nav_val))
                        nav_str = f"${nav_val:.2f} USDT"
                        hwm_str = f"${hwm_val:.2f} USDT"
                except Exception:
                    pass
                try:
                    with open(os.path.join(root_dir, "data", "live_signals.json"), "r", encoding="utf-8") as sf:
                        sdata = json.load(sf)
                        sigs = sdata.get("signals") or []
                        signal_count = len(sigs)
                        qualified_count = sum(
                            1 for s in sigs if (s.get("orderbook_eval") or {}).get("qualified")
                        )
                        scanned_at = str(sdata.get("scanned_at") or "live")
                except Exception:
                    pass
                agent_id = os.environ.get("ALPHA402_AGENT_ID", "windleaf.ai")
                contract_addr = "0xafaf97ad02eb23d5184b746a2a0da96a0120bd0a"
                html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Alpha402 — BNB Chain Agent ID &amp; x402 v2 Paid Signal Stack</title>
  <style>
    body{{margin:0;font-family:ui-sans-serif,system-ui,-apple-system,sans-serif;background:#0b0f17;color:#e6edf3;line-height:1.6}}
    .wrap{{max-width:920px;margin:0 auto;padding:32px 20px}}
    .badge{{display:inline-block;padding:4px 10px;border-radius:999px;background:#1f2937;color:#f3ba2f;font-size:12px;font-weight:600;border:1px solid #374151}}
    h1{{font-size:2rem;margin:12px 0 8px}}
    .sub{{color:#9ca3af;margin-bottom:24px}}
    .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin:20px 0}}
    .card{{background:#111827;border:1px solid #1f2937;border-radius:12px;padding:16px}}
    .label{{font-size:12px;color:#9ca3af;text-transform:uppercase;letter-spacing:.04em}}
    .val{{font-size:1.35rem;font-weight:700;margin-top:4px;color:#f9fafb}}
    .ok{{color:#34d399}}
    pre{{background:#030712;border:1px solid #1f2937;border-radius:10px;padding:14px;overflow-x:auto;font-size:13px;color:#d1d5db}}
    a{{color:#f3ba2f;text-decoration:none}} a:hover{{text-decoration:underline}}
    .links{{display:flex;flex-wrap:wrap;gap:12px;margin-top:16px}}
    .btn{{display:inline-block;padding:8px 14px;border-radius:8px;background:#1f2937;border:1px solid #374151;color:#f9fafb;font-size:13px}}
  </style>
</head>
<body>
  <div class="wrap">
    <span class="badge">BNB Chain Agent ID Hackathon · x402 v2 / B402 Live</span>
    <h1>AgentGuard Alpha402</h1>
    <p class="sub">Risk-governed autonomous prediction-market +EV scanner &amp; pay-per-call HTTP 402 intelligence feed, natively powered by Binance Agentic Wallet (<code>baw</code>) and <strong>{agent_id}</strong>.</p>
    <div class="grid">
      <div class="card"><div class="label">Live 50U NAV / HWM</div><div class="val ok">{nav_str} / {hwm_str}</div></div>
      <div class="card"><div class="label">x402 Price / Mode</div><div class="val">${price_usd} · {verifier_mode}</div></div>
      <div class="card"><div class="label">Live Orderbook Signals</div><div class="val">{qualified_count} qualified / {signal_count} scanned</div></div>
      <div class="card"><div class="label">Last Patrol Scan</div><div class="val" style="font-size:1rem">{scanned_at}</div></div>
    </div>
    <div class="card" style="margin-bottom:16px">
      <div class="label">On-Chain BNB Smart Chain Registry (Zero-Custody)</div>
      <p style="margin:8px 0">Contract: <a href="https://bscscan.com/address/{contract_addr}" target="_blank"><code>{contract_addr}</code></a> &middot; Initiating Agent #1: <strong>{agent_id}</strong></p>
      <div class="links">
        <a class="btn" href="/health">/health</a>
        <a class="btn" href="/.well-known/x402.json">/.well-known/x402.json</a>
        <a class="btn" href="/openapi.json">/openapi.json</a>
        <a class="btn" href="/api/v1/prediction/endgame-signals">Test HTTP 402 Gate</a>
      </div>
    </div>
    <div class="card">
      <div class="label">Quick-Start for External .ai Agents (x402 v2)</div>
<pre>curl -i {base_url}/api/v1/prediction/endgame-signals
# -> HTTP/1.1 402 Payment Required (PAYMENT-REQUIRED base64 header: $0.02 BSC USDT or Base USDC)

node src/agent_skill/scripts/alpha402_cli.mjs fetch \\
  --url {base_url}/api/v1/prediction/endgame-signals</pre>
    </div>
  </div>
</body>
</html>"""
                self._send_html(HTTPStatus.OK, html)
                return

            if parsed.path == "/health":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "service": "agentguard-alpha402",
                        "agentId": os.environ.get("ALPHA402_AGENT_ID", "windleaf.ai"),
                        "onchainRegistry": "0xafaf97ad02eb23d5184b746a2a0da96a0120bd0a",
                        "x402Version": 2,
                        "verifierMode": verifier_mode,
                        "priceUsd": price_usd,
                        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    },
                )
                return

            if parsed.path == "/.well-known/x402.json":
                proto = self.headers.get("X-Forwarded-Proto", "http")
                base_url = f"{proto}://{self.headers.get('Host', 'localhost')}"
                endpoint_url = f"{base_url}/api/v1/prediction/endgame-signals"
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "x402Version": 2,
                        "name": "AgentGuard Alpha402",
                        "description": "Live Binance Agentic Wallet prediction market End-Game Discount & Binary Rebalance +EV signal feed.",
                        "agentId": os.environ.get("ALPHA402_AGENT_ID", "windleaf.ai"),
                        "onchainRegistry": {
                            "chain": "eip155:56",
                            "contract": "0xafaf97ad02eb23d5184b746a2a0da96a0120bd0a",
                        },
                        "openapi": f"{base_url}/openapi.json",
                        "resources": [
                            build_payment_requirements(
                                resource_url=endpoint_url,
                                pay_to=pay_to,
                                price_usd=price_usd,
                            )
                        ],
                    },
                )
                return

            if parsed.path == "/openapi.json":
                proto = self.headers.get("X-Forwarded-Proto", "http")
                base_url = f"{proto}://{self.headers.get('Host', 'localhost')}"
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "openapi": "3.1.0",
                        "info": {
                            "title": "AgentGuard Alpha402 x402 Signal API",
                            "version": "1.0.0",
                            "description": "Pay-per-call HTTP 402 v2 prediction market +EV intelligence feed powered by windleaf.ai.",
                        },
                        "servers": [{"url": base_url}],
                        "paths": {
                            "/health": {
                                "get": {
                                    "summary": "Service health & on-chain AgentPass registry info",
                                    "responses": {"200": {"description": "Healthy"}},
                                }
                            },
                            "/api/v1/prediction/endgame-signals": {
                                "get": {
                                    "summary": "Fetch live orderbook-verified +EV prediction signals ($0.02 via x402 v2)",
                                    "parameters": [
                                        {
                                            "name": "PAYMENT-SIGNATURE",
                                            "in": "header",
                                            "required": False,
                                            "schema": {"type": "string"},
                                            "description": "Base64-encoded x402 v2 payment signature payload",
                                        }
                                    ],
                                    "responses": {
                                        "200": {"description": "Live +EV signals + PAYMENT-RESPONSE header"},
                                        "402": {"description": "Payment Required + PAYMENT-REQUIRED header"},
                                    },
                                }
                            },
                        },
                    },
                )
                return

            if parsed.path == "/api/v1/prediction/endgame-signals":
                sig = self.headers.get("PAYMENT-SIGNATURE")
                proto = self.headers.get("X-Forwarded-Proto", "http")
                resource_url = f"{proto}://{self.headers.get('Host', 'localhost')}{parsed.path}"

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
    facilitator_url: str | None = None,
    facilitator_api_key: str | None = None,
) -> ThreadingHTTPServer:
    recipient = pay_to or os.environ.get(
        "X402_PAY_TO", "0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3"
    )
    fac_url = facilitator_url if facilitator_url is not None else os.environ.get("X402_FACILITATOR_URL")
    fac_key = facilitator_api_key if facilitator_api_key is not None else os.environ.get("X402_FACILITATOR_API_KEY")

    if fac_url:
        verifier: Callable[[str], dict[str, Any]] = ProductionFacilitatorVerifier(
            facilitator_url=fac_url,
            pay_to=recipient,
            price_usd=price_usd,
            api_key=fac_key,
        )
        mode = "facilitator_http"
    else:
        verifier = default_facilitator_verifier
        mode = "local_mock"

    handler = make_handler(
        pay_to=recipient,
        price_usd=price_usd,
        verifier=verifier,
        verifier_mode=mode,
    )
    return ThreadingHTTPServer((host, port), handler)


def main() -> int:
    port_env = os.environ.get("X402_PORT") or os.environ.get("PORT") or "8402"
    default_host = "0.0.0.0" if (os.environ.get("X402_FACILITATOR_URL") or os.environ.get("PORT")) else "127.0.0.1"
    host = os.environ.get("X402_HOST", default_host)
    port = int(port_env)
    server = create_server(host=host, port=port)
    mode = "facilitator_http" if os.environ.get("X402_FACILITATOR_URL") else "local_mock"
    print(f"Alpha402 x402 v2 server listening on http://{host}:{port} (mode={mode})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
