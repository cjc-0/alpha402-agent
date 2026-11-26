import json
import subprocess
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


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


if __name__ == "__main__":
    unittest.main()
