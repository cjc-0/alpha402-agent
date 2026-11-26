#!/usr/bin/env python3
"""Quantitative pricing, fee, and Net EV gate module for Predict.fun (BSC).

Addresses core prediction-market quant risks:
1. Exact Predict.fun symmetric Taker fee: fee_per_share = r * min(p, 1 - p),
   plus Maker 0% fee & optional fee rebate (e.g. 25%-30% on eligible markets).
2. Explicit objective probability lower-bound (`true_prob_lb`) Net EV Gate
   (eliminates the "pennies in front of a steamroller" 100%-win-rate illusion).
3. Multi-level orderbook VWAP execution estimator for target USD size.
4. Fat-tail (Student-t, df=5) Black-Scholes binary option probability band
   for crypto price-threshold markets.
"""

from __future__ import annotations

import math
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def d(val: Any) -> Decimal:
    return Decimal(str(val))


def q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def calc_taker_fee_per_share(price: Decimal, fee_rate_bps: int = 200) -> Decimal:
    """Predict.fun exact symmetric taker fee per share: r * min(p, 1 - p)."""
    if price <= 0 or price >= 1 or fee_rate_bps <= 0:
        return Decimal("0")
    rate = Decimal(fee_rate_bps) / Decimal("10000")
    return rate * min(price, Decimal("1") - price)


def calc_maker_rebate_per_share(
    price: Decimal,
    fee_rate_bps: int = 200,
    rebate_rate: Decimal = Decimal("0.25"),
) -> Decimal:
    """Estimated maker fee rebate per filled share on rebate-eligible markets."""
    if rebate_rate <= 0:
        return Decimal("0")
    return calc_taker_fee_per_share(price, fee_rate_bps) * rebate_rate


def parse_vwap_book(
    order_book: dict[str, Any],
    *,
    side: str = "asks",
    target_usd: Decimal = Decimal("5"),
) -> tuple[Decimal | None, Decimal]:
    """Compute volume-weighted average price & fillable USD depth up to `target_usd`."""
    data = order_book.get("data") or order_book
    levels_raw = data.get(side) or []
    levels: list[tuple[Decimal, Decimal]] = []

    for lvl in levels_raw:
        if isinstance(lvl, dict):
            rp = lvl.get("price") or lvl.get("p")
            rs = lvl.get("size") or lvl.get("qty") or lvl.get("amount") or lvl.get("s") or "0"
        elif isinstance(lvl, (list, tuple)) and len(lvl) >= 2:
            rp, rs = lvl[0], lvl[1]
        else:
            continue
        if rp is None:
            continue
        p, s = d(rp), d(rs)
        if p > 0 and s > 0:
            levels.append((p, s))

    if not levels:
        return None, Decimal("0")

    # Asks ascending (cheapest first); bids descending (highest first)
    levels.sort(key=lambda x: x[0], reverse=(side == "bids"))

    spent_usd = Decimal("0")
    total_shares = Decimal("0")
    total_available_usd = Decimal("0")

    for p, s in levels:
        lvl_usd = p * s
        total_available_usd += lvl_usd
        if spent_usd >= target_usd:
            continue
        need_usd = target_usd - spent_usd
        take_usd = min(need_usd, lvl_usd)
        take_shares = take_usd / p
        spent_usd += take_usd
        total_shares += take_shares

    if total_shares <= 0:
        return None, Decimal("0")

    vwap = spent_usd / total_shares
    return q4(vwap), q4(total_available_usd)


def evaluate_ev_gate(
    *,
    true_prob_lb: Decimal,
    exec_price: Decimal,
    fee_rate_bps: int = 200,
    is_maker: bool = False,
    order_usd: Decimal = Decimal("3"),
    gas_usd: Decimal = Decimal("0.003"),
    rebate_rate: Decimal = Decimal("0"),
    min_abs_edge: Decimal = Decimal("0.025"),
    min_net_ev_roi: Decimal = Decimal("0.03"),
    nav_usd: Decimal = Decimal("50"),
    pool_max_usd: Decimal = Decimal("5"),
) -> dict[str, Any]:
    """Strict Net EV Gate requiring an explicit objective probability lower bound `true_prob_lb`."""
    if exec_price <= 0 or exec_price >= 1 or true_prob_lb <= 0 or true_prob_lb >= 1:
        return {"qualified": False, "reason": "invalid_price_or_prob"}
    if order_usd <= 0:
        return {"qualified": False, "reason": "invalid_order_usd"}

    shares = order_usd / exec_price
    gas_per_share = gas_usd / shares
    if is_maker:
        fee_per_share = Decimal("0")
        rebate_per_share = calc_maker_rebate_per_share(exec_price, fee_rate_bps, rebate_rate)
    else:
        fee_per_share = calc_taker_fee_per_share(exec_price, fee_rate_bps)
        rebate_per_share = Decimal("0")

    effective_cost = exec_price + fee_per_share + gas_per_share - rebate_per_share
    if effective_cost <= 0 or effective_cost >= 1:
        return {"qualified": False, "reason": "effective_cost_out_of_bounds"}

    abs_edge = true_prob_lb - effective_cost
    net_ev_roi = (true_prob_lb / effective_cost) - Decimal("1")
    net_ev_usd = order_usd * net_ev_roi

    # Quarter-Kelly sizing bounded by pool cap
    if abs_edge > 0:
        full_kelly = abs_edge / (Decimal("1") - effective_cost)
        q_kelly_usd = min(pool_max_usd, max(Decimal("0"), nav_usd * full_kelly * Decimal("0.25")))
    else:
        q_kelly_usd = Decimal("0")

    qualified = abs_edge >= min_abs_edge and net_ev_roi >= min_net_ev_roi
    return {
        "qualified": qualified,
        "exec_price": float(q4(exec_price)),
        "effective_cost": float(q4(effective_cost)),
        "breakeven_prob": float(q4(effective_cost)),
        "true_prob_lb": float(q4(true_prob_lb)),
        "abs_edge": float(q4(abs_edge)),
        "net_ev_roi_pct": float(q4(net_ev_roi * Decimal("100"))),
        "net_ev_usd": float(q4(net_ev_usd)),
        "quarter_kelly_usd": float(q4(q_kelly_usd)),
        "is_maker": is_maker,
        "reason": "ok" if qualified else "insufficient_net_ev",
    }


def _student_t_cdf(x: float, df: int = 5) -> float:
    """Closed-form Student-t CDF for odd df=5 (zero third-party dependencies)."""
    if df != 5:
        # Normal fallback if another df is passed
        return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))
    # Exact analytical CDF for Student-t with df=5:
    # F(x) = 1/2 + (1/pi) * [arctan(x/sqrt(5)) + (x/sqrt(5)) / (1 + x^2/5) * (1 + 2 / (3 * (1 + x^2/5)))]
    t = x / math.sqrt(5.0)
    u = 1.0 + t * t
    val = 0.5 + (1.0 / math.pi) * (math.atan(t) + (t / u) * (1.0 + 2.0 / (3.0 * u)))
    return max(0.0001, min(0.9999, val))


def bs_binary_prob_band(
    *,
    spot: float,
    strike: float,
    iv_annual: float,
    days_remaining: float,
    vol_band_pct: float = 0.15,
    df: int = 5,
) -> tuple[float, float, float]:
    """Return conservative fat-tail probability band (q_low, q_mid, q_high) for P(S_T > strike)."""
    if spot <= 0 or strike <= 0 or iv_annual <= 0 or days_remaining <= 0:
        raise ValueError("spot, strike, iv_annual, and days_remaining must be positive")

    t_years = days_remaining / 365.0
    probs: list[float] = []
    for mult in (1.0 - vol_band_pct, 1.0, 1.0 + vol_band_pct):
        sigma = iv_annual * mult
        denom = sigma * math.sqrt(t_years)
        d2 = (math.log(spot / strike) - 0.5 * sigma * sigma * t_years) / denom
        probs.append(_student_t_cdf(d2, df=df))

    q_mid = probs[1]
    q_low = min(probs)
    q_high = max(probs)
    return round(q_low, 4), round(q_mid, 4), round(q_high, 4)
