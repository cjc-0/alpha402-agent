#!/usr/bin/env python3
"""24/7 background daemon wrapper running `scripts/auto_patrol.py` every 15 minutes.

Fast-loop execution (zero LLM cost): keeps 48h session alive, auto-redeems
PENDING_CLAIM winnings rapidly, and refreshes live prediction market signals.
"""

from __future__ import annotations

import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = PROJECT_ROOT / "artifacts" / "daemon_patrol.log"
INTERVAL_SECONDS = 900  # 15 minutes


def log(msg: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(f"[{ts}] {msg}\n")


def main() -> int:
    log("patrol_daemon started (interval=900s)")
    while True:
        time.sleep(INTERVAL_SECONDS)
        try:
            proc = subprocess.run(
                [sys.executable, str(PROJECT_ROOT / "scripts" / "auto_patrol.py")],
                cwd=str(PROJECT_ROOT),
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            log(f"auto_patrol exit={proc.returncode}")
        except Exception as exc:
            log(f"auto_patrol exception={exc}")


if __name__ == "__main__":
    sys.exit(main())
