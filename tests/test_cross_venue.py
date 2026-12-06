"""Unit tests for Polymarket <-> Predict.fun cross-venue lag scanner."""

from __future__ import annotations

import sys
import unittest
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src" / "prediction_scanner"))

import cross_venue  # noqa: E402


class TestCrossVenueScanner(unittest.TestCase):
    def test_parse_clob_book_metrics_top3_depth(self) -> None:
        book = {
            "bids": [
                {"price": "0.62", "size": "400"},
                {"price": "0.61", "size": "500"},
                {"price": "0.60", "size": "300"},
                {"price": "0.50", "size": "1000"},
            ],
            "asks": [
                {"price": "0.63", "size": "250"},
                {"price": "0.64", "size": "200"},
            ],
        }
        m = cross_venue.parse_clob_book_metrics(book, max_levels=3)
        self.assertEqual(m["best_bid"], Decimal("0.62"))
        self.assertEqual(m["best_ask"], Decimal("0.63"))
        # 0.62*400 + 0.61*500 + 0.60*300 = 248 + 305 + 180 = 733
        self.assertEqual(m["bid_depth_usd"], Decimal("733.0000"))

    def test_verified_pair_qualifies_and_unverified_fails_closed(self) -> None:
        def fake_fetch(url: str):
            if "gamma-api.polymarket.com" in url:
                return [
                    {
                        "slug": "btc-above-100k-dec",
                        "question": "Will BTC be above $100k in December?",
                        "outcomes": '["Yes", "No"]',
                        "clobTokenIds": '["tok_yes", "tok_no"]',
                        "liquidityNum": 50000,
                        "endDate": "2026-12-31T00:00:00Z",
                    }
                ]
            return {
                "bids": [{"price": "0.68", "size": "1000"}],
                "asks": [{"price": "0.69", "size": "1000"}],
            }

        def fake_pf_book(_market_id: str, _token_id: str):
            return Decimal("0.59"), Decimal("0.60")

        pairs = [
            {
                "id": "verified-btc",
                "poly_slug": "btc-above-100k-dec",
                "predict_market_id": "1001",
                "predict_token_id": "pf_tok_1",
                "outcome": "Yes",
                "verified": True,
                "resolution_delta_buffer": "0.01",
                "fee_rate_bps": 200,
            },
            {
                "id": "unverified-btc",
                "poly_slug": "btc-above-100k-dec",
                "predict_market_id": "1002",
                "predict_token_id": "pf_tok_2",
                "outcome": "Yes",
                "verified": False,
            },
        ]

        res = cross_venue.scan_verified_cross_venue_pairs(
            pairs, fake_pf_book, fetch_json=fake_fetch
        )
        self.assertEqual(len(res), 2)
        by_id = {r["pair_id"]: r for r in res}
        self.assertTrue(by_id["verified-btc"]["cross_venue_eval"]["qualified"])
        self.assertGreater(by_id["verified-btc"]["cross_venue_eval"]["net_ev_roi_pct"], 8.0)
        self.assertFalse(by_id["unverified-btc"]["cross_venue_eval"]["qualified"])
        self.assertEqual(
            by_id["unverified-btc"]["cross_venue_eval"]["reason"],
            "unverified_cross_venue_pair",
        )

    def test_discover_unverified_watchlist_is_never_verified(self) -> None:
        pf_markets = [
            {"marketId": "m1", "question": "Which company has the best AI model end of November?"},
            {"marketId": "m2", "question": "Unrelated local match"},
        ]
        poly_markets = [
            {"slug": "best-ai-model-november", "question": "Which company has best AI model November?", "liquidityNum": 120000},
            {"slug": "other", "question": "Will it rain in Mars?", "liquidityNum": 500},
        ]
        wl = cross_venue.discover_unverified_watchlist(pf_markets, poly_markets, min_jaccard=0.45)
        self.assertEqual(len(wl), 1)
        self.assertFalse(wl[0]["verified"])
        self.assertEqual(wl[0]["poly_slug"], "best-ai-model-november")

    def test_discover_rejects_mismatched_numeric_thresholds(self) -> None:
        pf_markets = [
            {"marketId": "m_4", "question": "Will the average Ornn H200 rental price in January 2027 be above $4.00?"},
            {"marketId": "m_65", "question": "Will the average Ornn H200 rental price in January 2027 be above $6.50?"},
        ]
        poly_markets = [
            {
                "slug": "h200-jan-2027-above-6pt50",
                "question": "Will the average Ornn H200 rental price in January 2027 be above $6.5?",
                "liquidityNum": 20000,
            },
        ]
        wl = cross_venue.discover_unverified_watchlist(pf_markets, poly_markets, min_jaccard=0.45)
        self.assertEqual([item["predict_market_id"] for item in wl], ["m_65"])
        self.assertEqual(wl[0]["similarity"], 1.0)

    def test_scan_prioritizes_short_dated_high_velocity_over_long_lockups(self) -> None:
        from datetime import datetime, timezone

        def fake_fetch(url: str):
            if "gamma-api.polymarket.com" in url:
                if "long-2027" in url:
                    return [
                        {
                            "slug": "long-2027",
                            "question": "Long 2027 election?",
                            "outcomes": '["Yes", "No"]',
                            "clobTokenIds": '["t_long_y", "t_long_n"]',
                            "liquidityNum": 50000,
                            "endDate": "2027-06-01T00:00:00Z",
                        }
                    ]
                return [
                    {
                        "slug": "short-dec",
                        "question": "Short Dec event?",
                        "outcomes": '["Yes", "No"]',
                        "clobTokenIds": '["t_short_y", "t_short_n"]',
                        "liquidityNum": 50000,
                        "endDate": "2026-12-06T00:00:00Z",
                    }
                ]
            return {
                "bids": [{"price": "0.99", "size": "1000"}],
                "asks": [{"price": "0.995", "size": "1000"}],
            }

        def fake_pf_book(market_id: str, _token_id: str):
            if market_id == "m_long":
                return Decimal("0.10"), Decimal("0.20")
            return Decimal("0.88"), Decimal("0.89")

        pairs = [
            {
                "id": "long-lockup",
                "poly_slug": "long-2027",
                "predict_market_id": "m_long",
                "predict_token_id": "pf_long",
                "outcome": "Yes",
                "verified": True,
                "resolution_delta_buffer": "0.015",
            },
            {
                "id": "short-velocity",
                "poly_slug": "short-dec",
                "predict_market_id": "m_short",
                "predict_token_id": "pf_short",
                "outcome": "Yes",
                "verified": True,
                "resolution_delta_buffer": "0.015",
            },
        ]
        ref_now = datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc)
        res = cross_venue.scan_verified_cross_venue_pairs(
            pairs, fake_pf_book, fetch_json=fake_fetch, now=ref_now
        )
        self.assertEqual([r["pair_id"] for r in res], ["short-velocity", "long-lockup"])
        self.assertFalse(res[0]["long_lockup"])
        self.assertTrue(res[1]["long_lockup"])


if __name__ == "__main__":
    unittest.main()
