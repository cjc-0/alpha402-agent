"""Unit tests for quantitative Predict.fun pricing, fee, and Net EV Gate."""

from __future__ import annotations

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "prediction_scanner"))
import pricing  # noqa: E402


class TestPredictionPricing(unittest.TestCase):
    def test_exact_predict_fun_taker_fee(self) -> None:
        # At p=0.50, bps=200 (2%): fee = 0.02 * 0.50 = 0.01 USDT/share (2.00% effective)
        fee_mid = pricing.calc_taker_fee_per_share(Decimal("0.50"), fee_rate_bps=200)
        self.assertEqual(fee_mid, Decimal("0.0100"))

        # At p=0.978, bps=200 (2%): fee = 0.02 * 0.022 = 0.00044 USDT/share
        fee_tail = pricing.calc_taker_fee_per_share(Decimal("0.978"), fee_rate_bps=200)
        self.assertAlmostEqual(float(fee_tail), 0.00044, places=5)

    def test_ev_gate_rejects_pennies_in_front_of_steamroller(self) -> None:
        # Buying at 0.969 when true win probability is only 0.95 -> negative EV!
        res1 = pricing.evaluate_ev_gate(
            true_prob_lb=Decimal("0.95"),
            exec_price=Decimal("0.969"),
            fee_rate_bps=200,
            is_maker=False,
            order_usd=Decimal("5"),
        )
        self.assertFalse(res1["qualified"])
        self.assertLess(res1["net_ev_roi_pct"], 0)

        # Static maker at 0.955 when true prob is 0.93 -> negative EV!
        res2 = pricing.evaluate_ev_gate(
            true_prob_lb=Decimal("0.93"),
            exec_price=Decimal("0.955"),
            fee_rate_bps=200,
            is_maker=True,
            order_usd=Decimal("3"),
        )
        self.assertFalse(res2["qualified"])
        self.assertLess(res2["net_ev_roi_pct"], 0)

    def test_ev_gate_approves_real_positive_edge_with_maker_rebate(self) -> None:
        res = pricing.evaluate_ev_gate(
            true_prob_lb=Decimal("0.62"),
            exec_price=Decimal("0.56"),
            fee_rate_bps=200,
            is_maker=True,
            rebate_rate=Decimal("0.25"),
            order_usd=Decimal("4"),
        )
        self.assertTrue(res["qualified"])
        self.assertGreater(res["net_ev_roi_pct"], 10.0)
        self.assertGreater(res["quarter_kelly_usd"], 0)
        self.assertLessEqual(res["quarter_kelly_usd"], 5.0)

    def test_parse_vwap_book_multi_level(self) -> None:
        ob = {
            "data": {
                "asks": [
                    {"price": "0.50", "size": "4"},   # $2.00
                    {"price": "0.55", "size": "10"},  # $5.50
                ]
            }
        }
        vwap, depth = pricing.parse_vwap_book(ob, side="asks", target_usd=Decimal("5"))
        # $2 @ 0.50 = 4 shares; $3 @ 0.55 = 5.4545 shares -> $5 / 9.4545 = 0.5288
        self.assertAlmostEqual(float(vwap), 0.5288, places=3)
        self.assertEqual(depth, Decimal("7.5000"))

    def test_bs_binary_prob_monotonicity(self) -> None:
        low_k = pricing.bs_binary_prob_band(spot=60000, strike=55000, iv_annual=0.65, days_remaining=5)
        atm_k = pricing.bs_binary_prob_band(spot=60000, strike=60000, iv_annual=0.65, days_remaining=5)
        high_k = pricing.bs_binary_prob_band(spot=60000, strike=70000, iv_annual=0.65, days_remaining=5)

        for lo, mid, hi in (low_k, atm_k, high_k):
            self.assertLessEqual(lo, mid)
            self.assertLessEqual(mid, hi)
        self.assertGreater(low_k[1], atm_k[1])
        self.assertGreater(atm_k[1], high_k[1])
        self.assertAlmostEqual(atm_k[1], 0.50, delta=0.05)


if __name__ == "__main__":
    unittest.main()
