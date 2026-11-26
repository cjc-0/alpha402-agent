#!/usr/bin/env python3
"""Antigravity Stop Hook: enforces Owner-mode closure before ending a turn.

Guardrails against infinite loops:
- Immediately allows stop if `continuationActive` is true or `terminationReason`
  is not `NO_TOOL_CALL` (e.g., USER_CANCELED, ERROR, MAX_INVOCATIONS).
- Only blocks stop when there is a concrete, actionable engineering gap:
  1. Uncommitted source changes under `src/`, `scripts/`, or `tests/`
     (prevents leaving half-finished/untested code behind).
  2. Stale `artifacts/patrol_latest.json` (>45 minutes old), signaling that
     the 24/7 background `patrol_daemon.py` may have died.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PATROL_PATH = PROJECT_ROOT / "artifacts" / "patrol_latest.json"
MAX_PATROL_AGE_SECONDS = 45 * 60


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
