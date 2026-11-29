#!/usr/bin/env python3
"""Autonomous 24/7 patrol script for the 50U AI Agent Project.

Performs:
1. Wallet connection & session TTL check (also refreshes 48h inactivity timer).
2. Auto-detects PENDING_CLAIM winning prediction positions and redeems them via `baw prediction trade redeem`.
3. Rotates multi-category live prediction scans (`sports`, `tech`, `economy`, `politics`) into `data/live_signals.json`.
4. Runs SSOT ledger & HWM circuit-breaker status check.
5. Sends WeChat notifications via n8n gateway with 4-hour deduplication cooldown to prevent alert storms.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
NOTIFY_STATE_PATH = ARTIFACTS_DIR / "notify_state.json"
ALERT_COOLDOWN_SECONDS = 4 * 3600  # 4 hours dedupe window for repeated identical alerts
SCAN_CATEGORIES = ["sports", "esports", "tech", "economy", "politics", "crypto", "finance", "culture"]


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


def should_send_alert(
    alert_key: str,
    *,
    now_ts: float | None = None,
    state_path: Path = NOTIFY_STATE_PATH,
    cooldown_seconds: int = ALERT_COOLDOWN_SECONDS,
) -> bool:
    """Return True if this alert key has not been sent within `cooldown_seconds`."""
    now = now_ts if now_ts is not None else time.time()
    state: dict[str, float] = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            state = {}

    if alert_key in state and (now - float(state[alert_key])) < cooldown_seconds:
        return False

    state[alert_key] = now
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return True


def pick_scan_category(now_ts: float | None = None) -> str:
    """Rotate across SCAN_CATEGORIES every 15-minute slot without phase-locking on 2h crons."""
    slot = int((now_ts if now_ts is not None else time.time()) // 900)
    n = len(SCAN_CATEGORIES)
    return SCAN_CATEGORIES[(slot + (slot // n)) % n]


def main() -> int:
    now_dt = datetime.now(timezone.utc)
    now = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    category = pick_scan_category()
    report: dict[str, Any] = {
        "patrol_at": now,
        "scan_category": category,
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
                [
                    "baw",
                    "prediction",
                    "trade",
                    "redeem",
                    "--tokenIds",
                    ",".join(token_ids),
                    "--binanceChainId",
                    "56",
                    "--json",
                ]
            )
            report["redeemed_tokens"] = token_ids
            report["redeem_result"] = redeem_res

        # 3. Refresh live signals for rotated category
        scan_res = run_cmd(
            [
                sys.executable,
                str(PROJECT_ROOT / "src" / "prediction_scanner" / "scanner.py"),
                "--category",
                category,
                "--limit",
                "25",
                "--enrich",
            ],
            timeout=60,
        )
        report["live_scan_summary"] = {
            "category": category,
            "topics_scanned": scan_res.get("topics_scanned", 0),
            "candidates_found": scan_res.get("candidates_found", 0),
            "signals_count": len(scan_res.get("signals") or []),
            "rebalance_signals_count": len(scan_res.get("rebalance_signals") or []),
            "event_radar_count": scan_res.get("event_radar_count", 0),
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

    # 5. Push WeChat notification with 4h dedupe cooldown (never spam)
    notify_events: list[str] = []
    if report["actions_needed_from_assistant"]:
        notify_events.extend(report["actions_needed_from_assistant"])
    if report["redeemed_tokens"]:
        notify_events.append(
            f"Auto-redeemed {len(report['redeemed_tokens'])} winning prediction position(s): {report['redeemed_tokens']}"
        )

    if notify_events:
        msg_body = "\n".join(notify_events)
        alert_key = hashlib.sha256(msg_body.encode("utf-8")).hexdigest()[:16]
        # Always notify on actual redeemed winnings; apply 4h cooldown on repeated action_required alerts
        is_redemption = bool(report["redeemed_tokens"])
        if is_redemption or should_send_alert(alert_key):
            level = "ACTION_REQUIRED" if report["actions_needed_from_assistant"] else "INFO"
            title = "[50U Agent] 需要助手协助" if level == "ACTION_REQUIRED" else "[50U Agent] 自动赎回入账通知"
            notify_res = run_cmd(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "scripts" / "notify_wechat.py"),
                    "--title",
                    title,
                    "--message",
                    msg_body,
                    "--level",
                    level,
                ]
            )
            report["wechat_notify"] = notify_res
        else:
            report["wechat_notify"] = {"skipped": True, "reason": "cooldown_4h_active"}
        out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
