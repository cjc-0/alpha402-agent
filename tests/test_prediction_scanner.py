import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "prediction_scanner"))
import scanner  # noqa: E402


class TestPredictionScanner(unittest.TestCase):
    def test_parse_best_ask(self) -> None:
        ob = {
            "success": True,
            "data": {
                "asks": [
                    {"price": "0.96", "size": "50"},
                    {"price": "0.94", "size": "25"},
                    {"price": "0.98", "size": "100"},
                ]
            },
        }
        p, s = scanner.parse_best_ask(ob)
        self.assertEqual(p, Decimal("0.94"))
        self.assertEqual(s, Decimal("25"))

    def test_end_game_discount_pass_and_reject(self) -> None:
        ok = scanner.evaluate_end_game_discount(
            ask_price=Decimal("0.95"),
            ask_size_shares=Decimal("30"),
            days_remaining=Decimal("2"),
        )
        self.assertTrue(ok["qualified"])
        self.assertGreater(ok["net_yield_pct"], 4.0)

        too_far = scanner.evaluate_end_game_discount(
            ask_price=Decimal("0.95"),
            ask_size_shares=Decimal("30"),
            days_remaining=Decimal("14"),
        )
        self.assertFalse(too_far["qualified"])
        self.assertEqual(too_far["reason"], "outside_expiry_window")

        thin = scanner.evaluate_end_game_discount(
            ask_price=Decimal("0.95"),
            ask_size_shares=Decimal("5"),
            days_remaining=Decimal("2"),
        )
        self.assertFalse(thin["qualified"])
        self.assertEqual(thin["reason"], "insufficient_depth")

    def test_fake_ask_and_wide_spread_guard(self) -> None:
        # Mirrors Shenzhen 23C Yes @ 0.95 with empty bids (fake-ask trap)
        no_bid = scanner.evaluate_end_game_discount(
            ask_price=Decimal("0.95"),
            ask_size_shares=Decimal("1000"),
            days_remaining=Decimal("2"),
            best_bid_price=None,
            require_bid=True,
        )
        self.assertFalse(no_bid["qualified"])
        self.assertEqual(no_bid["reason"], "no_bid_fake_ask_trap")

        # Wide spread / low bid trap (e.g. ask 0.97, bid 0.03)
        wide = scanner.evaluate_end_game_discount(
            ask_price=Decimal("0.97"),
            ask_size_shares=Decimal("300"),
            days_remaining=Decimal("2"),
            best_bid_price=Decimal("0.03"),
            require_bid=True,
        )
        self.assertFalse(wide["qualified"])
        self.assertEqual(wide["reason"], "wide_spread_or_low_bid")

        # Tight, real two-sided book passes
        tight = scanner.evaluate_end_game_discount(
            ask_price=Decimal("0.95"),
            ask_size_shares=Decimal("100"),
            days_remaining=Decimal("2"),
            best_bid_price=Decimal("0.92"),
            require_bid=True,
        )
        self.assertTrue(tight["qualified"])
        self.assertAlmostEqual(tight["spread"], 0.03, places=4)

    def test_binary_rebalance_with_one_leg_guard(self) -> None:
        ok = scanner.evaluate_binary_rebalance(
            yes_ask=Decimal("0.47"),
            yes_size=Decimal("50"),
            no_ask=Decimal("0.49"),
            no_size=Decimal("50"),
        )
        self.assertTrue(ok["qualified"])
        self.assertGreater(ok["net_edge_pct"], 3.0)

        one_leg_risk = scanner.evaluate_binary_rebalance(
            yes_ask=Decimal("0.47"),
            yes_size=Decimal("50"),
            no_ask=Decimal("0.49"),
            no_size=Decimal("10"),
        )
        self.assertFalse(one_leg_risk["qualified"])
        self.assertEqual(one_leg_risk["reason"], "one_leg_fill_risk_low_depth")

    def test_extract_binary_rebalance_candidates(self) -> None:
        topics = [
            {
                "marketTopicId": 1001,
                "title": "Arb Event",
                "endDate": 9999999999999,
                "l1Categories": ["crypto"],
                "markets": [
                    {
                        "marketId": 2001,
                        "question": "Will X happen?",
                        "tradingStatus": "OPEN",
                        "liquidity": 5000,
                        "outcomes": [
                            {"name": "Yes", "tokenId": "t1", "price": 0.46},
                            {"name": "No", "tokenId": "t2", "price": 0.50},
                        ],
                    },
                    {
                        "marketId": 2002,
                        "question": "No arb market",
                        "tradingStatus": "OPEN",
                        "liquidity": 5000,
                        "outcomes": [
                            {"name": "Yes", "tokenId": "t3", "price": 0.51},
                            {"name": "No", "tokenId": "t4", "price": 0.50},
                        ],
                    },
                ],
            }
        ]
        pairs = scanner.extract_binary_rebalance_candidates(topics, now_ms=1000)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["marketId"], 2001)
        self.assertAlmostEqual(pairs[0]["indicativeSum"], 0.96, places=4)

    def test_extract_event_radar_candidates(self) -> None:
        now = 1_700_000_000_000
        topics = [
            {
                "marketTopicId": 3001,
                "title": "Macro Rate Decision",
                "endDate": now + 5 * 86400 * 1000,
                "l1Categories": ["economy"],
                "markets": [
                    {
                        "marketId": 4001,
                        "question": "Will Fed hold rates?",
                        "tradingStatus": "OPEN",
                        "liquidity": 25000,
                        "outcomes": [
                            {"name": "Yes", "tokenId": "r1", "price": 0.78},
                            {"name": "No", "tokenId": "r2", "price": 0.22},
                        ],
                    }
                ],
            }
        ]
        radar = scanner.extract_event_radar_candidates(topics, now_ms=now)
        self.assertEqual(len(radar), 1)
        self.assertEqual(radar[0]["outcome"], "Yes")
        self.assertAlmostEqual(radar[0]["indicativePrice"], 0.78, places=4)

    def test_merge_live_signals_preserves_fresh_categories_on_empty_rotation(self) -> None:
        tech_scan = {
            "scanned_at": "2026-11-26T10:00:00Z",
            "category": "tech",
            "topics_scanned": 20,
            "candidates_found": 1,
            "signals": [
                {
                    "tokenId": "tok_google",
                    "question": "Google best AI?",
                    "orderbook_eval": {"qualified": True, "net_yield_pct": 2.36},
                }
            ],
            "rebalance_signals": [],
            "event_radar": [],
        }
        merged1 = scanner.merge_live_signals_payload(None, tech_scan, now_ts=1000.0)
        self.assertEqual(len(merged1["signals"]), 1)

        # Next rotation scans economy and finds 0 signals -> must NOT wipe tech signals!
        empty_econ = {
            "scanned_at": "2026-11-26T10:15:00Z",
            "category": "economy",
            "topics_scanned": 18,
            "candidates_found": 0,
            "signals": [],
            "rebalance_signals": [],
            "event_radar": [],
        }
        merged2 = scanner.merge_live_signals_payload(merged1, empty_econ, now_ts=1900.0)
        self.assertEqual(len(merged2["signals"]), 1)
        self.assertEqual(merged2["signals"][0]["tokenId"], "tok_google")
        self.assertEqual(merged2["categories_cached"], ["economy", "tech"])

        # Expired slice (>6h) gets pruned cleanly
        merged3 = scanner.merge_live_signals_payload(merged2, empty_econ, now_ts=1000.0 + 7 * 3600)
        self.assertEqual(len(merged3["signals"]), 0)

    def test_extract_monotonicity_candidates_and_reject_ranges(self) -> None:
        now = 1_700_000_000_000
        topics = [
            {
                "marketTopicId": 8080166,
                "title": "What price will Bitcoin hit in November?",
                "endDate": now + 4 * 86400 * 1000,
                "feeRateBps": 200,
                "l1Categories": ["crypto"],
                "markets": [
                    {
                        "marketId": 1,
                        "question": "Will Bitcoin reach $100,000 in November?",
                        "tradingStatus": "OPEN",
                        "liquidity": 50000,
                        "outcomes": [
                            {"name": "Yes", "tokenId": "y100", "price": 0.25},
                            {"name": "No", "tokenId": "n100", "price": 0.75},
                        ],
                    },
                    {
                        "marketId": 2,
                        "question": "Will Bitcoin reach $95,000 in November?",
                        "tradingStatus": "OPEN",
                        "liquidity": 50000,
                        "outcomes": [
                            {"name": "Yes", "tokenId": "y95", "price": 0.20},
                            {"name": "No", "tokenId": "n95", "price": 0.80},
                        ],
                    },
                    {
                        "marketId": 3,
                        "question": "Will Bitcoin dip to $30,000 in November?",
                        "tradingStatus": "OPEN",
                        "liquidity": 50000,
                        "outcomes": [
                            {"name": "Yes", "tokenId": "y30", "price": 0.15},
                            {"name": "No", "tokenId": "n30", "price": 0.85},
                        ],
                    },
                    {
                        "marketId": 4,
                        "question": "Will Bitcoin dip to $50,000 in November?",
                        "tradingStatus": "OPEN",
                        "liquidity": 50000,
                        "outcomes": [
                            {"name": "Yes", "tokenId": "y50", "price": 0.10},
                            {"name": "No", "tokenId": "n50", "price": 0.90},
                        ],
                    },
                ],
            },
            {
                "marketTopicId": 9434810,
                "title": "Disjoint Range Buckets Must Never Pair",
                "endDate": now + 3 * 86400 * 1000,
                "l1Categories": ["politics"],
                "markets": [
                    {
                        "marketId": 10,
                        "question": "Will Vox receive between 20% and 22% of the vote?",
                        "tradingStatus": "OPEN",
                        "liquidity": 20000,
                        "outcomes": [
                            {"name": "Yes", "tokenId": "ry1", "price": 0.10},
                            {"name": "No", "tokenId": "rn1", "price": 0.90},
                        ],
                    },
                    {
                        "marketId": 11,
                        "question": "Will Vox receive between 22% and 24% of the vote?",
                        "tradingStatus": "OPEN",
                        "liquidity": 20000,
                        "outcomes": [
                            {"name": "Yes", "tokenId": "ry2", "price": 0.05},
                            {"name": "No", "tokenId": "rn2", "price": 0.95},
                        ],
                    },
                ],
            },
        ]
        pairs = scanner.extract_monotonicity_candidates(topics, now_ms=now)
        self.assertEqual(len(pairs), 2)
        dirs = {p["direction"]: p for p in pairs}
        self.assertIn("upper", dirs)
        self.assertIn("lower", dirs)
        # Upper: $100k ⊂ $95k => A_NO(n100) + B_YES(y95) = 0.75 + 0.20 = 0.95
        self.assertEqual(dirs["upper"]["legA_NO"]["tokenId"], "n100")
        self.assertEqual(dirs["upper"]["legB_YES"]["tokenId"], "y95")
        self.assertAlmostEqual(dirs["upper"]["indicativeSum"], 0.95, places=4)
        # Lower: dip $30k ⊂ dip $50k => A_NO(n30) + B_YES(y50) = 0.85 + 0.10 = 0.95
        self.assertEqual(dirs["lower"]["legA_NO"]["tokenId"], "n30")
        self.assertEqual(dirs["lower"]["legB_YES"]["tokenId"], "y50")
        self.assertAlmostEqual(dirs["lower"]["indicativeSum"], 0.95, places=4)


if __name__ == "__main__":
    unittest.main()
