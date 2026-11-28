"""Tests for Delphi × Gensyn Evidence Mining grounder, KL gate, and client."""

import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from delphi_miner.client import DelphiClient, EvidenceStateStore, make_idempotency_key  # noqa: E402
from delphi_miner.grounder import extract_visible_text, fetch_and_ground_url, verify_verbatim_quote  # noqa: E402
from delphi_miner.kl_gate import binary_kl_divergence, evaluate_evidence_candidate  # noqa: E402


class TestDelphiMiner(unittest.TestCase):
    def test_verbatim_quote_grounding_and_html_strip(self) -> None:
        html = (
            "<html><head><script>var secret='ignore me';</script></head>"
            "<body><p>Federal Reserve held rates steady at 4.25% in November 2026.</p></body></html>"
        )
        res = fetch_and_ground_url(
            "https://www.federalreserve.gov/newsevents/pressreleases.htm",
            "Federal Reserve held rates steady at 4.25% in November 2026.",
            fetcher=lambda _u: html,
        )
        self.assertTrue(res["verified"])
        self.assertNotIn("secret", extract_visible_text(html))

        bad = verify_verbatim_quote("Rates were cut by 100 bps yesterday.", extract_visible_text(html))
        self.assertFalse(bad["verified"])
        self.assertEqual(bad["reason"], "quote_not_found_verbatim")

    def test_kl_gate_enforces_direction_and_min_nats(self) -> None:
        self.assertGreater(binary_kl_divergence(0.75, 0.60), 0.04)
        ok = evaluate_evidence_candidate(
            market_prob=0.60,
            estimated_prob=0.75,
            side="YES",
            quote_verified=True,
        )
        self.assertTrue(ok["qualified"])

        low_kl = evaluate_evidence_candidate(
            market_prob=0.60,
            estimated_prob=0.602,
            side="YES",
            quote_verified=True,
        )
        self.assertFalse(low_kl["qualified"])
        self.assertEqual(low_kl["reason"], "insufficient_kl_information_gain")

        wrong_dir = evaluate_evidence_candidate(
            market_prob=0.60,
            estimated_prob=0.40,
            side="YES",
            quote_verified=True,
        )
        self.assertFalse(wrong_dir["qualified"])
        self.assertEqual(wrong_dir["reason"], "side_does_not_raise_yes_prob")

    def test_client_idempotency_and_opposing_side_guard(self) -> None:
        calls = []

        def fake_http(method, url, headers, body):
            calls.append((method, url, headers, body))
            return {"status": "accepted", "payoutUsdc": 0.5}

        with tempfile.TemporaryDirectory() as tmp:
            store = EvidenceStateStore(Path(tmp) / "state.json", max_per_market=2)
            client = DelphiClient("test-key", http_fn=fake_http)

            r1 = client.submit_evidence(
                market_id="0xabc",
                side="YES",
                note="Official FOMC statement confirms hold.",
                link="https://www.federalreserve.gov/test",
                quote="Federal Reserve held rates steady at 4.25% in November 2026.",
                store=store,
            )
            self.assertTrue(r1["submitted"])
            self.assertEqual(len(calls), 1)
            self.assertIn("Idempotency-Key", calls[0][2])

            # Duplicate submission blocked locally without extra HTTP call
            r2 = client.submit_evidence(
                market_id="0xabc",
                side="YES",
                note="Official FOMC statement confirms hold.",
                link="https://www.federalreserve.gov/test",
                quote="Federal Reserve held rates steady at 4.25% in November 2026.",
                store=store,
            )
            self.assertFalse(r2["submitted"])
            self.assertEqual(r2["reason"], "duplicate_idempotency_key")

            # Opposing side blocked to avoid self-cancellation
            r3 = client.submit_evidence(
                market_id="0xabc",
                side="NO",
                note="Counter note",
                link="https://www.federalreserve.gov/other",
                quote="Another verbatim quote of sufficient length.",
                store=store,
            )
            self.assertFalse(r3["submitted"])
            self.assertEqual(r3["reason"], "opposing_side_self_cancellation_blocked")
            self.assertEqual(len(make_idempotency_key("0xabc", "YES", "https://a", "q")), 32)


if __name__ == "__main__":
    unittest.main()
