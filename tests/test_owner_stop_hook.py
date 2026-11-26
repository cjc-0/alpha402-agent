"""Tests for Owner-mode Stop Hook guardrails."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from owner_stop_hook import evaluate_stop


class TestOwnerStopHook(unittest.TestCase):
    def test_allows_stop_when_clean_and_patrol_fresh(self) -> None:
        res = evaluate_stop(
            {"terminationReason": "NO_TOOL_CALL", "continuationActive": False},
            dirty_files=[],
            patrol_age=300.0,
        )
        self.assertEqual(res["decision"], "stop")

    def test_blocks_stop_on_dirty_code_files(self) -> None:
        res = evaluate_stop(
            {"terminationReason": "NO_TOOL_CALL", "continuationActive": False},
            dirty_files=["src/x402_server/server.py"],
            patrol_age=300.0,
        )
        self.assertEqual(res["decision"], "continue")
        self.assertIn("server.py", res["reason"])

    def test_blocks_stop_on_stale_patrol(self) -> None:
        res = evaluate_stop(
            {"terminationReason": "NO_TOOL_CALL", "continuationActive": False},
            dirty_files=[],
            patrol_age=3600.0,
        )
        self.assertEqual(res["decision"], "continue")
        self.assertIn("patrol_daemon", res["reason"])

    def test_prevents_infinite_loop_when_continuation_active(self) -> None:
        res = evaluate_stop(
            {"terminationReason": "NO_TOOL_CALL", "continuationActive": True},
            dirty_files=["src/x402_server/server.py"],
            patrol_age=9999.0,
        )
        self.assertEqual(res["decision"], "stop")

    def test_allows_stop_on_user_cancel(self) -> None:
        res = evaluate_stop(
            {"terminationReason": "USER_CANCELED", "continuationActive": False},
            dirty_files=["src/x402_server/server.py"],
            patrol_age=9999.0,
        )
        self.assertEqual(res["decision"], "stop")

    def test_blocks_stop_on_passive_deferral_phrase(self) -> None:
        res = evaluate_stop(
            {"terminationReason": "NO_TOOL_CALL", "continuationActive": False},
            dirty_files=[],
            patrol_age=300.0,
            last_reply="已定位两个根因。要我现在就按这两点把 Hook 和扫描入口修干净吗？",
        )
        self.assertEqual(res["decision"], "continue")
        self.assertIn("执行纪律", res["reason"])

    def test_allows_legitimate_high_risk_capital_gate_confirmation(self) -> None:
        res = evaluate_stop(
            {"terminationReason": "NO_TOOL_CALL", "continuationActive": False},
            dirty_files=[],
            patrol_age=300.0,
            last_reply="触发高危资金闸门（对外转账 10 USDT 至解析地址 0x1234...），请确认是否执行？",
        )
        self.assertEqual(res["decision"], "stop")


if __name__ == "__main__":
    unittest.main()
