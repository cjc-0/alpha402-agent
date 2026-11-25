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


if __name__ == "__main__":
    unittest.main()
