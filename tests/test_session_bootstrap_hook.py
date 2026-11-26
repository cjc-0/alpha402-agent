import json
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
import session_bootstrap_hook  # noqa: E402


class TestSessionBootstrapHook(unittest.TestCase):
    def test_session_start_hook_contract(self) -> None:
        hook_script = PROJECT_ROOT / "scripts" / "session_bootstrap_hook.py"
        hooks_json = PROJECT_ROOT / ".agents" / "hooks.json"
        self.assertTrue(hooks_json.exists())

        # Validate hooks.json structure
        cfg = json.loads(hooks_json.read_text(encoding="utf-8"))
        self.assertIn("alpha402-session-memory", cfg)
        self.assertIn("SessionStart", cfg["alpha402-session-memory"])

        # Simulate AGY invoking the hook with cwd=.agents and common stdin metadata
        sample_stdin = json.dumps(
            {
                "conversationId": "test-conv",
                "workspacePaths": [str(PROJECT_ROOT)],
                "hookEventName": "SessionStart",
                "cwd": str(PROJECT_ROOT),
            }
        )
        proc = subprocess.run(
            [sys.executable, str(hook_script)],
            cwd=str(PROJECT_ROOT / ".agents"),
            input=sample_stdin,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertIn("injectSteps", out)
        self.assertEqual(len(out["injectSteps"]), 1)
        msg = out["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("50U AI-Leader", msg)
        self.assertIn("未完成 Backlog 作战队列", msg)
        self.assertIn("notify_wechat.py", msg)
        self.assertIn("投委会节奏", msg)

    def test_team_review_triggers_weekly_event_drawdown_and_milestone(self) -> None:
        gov = json.loads((PROJECT_ROOT / "data" / "governance.json").read_text(encoding="utf-8"))

        # Right after 2026-11-26 review, NORMAL state, $50.06 -> no triggers
        t_clean = session_bootstrap_hook.evaluate_team_review_triggers(
            gov,
            equity=50.06,
            hwm=50.06,
            cb_level="NORMAL",
            now=datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(t_clean, [])

        # On 2026-12-03 08:00 UTC -> weekly review triggers
        t_weekly = session_bootstrap_hook.evaluate_team_review_triggers(
            gov,
            equity=55.0,
            hwm=55.0,
            cb_level="NORMAL",
            now=datetime(2026, 12, 3, 8, 5, tzinfo=timezone.utc),
        )
        self.assertTrue(any("周度例行投委会" in x for x in t_weekly))

        # On 2026-12-06 08:00 UTC -> 72h hackathon red-team event triggers
        t_event = session_bootstrap_hook.evaluate_team_review_triggers(
            gov,
            equity=55.0,
            hwm=55.0,
            cb_level="NORMAL",
            now=datetime(2026, 12, 6, 8, 5, tzinfo=timezone.utc),
        )
        self.assertTrue(any("hackathon_72h_final_redteam" in x for x in t_event))

        # YELLOW drawdown -> circuit breaker trigger
        t_cb = session_bootstrap_hook.evaluate_team_review_triggers(
            gov,
            equity=41.5,
            hwm=50.06,
            cb_level="YELLOW",
            now=datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc),
        )
        self.assertTrue(any("风控熔断触发" in x for x in t_cb))

        # Crossing $100 NAV milestone -> milestone trigger
        t_nav = session_bootstrap_hook.evaluate_team_review_triggers(
            gov,
            equity=102.5,
            hwm=102.5,
            cb_level="NORMAL",
            now=datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc),
        )
        self.assertTrue(any("$100 USDT" in x for x in t_nav))


if __name__ == "__main__":
    unittest.main()
