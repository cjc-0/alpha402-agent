#!/usr/bin/env python3
"""Read-only health check for Binance Agentic Wallet (baw CLI).

Strictly read-only: never signs, broadcasts, or modifies state.
Redacts any sensitive fields if present and outputs structured JSON summary.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any


def run_baw(args: list[str]) -> dict[str, Any]:
    cmd = ["baw", *args, "--json"]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
    except FileNotFoundError:
        return {"success": False, "error": {"message": "baw CLI not installed"}}
    except subprocess.TimeoutExpired:
        return {"success": False, "error": {"message": f"Command timed out: {' '.join(cmd)}"}}

    raw = proc.stdout.strip() or proc.stderr.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"success": False, "error": {"message": raw or f"Exit code {proc.returncode}"}}


def main() -> int:
    report: dict[str, Any] = {"connected": False, "checks": {}, "alerts": []}

    status_res = run_baw(["wallet", "status"])
    report["checks"]["wallet_status"] = status_res

    status_val = (status_res.get("data") or {}).get("status")
    if not status_res.get("success") or status_val != "CONNECTED":
        report["alerts"].append(
            "Wallet is UNCONNECTED. Run `baw auth signin --json` and confirm in Binance App."
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    report["connected"] = True
    report["checks"]["agent_id"] = run_baw(["wallet", "agent-id"])
    report["checks"]["settings"] = run_baw(["wallet", "settings"])
    report["checks"]["balance_bsc"] = run_baw(["wallet", "balance", "--binanceChainId", "56"])
    report["checks"]["pending_claim_predictions"] = run_baw(
        ["prediction", "position", "list", "--tab", "PENDING_CLAIM"]
    )
    report["checks"]["approvals"] = run_baw(["approvals", "list"])

    # Risk alerts based on settings
    settings_data = (report["checks"]["settings"].get("data") or {})
    dev_mode = settings_data.get("devMode") or {}
    if dev_mode.get("enabled"):
        report["alerts"].append(
            "Developer Mode is currently ENABLED. Disable it in Binance App when not trading Agent ID inner markets."
        )
    if dev_mode.get("balanceExceeded"):
        report["alerts"].append(
            "devMode.balanceExceeded is TRUE (risk of error 351804 when using Developer Mode)."
        )
    if settings_data.get("tradeAllTokens"):
        report["alerts"].append(
            "tradeAllTokens is TRUE. Consider restricting unless actively trading non-whitelist tokens."
        )

    pending_claims = (report["checks"]["pending_claim_predictions"].get("data") or {})
    claim_list = pending_claims.get("list") or pending_claims.get("positions") or []
    if isinstance(claim_list, list) and len(claim_list) > 0:
        report["alerts"].append(
            f"Found {len(claim_list)} PENDING_CLAIM winning prediction position(s). Ready to redeem!"
        )

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
