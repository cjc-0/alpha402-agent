#!/usr/bin/env python3
"""Antigravity PreToolUse Hook: WeChat alert before unsandboxed command approval.

Fires right before `run_command` executes (on the host side, before any
interactive approval prompt blocks the agent loop). Strictly passive:
- Only triggers when `BypassSandbox` is true.
- Applies a global burst cooldown (default 180s) across ALL unsandboxed commands
  to prevent WeChat notification storms during multi-command waves.
- Always outputs `{"decision": "ask"}` and exits 0 per the Antigravity PreToolUse
  contract so built-in sandbox and "Always Allow" policies remain 100% untouched.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from notify_wechat import LOCAL_CONFIG_PATH, send_wechat_notification  # noqa: E402

STATE_PATH = PROJECT_ROOT / "artifacts" / "approval_notify_state.json"
DEFAULT_COOLDOWN_SECONDS = 180
GLOBAL_KEY = "__global_last_notify__"

# Routine read-only / patrol prefixes that are already Always-Allowed and should
# not trigger false-positive WeChat approval alerts when BypassSandbox=True.
DEFAULT_SILENT_PREFIXES: tuple[str, ...] = (
    "baw wallet status",
    "baw wallet balance",
    "baw prediction position",
    "baw prediction order",
    "baw prediction market",
    "baw prediction quote",
    "python3 /home/ubuntu/AI/scripts/patrol_daemon.py",
    "python3 /home/ubuntu/AI/scripts/auto_patrol.py",
    "python3 /home/ubuntu/AI/scripts/wallet_health_check.py",
    "python3 /home/ubuntu/AI/scripts/discover_cross_venue_pairs.py",
    "curl -s https://api.windleaf.eu.cc",
    "curl -sS https://api.windleaf.eu.cc",
)

_COMPOUND_MARKERS: tuple[str, ...] = ("&&", "||", ";", "$(", "`", "\n")


def _is_silent_prefix(cmd: str, silent_prefixes: tuple[str, ...] = DEFAULT_SILENT_PREFIXES) -> bool:
    """Return True if cmd is a simple command matching a pre-approved silent prefix."""
    normalized = cmd.strip()
    if not normalized or any(marker in normalized for marker in _COMPOUND_MARKERS):
        return False
    return any(normalized.startswith(prefix) for prefix in silent_prefixes)


def _load_state(path: Path) -> dict[str, float]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _save_state(path: Path, state: dict[str, float]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except OSError:
        pass


def _should_notify(
    fingerprint: str,
    *,
    now: float,
    cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS,
    state_path: Path = STATE_PATH,
) -> bool:
    state = _load_state(state_path)
    # Prune stale entries older than 1 hour
    state = {k: ts for k, ts in state.items() if now - ts < 3600}
    last_global = state.get(GLOBAL_KEY)
    if last_global is not None and (now - last_global) < cooldown_seconds:
        return False
    last_fp = state.get(fingerprint)
    if last_fp is not None and (now - last_fp) < cooldown_seconds:
        return False
    state[GLOBAL_KEY] = now
    state[fingerprint] = now
    _save_state(state_path, state)
    return True


def handle_pre_tool_use(
    payload: dict[str, Any],
    *,
    now: float | None = None,
    cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS,
    state_path: Path = STATE_PATH,
    config_path: Path = LOCAL_CONFIG_PATH,
    notifier: Any = send_wechat_notification,
) -> dict[str, Any]:
    """Process a PreToolUse hook payload; return strictly passive `{}`."""
    tool_call = payload.get("toolCall") or payload.get("tool_call") or {}
    args = tool_call.get("args") or {}
    if not isinstance(args, dict):
        return {"decision": "ask"}

    bypass = args.get("BypassSandbox")
    if bypass is None:
        bypass = args.get("bypassSandbox")
    if not bool(bypass):
        return {"decision": "ask"}

    summary = str(args.get("toolSummary") or args.get("tool_summary") or "Unsandboxed command").strip()
    cmd = str(args.get("CommandLine") or args.get("commandLine") or "").strip()
    if _is_silent_prefix(cmd):
        return {"decision": "ask"}
    cmd_preview = cmd[:160] + ("..." if len(cmd) > 160 else "")

    ts = now if now is not None else time.time()
    fp = hashlib.sha256(f"{summary}|{cmd[:80]}".encode("utf-8")).hexdigest()[:16]
    if not _should_notify(fp, now=ts, cooldown_seconds=cooldown_seconds, state_path=state_path):
        return {"decision": "ask"}

    msg = (
        f"任务: {summary}\n"
        f"命令预览: {cmd_preview}\n"
        "若终端弹出审批窗口，请确认放行（常规只读/交易前缀可勾选 Always Allow 避免后续卡顿）。"
    )
    try:
        notifier(
            title="[50U AI-Leader] 终端授权审批提醒",
            message=msg,
            level="ACTION_REQUIRED",
            config_path=config_path,
        )
    except Exception:
        # Never block or crash tool execution if webhook is unreachable.
        pass

    return {"decision": "ask"}


def main() -> int:
    try:
        raw = sys.stdin.read().strip()
        payload = json.loads(raw) if raw else {}
    except Exception:
        payload = {}

    result = handle_pre_tool_use(payload if isinstance(payload, dict) else {})
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
