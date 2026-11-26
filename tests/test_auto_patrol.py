import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import auto_patrol  # noqa: E402


class TestAutoPatrol(unittest.TestCase):
    def test_alert_cooldown_prevents_spam(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state = Path(tmpdir) / "notify_state.json"
            # First alert sends
            self.assertTrue(auto_patrol.should_send_alert("k1", now_ts=1000.0, state_path=state, cooldown_seconds=3600))
            # Duplicate within 1 hour is suppressed
            self.assertFalse(auto_patrol.should_send_alert("k1", now_ts=2000.0, state_path=state, cooldown_seconds=3600))
            # After cooldown passes, alert sends again
            self.assertTrue(auto_patrol.should_send_alert("k1", now_ts=5000.0, state_path=state, cooldown_seconds=3600))

    def test_category_rotation_covers_all_eight(self) -> None:
        seen = {auto_patrol.pick_scan_category(now_ts=i * 900.0) for i in range(8)}
        self.assertEqual(
            seen,
            {"sports", "esports", "tech", "economy", "politics", "crypto", "finance", "culture"},
        )


if __name__ == "__main__":
    unittest.main()
