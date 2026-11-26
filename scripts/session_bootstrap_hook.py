#!/usr/bin/env python3
"""Antigravity (AGY) SessionStart Hook for cross-session persistent memory.

Reads AGY common metadata JSON from stdin and outputs an official `SessionStart`
payload (`injectSteps[].systemMessage.systemMessage`) containing the latest
SSOT ledger, active campaigns/positions, pending backlog, and patrol snapshot.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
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


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def evaluate_team_review_triggers(
    governance: dict[str, Any],
    *,
    equity: float,
    hwm: float,
    cb_level: str = "NORMAL",
    now: datetime | None = None,
) -> list[str]:
    """Return list of active triggers requiring the 4-agent investment & red-team committee."""
    if not governance:
        return []
    ref = now or datetime.now(timezone.utc)
    triggers: list[str] = []

    # 1. Weekly cadence check
    next_weekly = _parse_iso(governance.get("next_weekly_review_at"))
    if next_weekly is not None and ref >= next_weekly:
        triggers.append(f"周度例行投委会已到期 (计划: {governance.get('next_weekly_review_at')})")

    # 2. Locked milestone / pre-submission event reviews
    for ev in governance.get("event_reviews") or []:
        if ev.get("status") != "pending":
            continue
        due_dt = _parse_iso(ev.get("due_at"))
        if due_dt is not None and ref >= due_dt:
            triggers.append(f"里程碑事件红队到期 [{ev.get('id')}]: {ev.get('title')}")

    # 3. Circuit breaker drawdown trigger
    cb_set = {str(x).upper() for x in (governance.get("circuit_breaker_triggers") or ["YELLOW", "ORANGE", "RED"])}
    if str(cb_level).upper() in cb_set:
        triggers.append(f"风控熔断触发 ({cb_level})，强制召开红队止血复盘")

    # 4. NAV milestone crossing trigger
    last_m = float(governance.get("last_reviewed_milestone_usd") or 50.0)
    for m in sorted(float(x) for x in (governance.get("nav_milestones_usd") or [])):
        if equity >= m and m > last_m:
            triggers.append(f"净值跨过新里程碑 ${m:.0f} USDT (当前 ${equity:.2f})，需召开分仓重评与盈利转安全垫评审")
            break

    return triggers


def build_memory_brief(now: datetime | None = None) -> str:
    ledger = read_json(PROJECT_ROOT / "data" / "ledger.json")
    campaigns = read_json(PROJECT_ROOT / "data" / "campaigns.json")
    backlog = read_json(PROJECT_ROOT / "data" / "backlog.json")
    patrol = read_json(PROJECT_ROOT / "artifacts" / "patrol_latest.json")
    governance = read_json(PROJECT_ROOT / "data" / "governance.json")

    pools = ledger.get("pools") or {}
    equity = sum(float(v) for v in pools.values()) if pools else 50.0
    hwm = float(ledger.get("high_water_mark", 50.0))
    cb_level = str(((patrol.get("ledger_status") or {}).get("circuit_breaker") or {}).get("level") or "NORMAL")

    pending_tasks = [
        f"- [{t.get('priority')}] {t.get('id')}: {t.get('title')} ({t.get('status')})"
        for t in (backlog.get("tasks") or [])
        if t.get("status") != "done"
    ]
    camp_lines = [
        f"- {c.get('name')} | status={c.get('status')} | deadline={c.get('deadline_utc')}"
        for c in (campaigns.get("campaigns") or [])
    ]

    triggers = evaluate_team_review_triggers(
        governance, equity=equity, hwm=hwm, cb_level=cb_level, now=now
    )
    gov_line = (
        "- [TEAM_REVIEW_DUE] 立即拉起 4 人投研与红队专班: " + "；".join(triggers)
        if triggers
        else f"- 投委会节奏: 上次复盘 {governance.get('last_team_review_at', 'n/a')} | 下次周会 {governance.get('next_weekly_review_at', 'n/a')} | 已锁定 72h 终审红队 2026-12-06T08:00:00Z"
    )

    lines = [
        "[50U AI-Leader 跨会话记忆自动恢复 (AGY SessionStart Hook)]",
        f"- 当前总净值: ${equity:.2f} USDT (HWM: ${hwm:.2f}, 分仓: {json.dumps(pools, ensure_ascii=False)})",
        f"- 最近巡检: {patrol.get('patrol_at', 'unknown')} | 钱包连接: {patrol.get('wallet_connected', 'unknown')} | 会话过期: {patrol.get('session_expire_time', 'unknown')}",
        gov_line,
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
