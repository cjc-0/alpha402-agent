#!/usr/bin/env python3
"""Autonomous 24/7 patrol script for the 50U AI Agent Project.

Performs:
1. Wallet connection & session TTL check (also refreshes 48h inactivity timer).
2. Auto-detects PENDING_CLAIM winning prediction positions and redeems them via `baw prediction trade redeem`.
3. Refreshes live prediction market End-Game Discount signals (`data/live_signals.json`).
4. Runs SSOT ledger & HWM circuit-breaker status check.
5. Writes latest patrol snapshot to `artifacts/patrol_latest.json`.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"


def run_cmd(cmd: list[str], timeout: int = 45) -> dict[str, Any]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return {"success": False, "error": f"Timed out: {' '.join(cmd)}"}
    raw = proc.stdout.strip() or proc.stderr.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"success": proc.returncode == 0, "raw": raw, "returncode": proc.returncode}


def main() -> int:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report: dict[str, Any] = {
        "patrol_at": now,
        "wallet_connected": False,
        "redeemed_tokens": [],
        "actions_needed_from_assistant": [],
    }

    # 1. Wallet status & settings (refreshes 48h inactivity timer)
    status = run_cmd(["baw", "wallet", "status", "--json"])
    if not status.get("success") or (status.get("data") or {}).get("status") != "CONNECTED":
        report["actions_needed_from_assistant"].append(
            "Wallet session is UNCONNECTED. Need assistant to scan QR code via `baw auth signin`."
        )
    else:
        report["wallet_connected"] = True
        settings = run_cmd(["baw", "wallet", "settings", "--json"])
        sdata = settings.get("data") or {}
        report["session_expire_time"] = sdata.get("sessionExpireTime")
        report["sign_in_max_time"] = sdata.get("signInMaxTime")

        # 2. Check PENDING_CLAIM winning positions & auto-redeem
        claims = run_cmd(["baw", "prediction", "position", "list", "--tab", "PENDING_CLAIM", "--json"])
        positions = (claims.get("data") or {}).get("positions") or []
        token_ids = [str(p["tokenId"]) for p in positions if p.get("tokenId") and p.get("canClaim", True)]
        if token_ids:
            redeem_res = run_cmd(
                ["baw", "prediction", "trade", "redeem", "--tokenIds", ",".join(token_ids), "--binanceChainId", "56", "--json"]
            )
            report["redeemed_tokens"] = token_ids
            report["redeem_result"] = redeem_res

        # 3. Refresh live signals for Paper Trading & x402 API
        scan_res = run_cmd(
            [
                sys.executable,
                str(PROJECT_ROOT / "src" / "prediction_scanner" / "scanner.py"),
                "--category",
                "sports",
                "--limit",
                "15",
                "--enrich",
            ],
            timeout=60,
        )
        report["live_scan_summary"] = {
            "topics_scanned": scan_res.get("topics_scanned", 0),
            "candidates_found": scan_res.get("candidates_found", 0),
            "signals_count": len(scan_res.get("signals") or []),
        }

    # 4. Ledger & Circuit Breaker status
    ledger_res = run_cmd([sys.executable, str(PROJECT_ROOT / "scripts" / "ledger_cli.py"), "status"])
    report["ledger_status"] = ledger_res
    cb_level = (ledger_res.get("circuit_breaker") or {}).get("level")
    if cb_level in ("ORANGE", "RED"):
        report["actions_needed_from_assistant"].append(
            f"Circuit breaker triggered ({cb_level}). Active trading halted per AGENTS.md."
        )

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = ARTIFACTS_DIR / "patrol_latest.json"
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 5. Push WeChat notification via n8n gateway only when assistant action is needed or winnings redeemed
    notify_events: list[str] = []
    if report["actions_needed_from_assistant"]:
        notify_events.extend(report["actions_needed_from_assistant"])
    if report["redeemed_tokens"]:
        notify_events.append(f"Auto-redeemed {len(report['redeemed_tokens'])} winning prediction position(s)!")

    if notify_events:
        level = "ACTION_REQUIRED" if report["actions_needed_from_assistant"] else "INFO"
        title = "[50U Agent] 需要助手协助" if level == "ACTION_REQUIRED" else "[50U Agent] 自动赎回入账通知"
        notify_res = run_cmd(
            [
                sys.executable,
                str(PROJECT_ROOT / "scripts" / "notify_wechat.py"),
                "--title",
                title,
                "--message",
                "\n".join(notify_events),
                "--level",
                level,
            ]
        )
        report["wechat_notify"] = notify_res
        out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
