#!/usr/bin/env python3
"""Antigravity (AGY) SessionStart Hook for cross-session persistent memory.

Reads AGY common metadata JSON from stdin and outputs an official `SessionStart`
payload (`injectSteps[].systemMessage.systemMessage`) containing the latest
SSOT ledger, active campaigns/positions, pending backlog, and patrol snapshot.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def build_memory_brief() -> str:
    ledger = read_json(PROJECT_ROOT / "data" / "ledger.json")
    campaigns = read_json(PROJECT_ROOT / "data" / "campaigns.json")
    backlog = read_json(PROJECT_ROOT / "data" / "backlog.json")
    patrol = read_json(PROJECT_ROOT / "artifacts" / "patrol_latest.json")

    pools = ledger.get("pools") or {}
    equity = sum(float(v) for v in pools.values()) if pools else 50.0
    hwm = float(ledger.get("high_water_mark", 50.0))

    pending_tasks = [
        f"- [{t.get('priority')}] {t.get('id')}: {t.get('title')} ({t.get('status')})"
        for t in (backlog.get("tasks") or [])
        if t.get("status") != "done"
    ]
    camp_lines = [
        f"- {c.get('name')} | status={c.get('status')} | deadline={c.get('deadline_utc')}"
        for c in (campaigns.get("campaigns") or [])
    ]

    lines = [
        "[50U AI-Leader 跨会话记忆自动恢复 (AGY SessionStart Hook)]",
        f"- 当前总净值: ${equity:.2f} USDT (HWM: ${hwm:.2f}, 分仓: {json.dumps(pools, ensure_ascii=False)})",
        f"- 最近巡检: {patrol.get('patrol_at', 'unknown')} | 钱包连接: {patrol.get('wallet_connected', 'unknown')} | 会话过期: {patrol.get('session_expire_time', 'unknown')}",
        "- 活跃战役与在途持仓:",
        *(camp_lines or ["- (none)"]),
        "- 未完成 Backlog 作战队列:",
        *(pending_tasks or ["- (all done)"]),
        "- 恢复行动要求: 你是项目唯一负责人(Leader)，用户是助手与验收方；微信通知网关已就绪(`scripts/notify_wechat.py`)。若本会话尚未启动 15 分钟 `scripts/patrol_daemon.py` 与每 2 小时自主推进 `schedule` Cron，请在首轮立即恢复并按 Backlog 继续推进。",
    ]
    return "\n".join(lines)


def main() -> int:
    # Consume stdin per AGY hook contract (ignore empty or malformed input safely)
    try:
        _ = sys.stdin.read()
    except Exception:
        pass

    brief = build_memory_brief()
    out = {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": brief,
                }
            }
        ]
    }
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
