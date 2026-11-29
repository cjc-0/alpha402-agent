#!/usr/bin/env python3
"""Deterministic Prediction Market Arbitrage Engine for Alpha402.

Implements two mathematically rigorous +EV modules (zero LLM tokens):
1. 2-Leg Bracket Monotonicity Arbitrage (`A ⊂ B`):
   Buy `A_NO` + `B_YES`. Payout is guaranteed >= 1.00 and equals 2.00 when
   outcome lands in `B - A` (free Gamma). Immune to missing-"Other" traps.
2. Small-Bucket MECE Dutch Book (<= 5 legs, fail-closed unless explicitly exhaustive).
3. Verified Cross-Venue Lag Evaluator (Polymarket Leader -> Predict.fun Laggard),
   fail-closed unless `verified=True`, `poly_spread <= 0.02`, `poly_depth >= $500`.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pricing import calc_taker_fee_per_share, d, evaluate_ev_gate, q4


def evaluate_monotonicity_pair(
    *,
    a_no_ask: Decimal,
    a_no_size: Decimal,
    b_yes_ask: Decimal,
    b_yes_size: Decimal,
    fee_rate_bps: int = 200,
    order_usd: Decimal = Decimal("4"),
    gas_usd: Decimal = Decimal("0.006"),
    max_total_cost: Decimal = Decimal("0.985"),
    min_depth_multiplier: Decimal = Decimal("3"),
    days_remaining: Decimal = Decimal("5"),
    max_days: Decimal = Decimal("10"),
) -> dict[str, Any]:
    """Evaluate 2-leg monotonicity arb (A ⊂ B => A_NO + B_YES >= 1 guaranteed, 2 in B\\A)."""
    if a_no_ask <= 0 or a_no_ask >= 1 or b_yes_ask <= 0 or b_yes_ask >= 1:
        return {"qualified": False, "reason": "invalid_price"}
    if days_remaining <= 0 or days_remaining > max_days:
        return {"qualified": False, "reason": "outside_expiry_window"}

    depth_a = a_no_ask * a_no_size
    depth_b = b_yes_ask * b_yes_size
    min_leg_depth = min(depth_a, depth_b)
    req_depth = order_usd * min_depth_multiplier
    if min_leg_depth < req_depth:
        return {
            "qualified": False,
            "reason": "one_leg_fill_risk",
            "min_leg_depth_usd": float(q4(min_leg_depth)),
            "required_depth_usd": float(q4(req_depth)),
        }

    raw_sum = a_no_ask + b_yes_ask
    fee_a = calc_taker_fee_per_share(a_no_ask, fee_rate_bps)
    fee_b = calc_taker_fee_per_share(b_yes_ask, fee_rate_bps)
    shares = order_usd / raw_sum
    gas_per_bundle = gas_usd / shares
    total_cost = raw_sum + fee_a + fee_b + gas_per_bundle

    guaranteed_edge = Decimal("1") - total_cost
    guaranteed_roi = (Decimal("1") / total_cost) - Decimal("1")
    qualified = total_cost <= max_total_cost

    return {
        "qualified": qualified,
        "raw_sum": float(q4(raw_sum)),
        "total_cost": float(q4(total_cost)),
        "guaranteed_edge_pct": float(q4(guaranteed_edge * Decimal("100"))),
        "guaranteed_roi_pct": float(q4(guaranteed_roi * Decimal("100"))),
        "min_leg_depth_usd": float(q4(min_leg_depth)),
        "reason": "ok" if qualified else "insufficient_arb_edge",
    }


def evaluate_mece_dutch_book(
    *,
    legs: list[dict[str, Any]],
    side: str = "YES",
    is_exhaustive: bool = False,
    fee_rate_bps: int = 200,
    order_usd: Decimal = Decimal("5"),
    gas_per_leg_usd: Decimal = Decimal("0.003"),
    max_legs: int = 5,
    min_edge: Decimal = Decimal("0.020"),
    min_depth_multiplier: Decimal = Decimal("3"),
) -> dict[str, Any]:
    """Evaluate <=5-leg mutually exclusive, collectively exhaustive Dutch Book."""
    if not is_exhaustive:
        return {"qualified": False, "reason": "not_explicitly_exhaustive"}
    k = len(legs)
    if k < 2 or k > max_legs:
        return {"qualified": False, "reason": "invalid_leg_count"}

    prices: list[Decimal] = []
    min_leg_depth: Decimal | None = None
    total_cost = Decimal("0")

    for leg in legs:
        p = d(leg["ask_price"])
        s = d(leg["ask_size"])
        if p <= 0 or p >= 1 or s <= 0:
            return {"qualified": False, "reason": "invalid_leg_quote"}
        depth = p * s
        min_leg_depth = depth if min_leg_depth is None else min(min_leg_depth, depth)
        prices.append(p)
        total_cost += p + calc_taker_fee_per_share(p, fee_rate_bps)

    assert min_leg_depth is not None
    req_depth = order_usd * min_depth_multiplier
    if min_leg_depth < req_depth:
        return {
            "qualified": False,
            "reason": "one_leg_fill_risk",
            "min_leg_depth_usd": float(q4(min_leg_depth)),
        }

    guaranteed_payout = Decimal("1") if side.upper() == "YES" else Decimal(k - 1)
    shares = order_usd / sum(prices)
    total_cost += (gas_per_leg_usd * Decimal(k)) / shares
    edge = guaranteed_payout - total_cost
    qualified = edge >= min_edge

    return {
        "qualified": qualified,
        "side": side.upper(),
        "leg_count": k,
        "guaranteed_payout": float(q4(guaranteed_payout)),
        "total_cost": float(q4(total_cost)),
        "net_edge_pct": float(q4((edge / guaranteed_payout) * Decimal("100"))),
        "min_leg_depth_usd": float(q4(min_leg_depth)),
        "reason": "ok" if qualified else "insufficient_dutch_book_edge",
    }


def evaluate_cross_venue_signal(
    *,
    pf_ask: Decimal,
    pf_bid: Decimal | None,
    poly_bid: Decimal,
    poly_ask: Decimal,
    poly_bid_depth_usd: Decimal,
    verified_pair: bool = False,
    resolution_delta_buffer: Decimal = Decimal("0.01"),
    fee_rate_bps: int = 200,
    is_maker: bool = False,
    order_usd: Decimal = Decimal("4"),
    max_poly_spread: Decimal = Decimal("0.02"),
    min_poly_depth_usd: Decimal = Decimal("500"),
) -> dict[str, Any]:
    """Fail-closed evaluator comparing Polymarket leader oracle against Predict.fun laggard."""
    if not verified_pair:
        return {"qualified": False, "reason": "unverified_cross_venue_pair"}
    if poly_ask <= 0 or poly_bid <= 0 or poly_ask < poly_bid:
        return {"qualified": False, "reason": "invalid_poly_book"}
    poly_spread = poly_ask - poly_bid
    if poly_spread > max_poly_spread:
        return {
            "qualified": False,
            "reason": "poly_spread_too_wide",
            "poly_spread": float(q4(poly_spread)),
        }
    if poly_bid_depth_usd < min_poly_depth_usd:
        return {
            "qualified": False,
            "reason": "poly_depth_insufficient",
            "poly_bid_depth_usd": float(q4(poly_bid_depth_usd)),
        }

    true_prob_lb = poly_bid - resolution_delta_buffer
    if true_prob_lb <= 0:
        return {"qualified": False, "reason": "prob_lb_non_positive"}

    exec_price = pf_bid if (is_maker and pf_bid is not None) else pf_ask
    ev = evaluate_ev_gate(
        true_prob_lb=true_prob_lb,
        exec_price=exec_price,
        fee_rate_bps=fee_rate_bps,
        is_maker=is_maker,
        order_usd=order_usd,
        min_abs_edge=Decimal("0.035"),
        min_net_ev_roi=Decimal("0.04"),
    )
    ev["poly_bid"] = float(q4(poly_bid))
    ev["poly_spread"] = float(q4(poly_spread))
    return ev


def evaluate_cross_venue_best_side(
    *,
    pf_ask: Decimal,
    pf_bid: Decimal | None,
    poly_bid: Decimal,
    poly_ask: Decimal,
    poly_bid_depth_usd: Decimal,
    verified_pair: bool = False,
    resolution_delta_buffer: Decimal = Decimal("0.01"),
    fee_rate_bps: int = 200,
    order_usd: Decimal = Decimal("4"),
    max_poly_spread: Decimal = Decimal("0.02"),
    min_poly_depth_usd: Decimal = Decimal("500"),
    maker_tick: Decimal = Decimal("0.005"),
    min_maker_spread: Decimal = Decimal("0.02"),
) -> dict[str, Any]:
    """Evaluate Taker/Maker across both YES and NO sides; return highest-Net-EV action."""
    taker_yes = evaluate_cross_venue_signal(
        pf_ask=pf_ask,
        pf_bid=pf_bid,
        poly_bid=poly_bid,
        poly_ask=poly_ask,
        poly_bid_depth_usd=poly_bid_depth_usd,
        verified_pair=verified_pair,
        resolution_delta_buffer=resolution_delta_buffer,
        fee_rate_bps=fee_rate_bps,
        is_maker=False,
        order_usd=order_usd,
        max_poly_spread=max_poly_spread,
        min_poly_depth_usd=min_poly_depth_usd,
    )
    taker_yes["action_side"] = "YES"
    taker_yes["execution_mode"] = "TAKER"
    if not verified_pair or taker_yes.get("reason") in {
        "invalid_poly_book",
        "poly_spread_too_wide",
        "poly_depth_insufficient",
    }:
        return taker_yes

    candidates: list[dict[str, Any]] = [taker_yes]
    pf_spread = (pf_ask - pf_bid) if pf_bid is not None else Decimal("0")

    # Maker YES: bid slightly above pf_bid (0% maker fee) when book spread is wide
    if pf_bid is not None and pf_spread >= min_maker_spread:
        maker_yes_px = min(pf_bid + maker_tick, pf_ask - Decimal("0.001"))
        if Decimal("0.01") <= maker_yes_px < pf_ask:
            maker_yes = evaluate_cross_venue_signal(
                pf_ask=pf_ask,
                pf_bid=maker_yes_px,
                poly_bid=poly_bid,
                poly_ask=poly_ask,
                poly_bid_depth_usd=poly_bid_depth_usd,
                verified_pair=verified_pair,
                resolution_delta_buffer=resolution_delta_buffer,
                fee_rate_bps=fee_rate_bps,
                is_maker=True,
                order_usd=order_usd,
                max_poly_spread=max_poly_spread,
                min_poly_depth_usd=min_poly_depth_usd,
            )
            maker_yes["action_side"] = "YES"
            maker_yes["execution_mode"] = "MAKER"
            candidates.append(maker_yes)

    # Taker & Maker NO: binary complement (NO_ask = 1 - YES_bid, NO_bid = 1 - YES_ask)
    if pf_bid is not None and Decimal("0") < pf_bid < Decimal("1"):
        pf_no_ask = Decimal("1") - pf_bid
        pf_no_bid = Decimal("1") - pf_ask
        poly_no_bid = Decimal("1") - poly_ask
        poly_no_ask = Decimal("1") - poly_bid
        if poly_no_bid > Decimal("0") and pf_no_ask < Decimal("1"):
            taker_no = evaluate_cross_venue_signal(
                pf_ask=pf_no_ask,
                pf_bid=pf_no_bid,
                poly_bid=poly_no_bid,
                poly_ask=poly_no_ask,
                poly_bid_depth_usd=poly_bid_depth_usd,
                verified_pair=verified_pair,
                resolution_delta_buffer=resolution_delta_buffer,
                fee_rate_bps=fee_rate_bps,
                is_maker=False,
                order_usd=order_usd,
                max_poly_spread=max_poly_spread,
                min_poly_depth_usd=min_poly_depth_usd,
            )
            taker_no["action_side"] = "NO"
            taker_no["execution_mode"] = "TAKER"
            candidates.append(taker_no)

            if pf_spread >= min_maker_spread:
                maker_no_px = min(pf_no_bid + maker_tick, pf_no_ask - Decimal("0.001"))
                if Decimal("0.01") <= maker_no_px < pf_no_ask:
                    maker_no = evaluate_cross_venue_signal(
                        pf_ask=pf_no_ask,
                        pf_bid=maker_no_px,
                        poly_bid=poly_no_bid,
                        poly_ask=poly_no_ask,
                        poly_bid_depth_usd=poly_bid_depth_usd,
                        verified_pair=verified_pair,
                        resolution_delta_buffer=resolution_delta_buffer,
                        fee_rate_bps=fee_rate_bps,
                        is_maker=True,
                        order_usd=order_usd,
                        max_poly_spread=max_poly_spread,
                        min_poly_depth_usd=min_poly_depth_usd,
                    )
                    maker_no["action_side"] = "NO"
                    maker_no["execution_mode"] = "MAKER"
                    candidates.append(maker_no)

    candidates.sort(
        key=lambda c: (
            0 if c.get("qualified") else 1,
            0 if c.get("execution_mode") == "TAKER" else 1,
            -float(c.get("net_ev_roi_pct") or -999),
        )
    )
    return candidates[0]
