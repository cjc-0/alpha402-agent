"""Tests for Delphi × Gensyn Evidence Mining grounder, KL gate, and client."""

import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from delphi_miner.cli import summarize_competition_markets  # noqa: E402
from delphi_miner.client import DelphiClient, EvidenceStateStore, make_idempotency_key  # noqa: E402
from delphi_miner.grounder import extract_matching_excerpts, extract_visible_text, fetch_and_ground_url, verify_verbatim_quote  # noqa: E402
from delphi_miner.kl_gate import binary_kl_divergence, evaluate_evidence_candidate  # noqa: E402
from delphi_miner.queue import drain_ready_queue, enqueue_candidate, summarize_queue  # noqa: E402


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

    def test_competition_multipart_submission(self) -> None:
        calls = []

        def fake_http(method, url, headers, body):
            calls.append((method, url, headers, body))
            return {"id": "sub_123", "status": "queued"}

        with tempfile.TemporaryDirectory() as tmp:
            store = EvidenceStateStore(Path(tmp) / "state.json", max_per_market=3)
            client = DelphiClient("test-key", http_fn=fake_http)
            res = client.submit_competition_evidence(
                market_address="0xecace7b63b2e044dd339e7512cf4360713a8e156",
                side="NO",
                note="Swiss CPI projection below 1.6%.",
                links=["https://www.bfs.admin.ch/bfs/en/home.html"],
                quote="Consumer price index in October 2026 remained stable.",
                store=store,
            )
            self.assertTrue(res["submitted"])
            self.assertEqual(calls[0][0], "POST")
            self.assertEqual(calls[0][1], "https://delphi.fyi/v1/submissions")
            self.assertIn("multipart/form-data; boundary=", calls[0][2]["Content-Type"])
            self.assertEqual(calls[0][2]["X-Agent-Id"], "windleaf.ai")
            self.assertIsInstance(calls[0][3], bytes)
            self.assertIn(b'name="marketAddress"', calls[0][3])
            self.assertIn(b'name="links[]"', calls[0][3])

    def test_extract_matching_excerpts_and_summary_filter(self) -> None:
        html = "<html><body><p>Headline CPI rose to 3.96% in November 2026.</p></body></html>"
        out = extract_matching_excerpts(
            "https://example.com/cpi",
            query="3.96%",
            fetcher=lambda _u: html,
        )
        self.assertTrue(out["ok"])
        self.assertEqual(out["match_count"], 1)
        self.assertIn("3.96%", out["excerpts"][0])

        mkts = [
            {
                "address": "0xAAA",
                "evidenceCutoffAt": "2026-12-03T00:00:00Z",
                "odds": {"yes": 0.4},
                "potsRemaining": {"judgement": "15000000"},
                "question": "M2",
            },
            {
                "address": "0xBBB",
                "evidenceCutoffAt": "2026-12-01T00:00:00Z",
                "odds": {"yes": 0.6},
                "potsRemaining": {"judgement": "20000000"},
                "question": "M1",
            },
        ]
        summary = summarize_competition_markets(
            mkts,
            touched_markets={"0xbbb"},
            unsubmitted_only=True,
            limit=10,
        )
        self.assertEqual(len(summary), 1)
        self.assertEqual(summary[0]["address"], "0xAAA")
        self.assertEqual(summary[0]["judgement_pot_usdc"], 15.0)

    def test_ready_queue_enqueue_and_drain(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            q_path = Path(tmpdir) / "queue.json"
            s_path = Path(tmpdir) / "state.json"
            quote = "Primary source confirms 7,271,683 articles as of Dec 1."

            r1 = enqueue_candidate(
                market_address="0xLIVE",
                side="YES",
                url="https://example.com/wiki",
                quote=quote,
                note="Wiki pace",
                estimated_prob=0.80,
                cutoff="2026-12-10T00:00:00Z",
                queue_path=q_path,
            )
            self.assertTrue(r1["added"])
            # Duplicate rejected
            r1_dup = enqueue_candidate(
                market_address="0xLIVE",
                side="YES",
                url="https://example.com/wiki",
                quote=quote,
                note="dup",
                estimated_prob=0.80,
                queue_path=q_path,
            )
            self.assertFalse(r1_dup["added"])

            # Drifted market (live_yes > estimated_prob)
            enqueue_candidate(
                market_address="0xDRIFT",
                side="YES",
                url="https://example.com/wiki",
                quote=quote,
                note="Drifted odds",
                estimated_prob=0.60,
                cutoff="2026-12-09T00:00:00Z",
                queue_path=q_path,
            )
            # Closed market
            enqueue_candidate(
                market_address="0xCLOSED",
                side="YES",
                url="https://example.com/wiki",
                quote=quote,
                note="Closed",
                estimated_prob=0.80,
                cutoff="2026-12-08T00:00:00Z",
                queue_path=q_path,
            )

            submitted_calls = []

            def fake_http(method: str, url: str, _hdrs, _body):
                if url.endswith("/limits"):
                    return {
                        "submitsLeftThisHour": 5,
                        "standing": {"strikes": {"inWindow": 0}, "restrictedReasons": []},
                    }
                if "markets.json" in url:
                    return [
                        {"address": "0xLIVE", "status": "open", "evidenceOpen": True, "odds": {"yes": 0.50}},
                        {"address": "0xDRIFT", "status": "open", "evidenceOpen": True, "odds": {"yes": 0.70}},
                    ]
                if url.endswith("/submissions"):
                    submitted_calls.append((method, url))
                    return {"id": "sub-999", "status": "queued"}
                raise AssertionError(f"Unexpected URL: {url}")

            cli = DelphiClient(api_key="test-key", http_fn=fake_http)
            st = EvidenceStateStore(path=s_path)
            res = drain_ready_queue(
                client=cli,
                store=st,
                queue_path=q_path,
                grounder_fn=lambda _u, _q: {"verified": True, "reason": "exact_verbatim_match"},
            )
            self.assertEqual(res["status"], "ok")
            self.assertEqual(len(res["submitted"]), 1)
            self.assertEqual(res["submitted"][0]["market_address"], "0xLIVE")
            self.assertEqual(res["submits_left_after"], 4)
            self.assertEqual(len(res["skipped"]), 2)
            self.assertEqual(summarize_queue(q_path)["pending_count"], 0)
            self.assertEqual(len(submitted_calls), 1)


if __name__ == "__main__":
    unittest.main()
