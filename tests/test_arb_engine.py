"""Unit tests for monotonicity arbitrage, MECE Dutch Book, and cross-venue lag engine."""

from __future__ import annotations

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "prediction_scanner"))
import arb_engine  # noqa: E402


class TestArbEngine(unittest.TestCase):
    def test_monotonicity_arb_passes_and_guards_one_leg_depth(self) -> None:
        # A = {BTC > 105k}, B = {BTC > 100k}: A ⊂ B -> A_NO @ 0.70 + B_YES @ 0.25 = 0.95
        ok = arb_engine.evaluate_monotonicity_pair(
            a_no_ask=Decimal("0.70"),
            a_no_size=Decimal("100"),
            b_yes_ask=Decimal("0.25"),
            b_yes_size=Decimal("100"),
            fee_rate_bps=200,
            order_usd=Decimal("4"),
        )
        self.assertTrue(ok["qualified"])
        self.assertGreater(ok["guaranteed_edge_pct"], 3.0)

        # Thin leg depth (< 3x order_usd = $12) must be rejected
        thin = arb_engine.evaluate_monotonicity_pair(
            a_no_ask=Decimal("0.70"),
            a_no_size=Decimal("100"),
            b_yes_ask=Decimal("0.25"),
            b_yes_size=Decimal("20"),  # $5.00 < $12.00
            fee_rate_bps=200,
            order_usd=Decimal("4"),
        )
        self.assertFalse(thin["qualified"])
        self.assertEqual(thin["reason"], "one_leg_fill_risk")

    def test_mece_dutch_book_fail_closed_when_not_exhaustive(self) -> None:
        legs = [
            {"ask_price": "0.30", "ask_size": "200"},
            {"ask_price": "0.30", "ask_size": "200"},
            {"ask_price": "0.32", "ask_size": "200"},
        ]
        rejected = arb_engine.evaluate_mece_dutch_book(legs=legs, side="YES", is_exhaustive=False)
        self.assertFalse(rejected["qualified"])
        self.assertEqual(rejected["reason"], "not_explicitly_exhaustive")

        approved = arb_engine.evaluate_mece_dutch_book(legs=legs, side="YES", is_exhaustive=True)
        self.assertTrue(approved["qualified"])
        self.assertGreater(approved["net_edge_pct"], 5.0)

    def test_cross_venue_fail_closed_on_unverified_or_wide_poly_spread(self) -> None:
        unverified = arb_engine.evaluate_cross_venue_signal(
            pf_ask=Decimal("0.55"),
            pf_bid=Decimal("0.52"),
            poly_bid=Decimal("0.64"),
            poly_ask=Decimal("0.65"),
            poly_bid_depth_usd=Decimal("1200"),
            verified_pair=False,
        )
        self.assertFalse(unverified["qualified"])
        self.assertEqual(unverified["reason"], "unverified_cross_venue_pair")

        wide = arb_engine.evaluate_cross_venue_signal(
            pf_ask=Decimal("0.55"),
            pf_bid=Decimal("0.52"),
            poly_bid=Decimal("0.62"),
            poly_ask=Decimal("0.67"),
            poly_bid_depth_usd=Decimal("1200"),
            verified_pair=True,
        )
        self.assertFalse(wide["qualified"])
        self.assertEqual(wide["reason"], "poly_spread_too_wide")

        valid = arb_engine.evaluate_cross_venue_signal(
            pf_ask=Decimal("0.55"),
            pf_bid=Decimal("0.52"),
            poly_bid=Decimal("0.64"),
            poly_ask=Decimal("0.65"),
            poly_bid_depth_usd=Decimal("1200"),
            verified_pair=True,
        )
        self.assertTrue(valid["qualified"])
        self.assertGreater(valid["net_ev_roi_pct"], 10.0)


if __name__ == "__main__":
    unittest.main()
