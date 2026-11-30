"""Tests for PreToolUse WeChat approval notification hook."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from approval_notify_hook import handle_pre_tool_use


class TestApprovalNotifyHook(unittest.TestCase):
    def test_sandboxed_command_does_not_notify(self) -> None:
        calls: list[dict] = []

        def fake_notifier(**kwargs):
            calls.append(kwargs)
            return {"success": True}

        with tempfile.TemporaryDirectory() as tmp:
            res = handle_pre_tool_use(
                {
                    "toolCall": {
                        "name": "run_command",
                        "args": {
                            "CommandLine": "ls -la",
                            "BypassSandbox": False,
                            "toolSummary": "List files",
                        },
                    }
                },
                now=1000.0,
                state_path=Path(tmp) / "state.json",
                notifier=fake_notifier,
            )
            self.assertEqual(res, {"decision": "ask"})
            self.assertEqual(len(calls), 0)

    def test_unsandboxed_command_notifies_with_cooldown(self) -> None:
        calls: list[dict] = []

        def fake_notifier(**kwargs):
            calls.append(kwargs)
            return {"success": True}

        payload = {
            "toolCall": {
                "name": "run_command",
                "args": {
                    "CommandLine": "baw prediction trade buy --market-id 123",
                    "BypassSandbox": True,
                    "toolSummary": "Place prediction trade",
                },
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            res1 = handle_pre_tool_use(payload, now=1000.0, state_path=state_path, notifier=fake_notifier)
            res2 = handle_pre_tool_use(payload, now=1020.0, state_path=state_path, notifier=fake_notifier)
            # Different command within 180s global cooldown must also be suppressed (no burst spam)
            other_payload = {
                "toolCall": {
                    "name": "run_command",
                    "args": {
                        "CommandLine": "python3 scripts/scan_all.py",
                        "BypassSandbox": True,
                        "toolSummary": "Scan all markets",
                    },
                }
            }
            res_burst = handle_pre_tool_use(
                other_payload, now=1050.0, state_path=state_path, notifier=fake_notifier
            )
            # After 180s global cooldown expires, notification resumes
            res3 = handle_pre_tool_use(payload, now=1200.0, state_path=state_path, notifier=fake_notifier)
            self.assertEqual(res1, {"decision": "ask"})
            self.assertEqual(res2, {"decision": "ask"})
            self.assertEqual(res_burst, {"decision": "ask"})
            self.assertEqual(res3, {"decision": "ask"})
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0]["level"], "ACTION_REQUIRED")
            self.assertIn("Place prediction trade", calls[0]["message"])

    def test_silent_prefix_skips_notify_unless_compound(self) -> None:
        calls: list[dict] = []

        def fake_notifier(**kwargs):
            calls.append(kwargs)
            return {"success": True}

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            res_silent = handle_pre_tool_use(
                {
                    "toolCall": {
                        "name": "run_command",
                        "args": {
                            "CommandLine": "baw wallet status --json",
                            "BypassSandbox": True,
                            "toolSummary": "Wallet status check",
                        },
                    }
                },
                now=1000.0,
                state_path=state_path,
                notifier=fake_notifier,
            )
            res_compound = handle_pre_tool_use(
                {
                    "toolCall": {
                        "name": "run_command",
                        "args": {
                            "CommandLine": "baw wallet status --json && echo extra",
                            "BypassSandbox": True,
                            "toolSummary": "Compound wallet check",
                        },
                    }
                },
                now=1005.0,
                state_path=state_path,
                notifier=fake_notifier,
            )
            self.assertEqual(res_silent, {"decision": "ask"})
            self.assertEqual(res_compound, {"decision": "ask"})
            self.assertEqual(len(calls), 1)
            self.assertIn("Compound wallet check", calls[0]["message"])


if __name__ == "__main__":
    unittest.main()
