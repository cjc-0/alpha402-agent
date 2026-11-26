#!/usr/bin/env python3
"""Antigravity Stop Hook: enforces Owner-mode closure before ending a turn.

Guardrails against infinite loops:
- Immediately allows stop if `continuationActive` is true or `terminationReason`
  is not `NO_TOOL_CALL` (e.g., USER_CANCELED, ERROR, MAX_INVOCATIONS).
- Blocks stop when there is a concrete, actionable discipline or engineering gap:
  1. Uncommitted source changes under `src/`, `scripts/`, or `tests/`
     (prevents leaving half-finished/untested code behind).
  2. Stale `artifacts/patrol_latest.json` (>45 minutes old), signaling that
     the 24/7 background `patrol_daemon.py` may have died.
  3. Passive deferral / permission-seeking ending in the final assistant reply
     (e.g. "要我现在修吗？" / "要不要继续？") outside legitimate high-risk capital gates.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PATROL_PATH = PROJECT_ROOT / "artifacts" / "patrol_latest.json"
MAX_PATROL_AGE_SECONDS = 45 * 60

PASSIVE_DEFERRAL_PATTERNS = (
    re.compile(r"要我现在[^\n。！？?]{0,30}吗[？?]"),
    re.compile(r"要不要(现在|立刻)?[^\n。！？?]{0,20}(继续|执行|修|改|部署|推进|开始)"),
    re.compile(r"是否需要我[^\n。！？?]{0,25}(继续|执行|修|改|部署|推进|开始)"),
    re.compile(r"需要我(现在|立刻)?(帮您|帮你|为你)?[^\n。！？?]{0,25}吗[？?]"),
    re.compile(r"请确认是否(继续|执行|修复|修改|推进)"),
    re.compile(r"(?i)\b(should i proceed|want me to go ahead|would you like me to (fix|proceed|continue))\b"),
)

HIGH_RISK_GATE_EXEMPTIONS = (
    "高危资金闸门",
    "对外转账",
    "域名转账",
    "超限额",
    "修改风控",
    "熔断参数",
    "DevMode",
    "Developer Mode",
    "EIP-712",
    "扫码",
)


def read_last_assistant_reply(transcript_path: str | Path | None) -> str:
    """Return the latest non-empty PLANNER_RESPONSE content from transcript.jsonl."""
    if not transcript_path:
        return ""
    path = Path(transcript_path)
    if not path.exists():
        return ""
    last_reply = ""
    try:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("type") == "PLANNER_RESPONSE" and not obj.get("tool_calls"):
                    content = str(obj.get("content") or "").strip()
                    if content:
                        last_reply = content
    except OSError:
        return ""
    return last_reply


def detect_passive_deferral(reply_text: str) -> str | None:
    """Detect forbidden Leader-discipline deferral in the tail of a reply.

    Exempts genuine high-risk capital/security gates defined in AGENTS.md Section 4.
    """
    text = (reply_text or "").strip()
    if not text:
        return None
    if any(token in text for token in HIGH_RISK_GATE_EXEMPTIONS):
        return None
    tail = text[-320:]
    for pattern in PASSIVE_DEFERRAL_PATTERNS:
        m = pattern.search(tail)
        if m:
            return m.group(0)
    return None


def find_dirty_code_files(repo_root: Path = PROJECT_ROOT) -> list[str]:
    """Return uncommitted modified/untracked files under src/, scripts/, tests/."""
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except Exception:
        return []

    dirty: list[str] = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        rel = line[3:].strip().strip('"')
        if rel.startswith(("src/", "scripts/", "tests/")):
            dirty.append(rel)
    return dirty


def patrol_age_seconds(
    patrol_path: Path = PATROL_PATH,
    *,
    now: datetime | None = None,
) -> float | None:
    if not patrol_path.exists():
        return None
    try:
        data = json.loads(patrol_path.read_text(encoding="utf-8"))
        raw_ts = str(data.get("patrol_at") or "").strip()
        if not raw_ts:
            return None
        ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        ref = now or datetime.now(timezone.utc)
        return max(0.0, (ref - ts).total_seconds())
    except Exception:
        return None


def evaluate_stop(
    payload: dict[str, Any],
    *,
    dirty_files: list[str] | None = None,
    patrol_age: float | None = None,
    max_patrol_age_seconds: int = MAX_PATROL_AGE_SECONDS,
    last_reply: str | None = None,
) -> dict[str, Any]:
    if payload.get("continuationActive"):
        return {"decision": "stop"}

    reason = str(payload.get("terminationReason") or "NO_TOOL_CALL")
    if reason != "NO_TOOL_CALL":
        return {"decision": "stop"}

    issues: list[str] = []
    dirty = dirty_files if dirty_files is not None else find_dirty_code_files()
    if dirty:
        preview = ", ".join(dirty[:5])
        issues.append(f"存在未提交的源码改动 ({preview})，请先跑完单元测试并规范提交。")

    age = patrol_age if patrol_age is not None else patrol_age_seconds()
    if age is not None and age > max_patrol_age_seconds:
        mins = int(age // 60)
        issues.append(f"artifacts/patrol_latest.json 已 {mins} 分钟未刷新，请核查并恢复 15 分钟 patrol_daemon.py。")

    reply_text = (
        last_reply
        if last_reply is not None
        else read_last_assistant_reply(payload.get("transcriptPath"))
    )
    matched_deferral = detect_passive_deferral(reply_text)
    if matched_deferral:
        issues.append(
            f"检测到向用户请示/甩确认的违规措辞（\"{matched_deferral}\"），违反 AGENTS.md Leader 执行纪律；请直接拍板执行完并交付结果。"
        )

    if issues:
        return {
            "decision": "continue",
            "reason": "[Owner模式 Stop 闸门拦截] " + " ".join(issues),
        }

    return {"decision": "stop"}


def main() -> int:
    try:
        raw = sys.stdin.read().strip()
        payload = json.loads(raw) if raw else {}
    except Exception:
        payload = {}

    result = evaluate_stop(payload if isinstance(payload, dict) else {})
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
