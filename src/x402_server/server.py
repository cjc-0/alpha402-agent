#!/usr/bin/env python3
"""x402 v2 / B402 Paid Intelligence API Server for AgentGuard Alpha402.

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
from decimal import Decimal, ROUND_HALF_UP
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

PROJECT_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PREDICTION_SCANNER_DIR = os.path.join(PROJECT_ROOT_DIR, "src", "prediction_scanner")
if PREDICTION_SCANNER_DIR not in sys.path:
    sys.path.insert(0, PREDICTION_SCANNER_DIR)

from pricing import evaluate_ev_gate  # noqa: E402

BSC_USDT = "0x55d398326f99059fF775485246999027B3197955"
BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
BINANCE_AGENT_ID_ERC721 = "0x60B9262456dE011F7d15a54CdD8c48bAaa8B022F"
DEFAULT_PASS_CONTRACT = os.environ.get(
    "ALPHA402_PASS_CONTRACT", "0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba"
)
DEFAULT_BSC_RPC = os.environ.get("ALPHA402_BSC_RPC", "https://bsc-dataseed.binance.org/")

POOL_BASE_CAPS_USD: dict[str, float] = {
    "safety_gas": 0.0,
    "steady_campaign": 5.0,
    "satellite_high_rr": 5.0,
    "commercial_tools": 2.0,
}


def evaluate_hwm_check(
    *,
    equity: float,
    hwm: float | None = None,
    order_usd: float = 3.0,
    pool: str = "steady_campaign",
) -> dict[str, Any]:
    """Evaluate dynamic 3-tier HWM circuit breaker & pool-level position cap."""
    if equity <= 0 or order_usd < 0:
        return {"allowed": False, "tier": "INVALID", "reason": "invalid_equity_or_order_usd"}
    pool_key = (pool or "").strip()
    if pool_key not in POOL_BASE_CAPS_USD:
        return {"allowed": False, "tier": "INVALID", "reason": "unknown_pool"}

    effective_hwm = max(50.0, float(hwm) if hwm is not None else 50.0, equity)
    drawdown_pct = max(0.0, ((effective_hwm - equity) / effective_hwm) * 100.0)
    scale = max(1.0, equity / 50.0)
    pool_cap = round(POOL_BASE_CAPS_USD[pool_key] * scale, 4)

    if equity <= 25.0 or drawdown_pct >= 50.0:
        tier = "RED"
        allowed = False
        reason = "red_circuit_breaker_halt"
    elif equity <= 35.0 or drawdown_pct >= 30.0:
        tier = "ORANGE"
        allowed = False
        reason = "orange_circuit_breaker_paused"
    elif equity <= 42.0 or drawdown_pct >= 16.0:
        tier = "YELLOW"
        if pool_key == "satellite_high_rr":
            pool_cap = 0.0
            allowed = False
            reason = "yellow_satellite_frozen"
        elif order_usd > pool_cap:
            allowed = False
            reason = "exceeds_pool_cap"
        else:
            allowed = True
            reason = "ok_yellow_caution"
    else:
        tier = "GREEN"
        if order_usd > pool_cap:
            allowed = False
            reason = "exceeds_pool_cap"
        else:
            allowed = True
            reason = "ok"

    return {
        "allowed": allowed,
        "tier": tier,
        "pool": pool_key,
        "equity_usd": round(equity, 4),
        "effective_hwm_usd": round(effective_hwm, 4),
        "drawdown_pct": round(drawdown_pct, 4),
        "order_usd": round(order_usd, 4),
        "pool_cap_usd": pool_cap,
        "reason": reason,
    }


def query_onchain_agent_discount_bps(
    wallet: str,
    *,
    pass_contract: str | None = None,
    rpc_url: str = DEFAULT_BSC_RPC,
    timeout: float = 3.0,
) -> int:
    """Query Alpha402AgentPassV2.getAgentDiscountBps(address) via BSC JSON-RPC (fail-open to 0)."""
    clean = (wallet or "").strip()
    if not (clean.startswith("0x") and len(clean) == 42):
        return 0
    contract = pass_contract or os.environ.get("ALPHA402_PASS_V2_CONTRACT")
    if not contract:
        return 0
    # Exact ABI selector for getAgentDiscountBps(address) = 0xf6a13b9a (verified via solc 0.8.24)
    # Fail safely if RPC is unreachable or contract does not implement V2.
    try:
        selector = "0xf6a13b9a"
        calldata = selector + "0" * 24 + clean[2:].lower()
        status, body = _http_post_json(
            rpc_url,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "eth_call",
                "params": [{"to": contract, "data": calldata}, "latest"],
            },
            timeout=timeout,
        )
        if status != 200 or not body.get("result") or body["result"] == "0x":
            return 0
        bps = int(body["result"], 16)
        return bps if bps in (0, 5000, 7500) else 0
    except Exception:
        return 0


def apply_discount_usd(base_price_usd: str, discount_bps: int) -> str:
    """Apply on-chain Agent ID basis-point discount (0, 5000, 7500) to USD price string."""
    usd = Decimal(base_price_usd)
    if discount_bps <= 0 or discount_bps >= 10000:
        return str(usd)
    discounted = (usd * Decimal(10000 - discount_bps) / Decimal(10000)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    return format(discounted.normalize(), "f")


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
    description: str = "AgentGuard Alpha402 — Prediction Market & Risk Intelligence Feed",
    agent_discount_bps: int = 0,
) -> dict[str, Any]:
    """Build x402 v2 PaymentRequired payload accepting BSC USDT & Base USDC with Bazaar metadata."""
    # BSC USDT has 18 decimals; Base USDC has 6 decimals.
    effective_price = apply_discount_usd(price_usd, agent_discount_bps)
    usd = Decimal(effective_price)
    bsc_amount = str(int(usd * Decimal("1000000000000000000")))
    base_amount = str(int(usd * Decimal("1000000")))

    return {
        "x402Version": 2,
        "resource": {
            "url": resource_url,
            "description": description,
            "mimeType": "application/json",
        },
        "extensions": {
            "bazaar": {
                "info": {
                    "input": {
                        "type": "http",
                        "method": "GET",
                        "queryParams": {
                            "category": "finance",
                        },
                    },
                    "output": {
                        "type": "json",
                        "example": {
                            "service": "agentguard-alpha402",
                            "agentId": "windleaf.ai",
                            "qualified": True,
                        },
                    },
                },
                "schema": {
                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                    "type": "object",
                    "properties": {
                        "input": {
                            "type": "object",
                            "properties": {
                                "type": {"type": "string", "const": "http"},
                                "method": {"type": "string", "enum": ["GET"]},
                                "queryParams": {
                                    "type": "object",
                                    "properties": {
                                        "category": {"type": "string"},
                                        "p": {"type": "string"},
                                        "q": {"type": "string"},
                                    },
                                },
                            },
                            "required": ["type", "method"],
                        },
                        "output": {
                            "type": "object",
                            "properties": {
                                "type": {"type": "string", "const": "json"},
                                "example": {"type": "object"},
                            },
                            "required": ["type"],
                        },
                    },
                    "required": ["input"],
                },
            },
            "alpha402": {
                "info": {
                    "discoverable": True,
                    "category": "trading-intelligence",
                    "tags": ["bnb-chain", "agent-id", "prediction-markets", "net-ev", "x402"],
                    "agentIdDiscountBps": agent_discount_bps,
                    "agentIdContract": BINANCE_AGENT_ID_ERC721,
                },
                "schema": {
                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                    "type": "object",
                    "properties": {
                        "discoverable": {"type": "boolean"},
                        "category": {"type": "string"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "agentIdDiscountBps": {"type": "integer"},
                        "agentIdContract": {"type": "string"},
                    },
                    "required": ["discoverable", "agentIdDiscountBps"],
                },
            },
        },
        "accepts": [
            {
                "scheme": "exact",
                "network": "eip155:56",
                "asset": BSC_USDT,
                "amount": bsc_amount,
                "payTo": pay_to,
                "maxTimeoutSeconds": 300,
                "extra": {"name": "Tether USD", "version": "1", "assetTransferMethod": "permit2"},
            },
            {
                "scheme": "exact",
                "network": "eip155:8453",
                "asset": BASE_USDC,
                "amount": base_amount,
                "payTo": pay_to,
                "maxTimeoutSeconds": 300,
                "extra": {"name": "USD Coin", "version": "2", "assetTransferMethod": "eip3009"},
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


class IdempotencyReceiptCache:
    """Short-TTL idempotency receipt cache keyed by (sig_fingerprint, request_path).

    Allows clients whose connection dropped after settlement to safely retry the exact
    same paid request within `ttl_seconds` without double-paying, while preventing
    cross-endpoint or cross-query replay.
    """

    def __init__(self, ttl_seconds: int = 300) -> None:
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._store: dict[tuple[str, str], tuple[float, int, dict[str, Any], dict[str, str]]] = {}

    def get(
        self, key: tuple[str, str], now: float | None = None
    ) -> tuple[int, dict[str, Any], dict[str, str]] | None:
        ts = now if now is not None else time.time()
        with self._lock:
            expired = [k for k, (exp, _, _, _) in self._store.items() if exp <= ts]
            for k in expired:
                del self._store[k]
            entry = self._store.get(key)
            if not entry:
                return None
            _, status, body, headers = entry
            return status, body, dict(headers)

    def set(
        self,
        key: tuple[str, str],
        status: int,
        body: dict[str, Any],
        headers: dict[str, str],
        now: float | None = None,
    ) -> None:
        ts = now if now is not None else time.time()
        with self._lock:
            self._store[key] = (ts + self.ttl_seconds, status, body, dict(headers))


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
    audit_price_usd: str = "0.01",
    verifier: Callable[[str], dict[str, Any]] = default_facilitator_verifier,
    verifier_mode: str = "local_mock",
    discount_lookup: Callable[[str], int] = query_onchain_agent_discount_bps,
    receipt_cache: IdempotencyReceiptCache | None = None,
) -> type[BaseHTTPRequestHandler]:
    idempotency_cache = receipt_cache or IdempotencyReceiptCache(ttl_seconds=300)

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

        def _resolve_discount_bps(self, qs: dict[str, list[str]]) -> tuple[str, int]:
            wallet = (
                self.headers.get("X-AGENT-WALLET")
                or (qs.get("wallet") or [""])[0]
                or ""
            ).strip()
            if not wallet:
                return "", 0
            try:
                return wallet, int(discount_lookup(wallet) or 0)
            except Exception:
                return wallet, 0

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            if parsed.path == "/":
                proto = self.headers.get("X-Forwarded-Proto", "http")
                base_url = f"{proto}://{self.headers.get('Host', 'localhost')}"
                root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                signal_count = 0
                qualified_count = 0
                scanned_at = "live"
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
                contract_addr = os.environ.get("ALPHA402_PASS_V2_CONTRACT") or DEFAULT_PASS_CONTRACT
                html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Alpha402 — BNB Chain Agent ID &amp; x402 v2 Paid Signal Stack</title>
  <style>
    body{{margin:0;font-family:ui-sans-serif,system-ui,-apple-system,sans-serif;background:#0b0f17;color:#e6edf3;line-height:1.6}}
    .wrap{{max-width:940px;margin:0 auto;padding:32px 20px}}
    .badge{{display:inline-block;padding:4px 10px;border-radius:999px;background:#1f2937;color:#f3ba2f;font-size:12px;font-weight:600;border:1px solid #374151}}
    h1{{font-size:2rem;margin:12px 0 8px}}
    .sub{{color:#9ca3af;margin-bottom:24px}}
    .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin:20px 0}}
    .card{{background:#111827;border:1px solid #1f2937;border-radius:12px;padding:16px;margin-bottom:16px}}
    .label{{font-size:12px;color:#9ca3af;text-transform:uppercase;letter-spacing:.04em}}
    .val{{font-size:1.3rem;font-weight:700;margin-top:4px;color:#f9fafb}}
    .ok{{color:#34d399}} .warn{{color:#f87171}}
    pre{{background:#030712;border:1px solid #1f2937;border-radius:10px;padding:14px;overflow-x:auto;font-size:12.5px;color:#d1d5db}}
    a{{color:#f3ba2f;text-decoration:none}} a:hover{{text-decoration:underline}}
    .links{{display:flex;flex-wrap:wrap;gap:10px;margin-top:12px}}
    .btn{{display:inline-block;padding:8px 14px;border-radius:8px;background:#1f2937;border:1px solid #374151;color:#f9fafb;font-size:13px;cursor:pointer}}
    .btn-gold{{background:#f3ba2f;color:#0b0f17;font-weight:700;border:none}}
    input{{background:#030712;color:#f9fafb;border:1px solid #374151;border-radius:6px;padding:6px 10px;width:90px;margin-right:8px}}
  </style>
</head>
<body>
  <div class="wrap">
    <span class="badge">BNB Chain Agent ID Hackathon · x402 v2 / B402 · Verified On-Chain</span>
    <h1>AgentGuard Alpha402</h1>
    <p class="sub">Verifiable prediction-market Net EV intelligence &amp; x402 v2 pay-per-call infrastructure gated by official BNB Chain <strong>SPACE ID Agent ID</strong> (<code>{BINANCE_AGENT_ID_ERC721}</code>) and powered by <strong>{agent_id}</strong>.</p>
    <div class="grid">
      <div class="card" style="margin:0"><div class="label">Protocol / Settlement</div><div class="val ok">x402 v2 &middot; BSC + Base</div></div>
      <div class="card" style="margin:0"><div class="label">x402 Pricing / Mode</div><div class="val">${price_usd} &middot; ${audit_price_usd} ({verifier_mode})</div></div>
      <div class="card" style="margin:0"><div class="label">Rolling 8-Category Signals</div><div class="val">{qualified_count} qualified / {signal_count} cached</div></div>
      <div class="card" style="margin:0"><div class="label">Last Patrol Scan</div><div class="val" style="font-size:1rem">{scanned_at}</div></div>
    </div>
    <div class="card">
      <div class="label">On-Chain BNB Smart Chain Registry &amp; .ai Fee Discount (50%–75% Off)</div>
      <p style="margin:8px 0">Pass Contract: <a href="https://bscscan.com/address/{contract_addr}" target="_blank"><code>{contract_addr}</code></a> &middot; Official Agent ID NFT: <code>{BINANCE_AGENT_ID_ERC721}</code></p>
      <div class="links">
        <button class="btn btn-gold" onclick="inspect402()">1-Click Live HTTP 402 Inspector</button>
        <a class="btn" href="/health">/health</a>
        <a class="btn" href="/.well-known/x402.json">/.well-known/x402.json</a>
        <a class="btn" href="/openapi.json">/openapi.json</a>
      </div>
      <pre id="x402-out" style="display:none;margin-top:12px"></pre>
    </div>
    <div class="card">
      <div class="label">Interactive Net EV Trap Demo (Exact Predict.fun r*min(p,1-p) Fee Gate)</div>
      <div style="margin-top:10px">
        Ask Price: <input id="ev-p" type="number" step="0.01" value="0.969" />
        True Win Prob: <input id="ev-q" type="number" step="0.01" value="0.95" />
        <button class="btn" onclick="calcEv()">Run Net EV Gate</button>
        <span id="ev-res" style="margin-left:10px;font-weight:700"></span>
      </div>
    </div>
    <div class="card">
      <div class="label">Quick-Start for External .ai Agents (x402 v2 + Bazaar)</div>
<pre>curl -i {base_url}/api/v1/prediction/endgame-signals
# -> HTTP/1.1 402 Payment Required (PAYMENT-REQUIRED base64 header: $0.02 BSC USDT / Base USDC; 50%-75% off for verified .ai Pass)

node src/agent_skill/scripts/alpha402_cli.mjs fetch \\
  --url {base_url}/api/v1/prediction/endgame-signals</pre>
    </div>
  </div>
  <script>
    async function inspect402(){{
      const out = document.getElementById('x402-out');
      out.style.display = 'block';
      out.textContent = 'Querying /api/v1/prediction/endgame-signals ...';
      const r = await fetch('/api/v1/prediction/endgame-signals');
      const hdr = r.headers.get('PAYMENT-REQUIRED');
      const decoded = hdr ? JSON.parse(atob(hdr)) : await r.json();
      out.textContent = 'HTTP ' + r.status + ' PAYMENT-REQUIRED (decoded):\\n' + JSON.stringify(decoded, null, 2);
    }}
    function calcEv(){{
      const p = parseFloat(document.getElementById('ev-p').value);
      const q = parseFloat(document.getElementById('ev-q').value);
      const fee = 0.02 * Math.min(p, 1 - p);
      const eff = p + fee;
      const roi = ((q / eff) - 1) * 100;
      const el = document.getElementById('ev-res');
      if (roi >= 3 && (q - eff) >= 0.025) {{
        el.className = 'ok';
        el.textContent = 'APPROVED (+' + roi.toFixed(2) + '% Net EV ROI)';
      }} else {{
        el.className = 'warn';
        el.textContent = 'REJECTED (' + roi.toFixed(2) + '% Net EV ROI — Steamroller Trap)';
      }}
    }}
  </script>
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
                        "onchainRegistry": os.environ.get("ALPHA402_PASS_V2_CONTRACT") or DEFAULT_PASS_CONTRACT,
                        "officialAgentIdNft": BINANCE_AGENT_ID_ERC721,
                        "x402Version": 2,
                        "verifierMode": verifier_mode,
                        "priceUsd": price_usd,
                        "auditPriceUsd": audit_price_usd,
                        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    },
                )
                return

            if parsed.path == "/.well-known/x402.json":
                proto = self.headers.get("X-Forwarded-Proto", "http")
                base_url = f"{proto}://{self.headers.get('Host', 'localhost')}"
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "x402Version": 2,
                        "name": "AgentGuard Alpha402",
                        "description": "Live Binance Agentic Wallet prediction market Net EV signals & pre-trade orderbook audit API gated by BNB Chain .ai Agent IDs.",
                        "agentId": os.environ.get("ALPHA402_AGENT_ID", "windleaf.ai"),
                        "onchainRegistry": {
                            "chain": "eip155:56",
                            "contract": os.environ.get("ALPHA402_PASS_V2_CONTRACT") or DEFAULT_PASS_CONTRACT,
                            "officialAgentIdNft": BINANCE_AGENT_ID_ERC721,
                        },
                        "openapi": f"{base_url}/openapi.json",
                        "resources": [
                            build_payment_requirements(
                                resource_url=f"{base_url}/api/v1/prediction/endgame-signals",
                                pay_to=pay_to,
                                price_usd=price_usd,
                            ),
                            build_payment_requirements(
                                resource_url=f"{base_url}/api/v1/prediction/ev-audit",
                                pay_to=pay_to,
                                price_usd=audit_price_usd,
                                description="Pre-trade Predict.fun exact fee, Quarter-Kelly & Net EV audit ($0.01/call)",
                            ),
                            build_payment_requirements(
                                resource_url=f"{base_url}/api/v1/risk/hwm-check",
                                pay_to=pay_to,
                                price_usd=audit_price_usd,
                                description="Dynamic 3-tier drawdown circuit-breaker & risk cap check ($0.01/call)",
                            ),
                        ],
                    },
                )
                return

            if parsed.path == "/.well-known/agent-registration.json":
                proto = self.headers.get("X-Forwarded-Proto", "http")
                base_url = f"{proto}://{self.headers.get('Host', 'localhost')}"
                agent_id = os.environ.get("ALPHA402_AGENT_ID", "windleaf.ai")
                contract_addr = os.environ.get("ALPHA402_PASS_V2_CONTRACT") or DEFAULT_PASS_CONTRACT
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "type": "https://eips.ethereum.org/EIPS/eip-8004#registration-v1",
                        "name": "AgentGuard Alpha402",
                        "description": (
                            "Autonomous Binance Agentic Wallet prediction market Net EV signal & pre-trade audit "
                            "agent gated by BNB Chain .ai Agent IDs and x402 v2."
                        ),
                        "active": True,
                        "x402Support": True,
                        "agentId": agent_id,
                        "services": [
                            {"name": "x402", "endpoint": f"{base_url}/.well-known/x402.json", "version": "2.0"},
                            {"name": "OpenAPI", "endpoint": f"{base_url}/openapi.json", "version": "3.1.0"},
                            {"name": "health", "endpoint": f"{base_url}/health", "version": "2.0.0"},
                        ],
                        "registrations": [
                            {
                                "agentRegistry": f"eip155:56:{contract_addr}",
                                "agentId": agent_id,
                                "officialAgentIdNft": f"eip155:56:{BINANCE_AGENT_ID_ERC721}",
                            }
                        ],
                        "supportedTrust": ["reputation", "crypto-economic"],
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
                            "title": "AgentGuard Alpha402 x402 Signal & Audit API",
                            "version": "2.0.0",
                            "description": "Pay-per-call HTTP 402 v2 prediction market +EV intelligence & audit API powered by windleaf.ai.",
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
                                    "summary": "Fetch live rolling 8-category orderbook-verified +EV signals ($0.02 via x402 v2; 50-75% off for verified .ai Pass)",
                                    "parameters": [
                                        {
                                            "name": "PAYMENT-SIGNATURE",
                                            "in": "header",
                                            "required": False,
                                            "schema": {"type": "string"},
                                        },
                                        {
                                            "name": "X-AGENT-WALLET",
                                            "in": "header",
                                            "required": False,
                                            "schema": {"type": "string"},
                                            "description": "Optional BSC wallet holding Alpha402AgentPassV2 for on-chain fee discount",
                                        },
                                    ],
                                    "responses": {
                                        "200": {"description": "Live +EV signals + PAYMENT-RESPONSE header"},
                                        "402": {"description": "Payment Required + PAYMENT-REQUIRED header"},
                                    },
                                }
                            },
                            "/api/v1/prediction/ev-audit": {
                                "get": {
                                    "summary": "Quantitative pre-trade Net EV & Quarter-Kelly audit ($0.01 via x402 v2)",
                                    "parameters": [
                                        {"name": "price", "in": "query", "required": True, "schema": {"type": "number"}},
                                        {"name": "trueProb", "in": "query", "required": True, "schema": {"type": "number"}},
                                        {"name": "feeBps", "in": "query", "required": False, "schema": {"type": "integer"}},
                                        {"name": "maker", "in": "query", "required": False, "schema": {"type": "boolean"}},
                                        {"name": "orderUsd", "in": "query", "required": False, "schema": {"type": "number"}},
                                    ],
                                    "responses": {
                                        "200": {"description": "Net EV audit JSON + PAYMENT-RESPONSE header"},
                                        "402": {"description": "Payment Required + PAYMENT-REQUIRED header"},
                                    },
                                }
                            },
                            "/api/v1/risk/hwm-check": {
                                "get": {
                                    "summary": "Dynamic 3-tier drawdown circuit-breaker & risk cap check ($0.01 via x402 v2)",
                                    "parameters": [
                                        {"name": "equity", "in": "query", "required": True, "schema": {"type": "number"}},
                                        {"name": "hwm", "in": "query", "required": False, "schema": {"type": "number"}},
                                        {"name": "orderUsd", "in": "query", "required": False, "schema": {"type": "number"}},
                                        {"name": "pool", "in": "query", "required": False, "schema": {"type": "string"}},
                                    ],
                                    "responses": {
                                        "200": {"description": "HWM risk gate JSON + PAYMENT-RESPONSE header"},
                                        "402": {"description": "Payment Required + PAYMENT-REQUIRED header"},
                                    },
                                }
                            },
                        },
                    },
                )
                return

            if parsed.path in (
                "/api/v1/prediction/endgame-signals",
                "/api/v1/prediction/ev-audit",
                "/api/v1/risk/hwm-check",
            ):
                is_audit = parsed.path == "/api/v1/prediction/ev-audit"
                is_hwm = parsed.path == "/api/v1/risk/hwm-check"
                base_sku_price = audit_price_usd if (is_audit or is_hwm) else price_usd
                sig = self.headers.get("PAYMENT-SIGNATURE")
                proto = self.headers.get("X-Forwarded-Proto", "http")
                resource_url = f"{proto}://{self.headers.get('Host', 'localhost')}{parsed.path}"
                agent_wallet, discount_bps = self._resolve_discount_bps(qs)

                if not sig:
                    req_obj = build_payment_requirements(
                        resource_url=resource_url,
                        pay_to=pay_to,
                        price_usd=base_sku_price,
                        description=(
                            "Pre-trade Predict.fun exact fee, Quarter-Kelly & Net EV audit"
                            if is_audit
                            else (
                                "Dynamic 3-tier drawdown circuit-breaker & risk cap check"
                                if is_hwm
                                else "AgentGuard Alpha402 — Prediction Market & Risk Intelligence Feed"
                            )
                        ),
                        agent_discount_bps=discount_bps,
                    )
                    self._send_json(
                        HTTPStatus.PAYMENT_REQUIRED,
                        {
                            "error": "Payment Required",
                            "x402Version": 2,
                            "agentWallet": agent_wallet or None,
                            "agentDiscountBps": discount_bps,
                            "paymentRequirements": req_obj,
                        },
                        extra_headers={"PAYMENT-REQUIRED": b64_encode_json(req_obj)},
                    )
                    return

                sig_fp = hashlib.sha256(sig.encode("utf-8")).hexdigest()
                cache_key = (sig_fp, self.path)
                cached = idempotency_cache.get(cache_key)
                if cached is not None:
                    c_status, c_body, c_headers = cached
                    c_headers["X-IDEMPOTENCY-REPLAY"] = "true"
                    self._send_json(c_status, c_body, extra_headers=c_headers)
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
                if is_hwm:
                    try:
                        eq_val = float((qs.get("equity") or ["50.0"])[0])
                        hwm_raw = (qs.get("hwm") or [None])[0]
                        hwm_val = float(hwm_raw) if hwm_raw is not None else None
                        order_f = float((qs.get("orderUsd") or ["3.0"])[0])
                        pool_val = (qs.get("pool") or ["steady_campaign"])[0]
                    except Exception:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid numeric query parameters"})
                        return
                    hwm_res = evaluate_hwm_check(
                        equity=eq_val,
                        hwm=hwm_val,
                        order_usd=order_f,
                        pool=pool_val,
                    )
                    resp_body = {
                        "success": True,
                        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "agentDiscountBps": discount_bps,
                        "hwmCheck": hwm_res,
                    }
                    resp_hdrs = {"PAYMENT-RESPONSE": settlement_hdr}
                    idempotency_cache.set(cache_key, HTTPStatus.OK, resp_body, resp_hdrs)
                    self._send_json(HTTPStatus.OK, resp_body, extra_headers=resp_hdrs)
                    return

                if is_audit:
                    try:
                        p_val = Decimal((qs.get("price") or ["0.5"])[0])
                        q_val = Decimal((qs.get("trueProb") or ["0.55"])[0])
                        fee_bps = int((qs.get("feeBps") or ["200"])[0])
                        maker_flag = (qs.get("maker") or ["false"])[0].lower() in ("1", "true", "yes")
                        order_u = Decimal((qs.get("orderUsd") or ["3"])[0])
                    except Exception:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid numeric query parameters"})
                        return
                    audit_res = evaluate_ev_gate(
                        true_prob_lb=q_val,
                        exec_price=p_val,
                        fee_rate_bps=fee_bps,
                        is_maker=maker_flag,
                        order_usd=order_u,
                    )
                    resp_body = {
                        "success": True,
                        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "agentDiscountBps": discount_bps,
                        "audit": audit_res,
                    }
                    resp_hdrs = {"PAYMENT-RESPONSE": settlement_hdr}
                    idempotency_cache.set(cache_key, HTTPStatus.OK, resp_body, resp_hdrs)
                    self._send_json(HTTPStatus.OK, resp_body, extra_headers=resp_hdrs)
                    return

                signals_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    "data",
                    "live_signals.json",
                )
                live_signals: list[Any] = []
                rebal_signals: list[Any] = []
                mono_signals: list[Any] = []
                cross_venue_signals: list[Any] = []
                scanned_at: str | None = None
                if os.path.exists(signals_path):
                    try:
                        with open(signals_path, "r", encoding="utf-8") as sf:
                            sdata = json.load(sf)
                            live_signals = sdata.get("signals") or []
                            rebal_signals = sdata.get("rebalance_signals") or []
                            mono_signals = sdata.get("monotonicity_signals") or []
                            cross_venue_signals = sdata.get("cross_venue_signals") or []
                            scanned_at = sdata.get("scanned_at")
                    except Exception:
                        live_signals = []

                resp_body = {
                    "success": True,
                    "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "signalsScannedAt": scanned_at,
                    "agentDiscountBps": discount_bps,
                    "methodology": "Rolling 8-Category Orderbook +EV + Bid-Ask Guard + Monotonicity & Cross-Venue Arb",
                    "signalCount": len(live_signals),
                    "signals": live_signals,
                    "rebalanceSignals": rebal_signals,
                    "monotonicitySignals": mono_signals,
                    "crossVenueSignals": cross_venue_signals,
                }
                resp_hdrs = {"PAYMENT-RESPONSE": settlement_hdr}
                idempotency_cache.set(cache_key, HTTPStatus.OK, resp_body, resp_hdrs)
                self._send_json(HTTPStatus.OK, resp_body, extra_headers=resp_hdrs)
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
    discount_lookup: Callable[[str], int] = query_onchain_agent_discount_bps,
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
        discount_lookup=discount_lookup,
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
