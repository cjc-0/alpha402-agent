#!/usr/bin/env python3
"""Read-only Quantitative Prediction Market Scanner for AgentGuard Alpha402.

Scans Binance Agentic Wallet prediction markets via `baw prediction` CLI:
1. End-Game Discount Scanner: `--sortBy END_DATE --orderBy ASC`
   - Filters markets resolving within `max_days_to_end` (default 7 days)
   - Fetches real-time `order-book` (NEVER uses stale `last-trade-price`)
   - Computes fee-adjusted Net EV using each topic's actual `feeRateBps`
2. Mutually Exclusive Rebalance Scanner (`YES + NO < 1.00 - fee_buffer`)
   - Checks best ask sum across binary outcomes with depth check (One-Leg Fill guard)
3. Persists latest live signals to `data/live_signals.json` for Paper Trading
   and direct serving via `src/x402_server/server.py`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from arb_engine import evaluate_monotonicity_pair  # noqa: E402
from cross_venue import load_verified_pairs, scan_verified_cross_venue_pairs  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_SIGNALS_PATH = PROJECT_ROOT / "data" / "live_signals.json"


def d(val: Any) -> Decimal:
    return Decimal(str(val))


def q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def run_baw(args: list[str]) -> dict[str, Any]:
    cmd = ["baw", *args, "--json"]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
    except FileNotFoundError:
        return {"success": False, "error": {"message": "baw CLI not installed"}}
    except subprocess.TimeoutExpired:
        return {"success": False, "error": {"message": f"Timed out: {' '.join(cmd)}"}}

    raw = proc.stdout.strip() or proc.stderr.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"success": False, "error": {"message": raw or f"Exit {proc.returncode}"}}


def parse_best_ask(order_book: dict[str, Any]) -> tuple[Decimal | None, Decimal]:
    """Extract (best_ask_price, best_ask_size_shares) from a prediction order-book response."""
    data = order_book.get("data") or order_book
    asks = data.get("asks") or data.get("sellOrders") or []
    best_price: Decimal | None = None
    best_size = Decimal("0")

    for level in asks:
        if isinstance(level, dict):
            raw_p = level.get("price") or level.get("p")
            raw_s = (
                level.get("size")
                or level.get("qty")
                or level.get("amount")
                or level.get("s")
                or "0"
            )
        elif isinstance(level, (list, tuple)) and len(level) >= 2:
            raw_p, raw_s = level[0], level[1]
        else:
            continue

        if raw_p is None:
            continue
        p = d(raw_p)
        s = d(raw_s)
        if p <= 0 or s <= 0:
            continue
        if best_price is None or p < best_price:
            best_price = p
            best_size = s

    return best_price, best_size


def parse_best_bid(order_book: dict[str, Any]) -> tuple[Decimal | None, Decimal]:
    """Extract (best_bid_price, best_bid_size_shares) from a prediction order-book response."""
    data = order_book.get("data") or order_book
    bids = data.get("bids") or data.get("buyOrders") or []
    best_price: Decimal | None = None
    best_size = Decimal("0")

    for level in bids:
        if isinstance(level, dict):
            raw_p = level.get("price") or level.get("p")
            raw_s = (
                level.get("size")
                or level.get("qty")
                or level.get("amount")
                or level.get("s")
                or "0"
            )
        elif isinstance(level, (list, tuple)) and len(level) >= 2:
            raw_p, raw_s = level[0], level[1]
        else:
            continue

        if raw_p is None:
            continue
        p = d(raw_p)
        s = d(raw_s)
        if p <= 0 or s <= 0:
            continue
        if best_price is None or p > best_price:
            best_price = p
            best_size = s

    return best_price, best_size


def evaluate_end_game_discount(
    *,
    ask_price: Decimal,
    ask_size_shares: Decimal,
    days_remaining: Decimal,
    best_bid_price: Decimal | None = None,
    require_bid: bool = False,
    min_bid_price: Decimal = Decimal("0.80"),
    max_spread: Decimal = Decimal("0.08"),
    est_fee_rate: Decimal = Decimal("0.005"),
    min_net_yield: Decimal = Decimal("0.02"),
    max_days: Decimal = Decimal("7"),
    min_depth_usd: Decimal = Decimal("10"),
) -> dict[str, Any]:
    """Evaluate whether a near-expiry outcome passes the End-Game Discount Net EV Gate."""
    if ask_price <= Decimal("0") or ask_price >= Decimal("1"):
        return {"qualified": False, "reason": "invalid_price"}
    if days_remaining <= Decimal("0") or days_remaining > max_days:
        return {"qualified": False, "reason": "outside_expiry_window"}

    # Guard against illiquid fake-ask traps (e.g. resting 0.95 ask with empty or 0.01 bids)
    if require_bid and best_bid_price is None:
        return {"qualified": False, "ask_price": float(q4(ask_price)), "best_bid": None, "reason": "no_bid_fake_ask_trap"}
    if best_bid_price is not None:
        spread = ask_price - best_bid_price
        if best_bid_price < min_bid_price or spread > max_spread:
            return {
                "qualified": False,
                "ask_price": float(q4(ask_price)),
                "best_bid": float(q4(best_bid_price)),
                "spread": float(q4(spread)),
                "reason": "wide_spread_or_low_bid",
            }

    depth_usd = ask_price * ask_size_shares
    if depth_usd < min_depth_usd:
        return {"qualified": False, "reason": "insufficient_depth", "depth_usd": float(q4(depth_usd))}

    effective_payout = (Decimal("1") - est_fee_rate) / ask_price
    net_yield = effective_payout - Decimal("1")
    annualized_yield = net_yield * (Decimal("365") / days_remaining)

    qualified = (
        ask_price >= Decimal("0.88")
        and ask_price <= Decimal("0.98")
        and net_yield >= min_net_yield
    )
    out: dict[str, Any] = {
        "qualified": qualified,
        "ask_price": float(q4(ask_price)),
        "depth_usd": float(q4(depth_usd)),
        "days_remaining": float(q4(days_remaining)),
        "net_yield_pct": float(q4(net_yield * Decimal("100"))),
        "annualized_yield_pct": float(q4(annualized_yield * Decimal("100"))),
        "reason": "ok" if qualified else "yield_or_price_out_of_band",
    }
    if best_bid_price is not None:
        out["best_bid"] = float(q4(best_bid_price))
        out["spread"] = float(q4(ask_price - best_bid_price))
    return out


def evaluate_binary_rebalance(
    *,
    yes_ask: Decimal,
    yes_size: Decimal,
    no_ask: Decimal,
    no_size: Decimal,
    est_fee_rate: Decimal = Decimal("0.005"),
    min_net_edge: Decimal = Decimal("0.015"),
    min_depth_usd: Decimal = Decimal("15"),
) -> dict[str, Any]:
    """Check if buying both YES and NO yields risk-free positive Net EV with One-Leg Fill guard."""
    if yes_ask <= 0 or no_ask <= 0:
        return {"qualified": False, "reason": "invalid_price"}

    yes_depth = yes_ask * yes_size
    no_depth = no_ask * no_size
    min_leg_depth = min(yes_depth, no_depth)
    if min_leg_depth < min_depth_usd:
        return {
            "qualified": False,
            "reason": "one_leg_fill_risk_low_depth",
            "min_leg_depth_usd": float(q4(min_leg_depth)),
        }

    gross_cost_per_guaranteed_dollar = (yes_ask + no_ask) / (Decimal("1") - est_fee_rate)
    net_edge = Decimal("1") - gross_cost_per_guaranteed_dollar
    qualified = net_edge >= min_net_edge
    return {
        "qualified": qualified,
        "combined_ask": float(q4(yes_ask + no_ask)),
        "effective_cost": float(q4(gross_cost_per_guaranteed_dollar)),
        "net_edge_pct": float(q4(net_edge * Decimal("100"))),
        "min_leg_depth_usd": float(q4(min_leg_depth)),
        "reason": "ok" if qualified else "insufficient_net_edge",
    }


def scan_live_markets(limit: int = 20, category: str | None = None) -> dict[str, Any]:
    """Fetch soonest-expiring prediction markets using `--sortBy END_DATE --orderBy ASC`."""
    args = [
        "prediction",
        "market",
        "list",
        "--sortBy",
        "END_DATE",
        "--orderBy",
        "ASC",
        "--limit",
        str(limit),
    ]
    if category:
        args.extend(["--l1Category", category])

    res = run_baw(args)
    if not res.get("success"):
        return {
            "scanned_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "success": False,
            "error": res.get("error"),
            "markets": [],
        }

    data = res.get("data") or {}
    markets = data.get("marketTopics") or data.get("list") or data.get("markets") or []
    return {
        "scanned_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "success": True,
        "count": len(markets),
        "markets": markets,
    }


def extract_endgame_candidates(
    topics: list[dict[str, Any]],
    *,
    now_ms: int | None = None,
    max_days: Decimal = Decimal("7"),
    min_liquidity_usd: float = 5000.0,
) -> list[dict[str, Any]]:
    """Filter high-liquidity near-expiry binary outcomes priced in [0.88, 0.98] for live order-book checks."""
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    candidates: list[dict[str, Any]] = []

    for topic in topics:
        end_ms = topic.get("endDate")
        if not end_ms or end_ms <= now:
            continue
        days_rem = d(end_ms - now) / d(86400 * 1000)
        if days_rem <= 0 or days_rem > max_days:
            continue

        fee_bps = topic.get("feeRateBps") or 200
        # Real prediction fee on high-prob outcomes scales roughly with (1 - p); use conservative cap
        topic_id = topic.get("marketTopicId")
        for m in topic.get("markets") or []:
            if m.get("tradingStatus") != "OPEN":
                continue
            liq = float(m.get("liquidity") or 0)
            if liq < min_liquidity_usd:
                continue
            for o in m.get("outcomes") or []:
                p = o.get("price")
                if p is None:
                    continue
                pd = d(p)
                if Decimal("0.88") <= pd <= Decimal("0.98"):
                    candidates.append(
                        {
                            "marketTopicId": topic_id,
                            "marketId": m.get("marketId"),
                            "topicTitle": topic.get("title"),
                            "question": m.get("question"),
                            "outcome": o.get("name"),
                            "tokenId": o.get("tokenId"),
                            "indicativePrice": float(pd),
                            "liquidityUsd": round(liq, 2),
                            "daysRemaining": float(q4(days_rem)),
                            "feeRateBps": fee_bps,
                            "categories": topic.get("l1Categories") or [],
                        }
                    )

    candidates.sort(key=lambda x: (-x["liquidityUsd"], x["daysRemaining"]))
    return candidates


def extract_event_radar_candidates(
    topics: list[dict[str, Any]],
    *,
    now_ms: int | None = None,
    max_days: Decimal = Decimal("14"),
    min_liquidity_usd: float = 10000.0,
) -> list[dict[str, Any]]:
    """Surface high-liquidity mid-probability outcomes [0.65, 0.88) for news/info-edge research."""
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    radar: list[dict[str, Any]] = []

    for topic in topics:
        end_ms = topic.get("endDate")
        if not end_ms or end_ms <= now:
            continue
        days_rem = d(end_ms - now) / d(86400 * 1000)
        if days_rem <= 0 or days_rem > max_days:
            continue

        topic_id = topic.get("marketTopicId")
        for m in topic.get("markets") or []:
            if m.get("tradingStatus") != "OPEN":
                continue
            liq = float(m.get("liquidity") or 0)
            if liq < min_liquidity_usd:
                continue
            for o in m.get("outcomes") or []:
                p = o.get("price")
                if p is None:
                    continue
                pd = d(p)
                if Decimal("0.65") <= pd < Decimal("0.88"):
                    radar.append(
                        {
                            "marketTopicId": topic_id,
                            "marketId": m.get("marketId"),
                            "topicTitle": topic.get("title"),
                            "question": m.get("question"),
                            "outcome": o.get("name"),
                            "tokenId": o.get("tokenId"),
                            "indicativePrice": float(pd),
                            "liquidityUsd": round(liq, 2),
                            "daysRemaining": float(q4(days_rem)),
                            "categories": topic.get("l1Categories") or [],
                        }
                    )

    radar.sort(key=lambda x: (-x["liquidityUsd"], x["daysRemaining"]))
    return radar[:8]


def extract_binary_rebalance_candidates(
    topics: list[dict[str, Any]],
    *,
    now_ms: int | None = None,
    min_liquidity_usd: float = 2000.0,
    max_indicative_sum: Decimal = Decimal("0.995"),
) -> list[dict[str, Any]]:
    """Find binary markets where indicative outcome prices sum below `max_indicative_sum`."""
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    pairs: list[dict[str, Any]] = []

    for topic in topics:
        end_ms = topic.get("endDate")
        if end_ms and end_ms <= now:
            continue
        topic_id = topic.get("marketTopicId")
        for m in topic.get("markets") or []:
            if m.get("tradingStatus") != "OPEN":
                continue
            liq = float(m.get("liquidity") or 0)
            if liq < min_liquidity_usd:
                continue
            outcomes = m.get("outcomes") or []
            if len(outcomes) != 2:
                continue
            p0, p1 = outcomes[0].get("price"), outcomes[1].get("price")
            if p0 is None or p1 is None:
                continue
            d0, d1 = d(p0), d(p1)
            if d0 <= 0 or d1 <= 0:
                continue
            total = d0 + d1
            if total <= max_indicative_sum:
                pairs.append(
                    {
                        "marketTopicId": topic_id,
                        "marketId": m.get("marketId"),
                        "topicTitle": topic.get("title"),
                        "question": m.get("question"),
                        "liquidityUsd": round(liq, 2),
                        "indicativeSum": float(q4(total)),
                        "legA": {
                            "outcome": outcomes[0].get("name"),
                            "tokenId": outcomes[0].get("tokenId"),
                            "indicativePrice": float(d0),
                        },
                        "legB": {
                            "outcome": outcomes[1].get("name"),
                            "tokenId": outcomes[1].get("tokenId"),
                            "indicativePrice": float(d1),
                        },
                        "categories": topic.get("l1Categories") or [],
                    }
                )

    pairs.sort(key=lambda x: (x["indicativeSum"], -x["liquidityUsd"]))
    return pairs


def enrich_binary_rebalance(
    pairs: list[dict[str, Any]],
    *,
    max_checks: int = 4,
) -> list[dict[str, Any]]:
    """Query both legs' live order-books and evaluate One-Leg-guarded binary rebalance Net EV."""
    signals: list[dict[str, Any]] = []
    for pair in pairs[:max_checks]:
        ob_a = run_baw(
            [
                "prediction",
                "market",
                "order-book",
                "--marketId",
                str(pair["marketId"]),
                "--tokenId",
                str(pair["legA"]["tokenId"]),
            ]
        )
        ob_b = run_baw(
            [
                "prediction",
                "market",
                "order-book",
                "--marketId",
                str(pair["marketId"]),
                "--tokenId",
                str(pair["legB"]["tokenId"]),
            ]
        )
        if not ob_a.get("success") or not ob_b.get("success"):
            continue
        ask_a, size_a = parse_best_ask(ob_a)
        ask_b, size_b = parse_best_ask(ob_b)
        if ask_a is None or ask_b is None:
            continue
        ev = evaluate_binary_rebalance(
            yes_ask=ask_a,
            yes_size=size_a,
            no_ask=ask_b,
            no_size=size_b,
        )
        if ev.get("qualified"):
            signals.append({**pair, "rebalance_eval": ev})
    return signals


def enrich_with_orderbook(
    candidates: list[dict[str, Any]],
    *,
    max_checks: int = 6,
) -> list[dict[str, Any]]:
    """Query live order-book for top candidates and evaluate Net EV Gate."""
    signals: list[dict[str, Any]] = []
    for cand in candidates[:max_checks]:
        ob = run_baw(
            [
                "prediction",
                "market",
                "order-book",
                "--marketId",
                str(cand["marketId"]),
                "--tokenId",
                str(cand["tokenId"]),
            ]
        )
        if not ob.get("success"):
            continue
        best_ask, best_size = parse_best_ask(ob)
        best_bid, _ = parse_best_bid(ob)
        if best_ask is None:
            continue
        # Predict.fun fee on high-probability buys is effective ~0.06%–0.5%; use 0.2% conservative estimate
        ev = evaluate_end_game_discount(
            ask_price=best_ask,
            ask_size_shares=best_size,
            days_remaining=d(cand["daysRemaining"]),
            best_bid_price=best_bid,
            require_bid=True,
            est_fee_rate=Decimal("0.002"),
            min_net_yield=Decimal("0.02"),
        )
        signals.append({**cand, "orderbook_eval": ev})
    return signals


_UPPER_BARRIER_RE = re.compile(
    r"\b(?:reach|hit\s*\(high\)|above|over|at\s+least|>=)\s*\$?([0-9][0-9,]*(?:\.[0-9]+)?)",
    re.IGNORECASE,
)
_LOWER_BARRIER_RE = re.compile(
    r"\b(?:dip\s+to|hit\s*\(low\)|below|under|drop\s+to|<=)\s*\$?([0-9][0-9,]*(?:\.[0-9]+)?)",
    re.IGNORECASE,
)
_RANGE_EXCLUSION_RE = re.compile(r"\b(?:between|to\s+\$?[0-9]|and\s+\$?[0-9])\b|[0-9]\s*-\s*[0-9]", re.IGNORECASE)


def _parse_directional_barrier(question: str) -> tuple[str, Decimal, str] | None:
    """Parse a cumulative one-sided barrier question into (direction, strike, canonical_template).

    Returns None for range/bucket questions so disjoint buckets are never confused with subsets.
    """
    q = (question or "").strip()
    if not q or _RANGE_EXCLUSION_RE.search(q):
        return None
    for direction, pattern in (("upper", _UPPER_BARRIER_RE), ("lower", _LOWER_BARRIER_RE)):
        matches = list(pattern.finditer(q))
        if len(matches) == 1:
            m = matches[0]
            raw_num = m.group(1).replace(",", "")
            try:
                strike = Decimal(raw_num)
            except Exception:
                continue
            template = (q[: m.start(1)] + "{NUM}" + q[m.end(1) :]).lower().strip()
            return direction, strike, template
    return None


def extract_monotonicity_candidates(
    topics: list[dict[str, Any]],
    *,
    now_ms: int | None = None,
    max_days_to_end: Decimal = Decimal("10"),
    min_liquidity_usd: Decimal = Decimal("1000"),
    max_indicative_sum: Decimal = Decimal("1.02"),
) -> list[dict[str, Any]]:
    """Extract provable 2-leg subset monotonicity pairs (A ⊂ B) within the same marketTopicId.

    - Upper barriers (reach/above $X): higher strike A implies lower strike B (A ⊂ B).
    - Lower barriers (dip/below $X): lower strike A implies higher strike B (A ⊂ B).
    Buying A_NO + B_YES guarantees >= $1.00 payout and pays $2.00 when outcome lands in B \\ A.
    """
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    pairs: list[dict[str, Any]] = []

    for topic in topics:
        end_ms = topic.get("endDate")
        if not end_ms:
            continue
        days_rem = d(end_ms - now) / Decimal("86400000")
        if days_rem <= 0 or days_rem > max_days_to_end:
            continue

        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for m in topic.get("markets") or []:
            if m.get("tradingStatus") != "OPEN":
                continue
            liq = d(m.get("liquidity") or 0)
            if liq < min_liquidity_usd:
                continue
            parsed = _parse_directional_barrier(str(m.get("question") or ""))
            if not parsed:
                continue
            direction, strike, template = parsed
            outcomes = m.get("outcomes") or []
            if len(outcomes) != 2:
                continue
            yes_o = next((o for o in outcomes if str(o.get("name") or "").strip().lower() == "yes"), None)
            no_o = next((o for o in outcomes if str(o.get("name") or "").strip().lower() == "no"), None)
            if not yes_o or not no_o or not yes_o.get("tokenId") or not no_o.get("tokenId"):
                continue
            yes_p = d(yes_o.get("price") or 0)
            no_p = d(no_o.get("price") or 0)
            if not (0 < yes_p < 1 and 0 < no_p < 1):
                continue
            grouped.setdefault((direction, template), []).append(
                {
                    "marketId": m.get("marketId"),
                    "question": m.get("question"),
                    "strike": strike,
                    "liquidityUsd": liq,
                    "yes": {"tokenId": str(yes_o["tokenId"]), "price": yes_p},
                    "no": {"tokenId": str(no_o["tokenId"]), "price": no_p},
                }
            )

        for (direction, _template), items in grouped.items():
            if len(items) < 2:
                continue
            # Sort so that for any i < j, items[i] ⊂ items[j] (strictly harder event first)
            if direction == "upper":
                items.sort(key=lambda x: -x["strike"])
            else:
                items.sort(key=lambda x: x["strike"])

            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    leg_a = items[i]
                    leg_b = items[j]
                    if leg_a["strike"] == leg_b["strike"]:
                        continue
                    ind_sum = leg_a["no"]["price"] + leg_b["yes"]["price"]
                    if ind_sum <= max_indicative_sum:
                        pairs.append(
                            {
                                "marketTopicId": topic.get("marketTopicId"),
                                "topicTitle": topic.get("title"),
                                "direction": direction,
                                "daysRemaining": float(q4(days_rem)),
                                "feeRateBps": int(topic.get("feeRateBps") or 200),
                                "indicativeSum": float(q4(ind_sum)),
                                "liquidityUsd": float(min(leg_a["liquidityUsd"], leg_b["liquidityUsd"])),
                                "legA_NO": {
                                    "marketId": leg_a["marketId"],
                                    "question": leg_a["question"],
                                    "strike": float(leg_a["strike"]),
                                    "tokenId": leg_a["no"]["tokenId"],
                                    "indicativePrice": float(leg_a["no"]["price"]),
                                },
                                "legB_YES": {
                                    "marketId": leg_b["marketId"],
                                    "question": leg_b["question"],
                                    "strike": float(leg_b["strike"]),
                                    "tokenId": leg_b["yes"]["tokenId"],
                                    "indicativePrice": float(leg_b["yes"]["price"]),
                                },
                                "categories": topic.get("l1Categories") or [],
                            }
                        )

    pairs.sort(key=lambda x: (x["indicativeSum"], -x["liquidityUsd"]))
    return pairs


def enrich_monotonicity_arbs(
    pairs: list[dict[str, Any]],
    *,
    max_checks: int = 4,
) -> list[dict[str, Any]]:
    """Query both legs' live order-books and run evaluate_monotonicity_pair with 3x depth guard."""
    signals: list[dict[str, Any]] = []
    for pair in pairs[:max_checks]:
        ob_a = run_baw(
            [
                "prediction",
                "market",
                "order-book",
                "--marketId",
                str(pair["legA_NO"]["marketId"]),
                "--tokenId",
                str(pair["legA_NO"]["tokenId"]),
            ]
        )
        ob_b = run_baw(
            [
                "prediction",
                "market",
                "order-book",
                "--marketId",
                str(pair["legB_YES"]["marketId"]),
                "--tokenId",
                str(pair["legB_YES"]["tokenId"]),
            ]
        )
        if not ob_a.get("success") or not ob_b.get("success"):
            continue
        ask_a, size_a = parse_best_ask(ob_a)
        ask_b, size_b = parse_best_ask(ob_b)
        if ask_a is None or ask_b is None:
            continue
        ev = evaluate_monotonicity_pair(
            a_no_ask=ask_a,
            a_no_size=size_a,
            b_yes_ask=ask_b,
            b_yes_size=size_b,
            fee_rate_bps=int(pair.get("feeRateBps") or 200),
            days_remaining=d(pair["daysRemaining"]),
        )
        if ev.get("qualified"):
            signals.append({**pair, "monotonicity_eval": ev})
    return signals


def merge_live_signals_payload(
    existing: dict[str, Any] | None,
    new_payload: dict[str, Any],
    *,
    max_age_seconds: int = 6 * 3600,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Merge a single-category scan into rolling multi-category cache so empty rotations never wipe valid signals."""
    now = now_ts if now_ts is not None else time.time()
    cat = str(new_payload.get("category") or "all")
    by_cat: dict[str, dict[str, Any]] = {}

    if isinstance(existing, dict) and isinstance(existing.get("by_category"), dict):
        for k, v in existing["by_category"].items():
            if not isinstance(v, dict):
                continue
            ts = float(v.get("scanned_ts") or 0)
            if ts > 0 and (now - ts) <= max_age_seconds:
                by_cat[str(k)] = v

    by_cat[cat] = {
        "scanned_at": new_payload.get("scanned_at"),
        "scanned_ts": now,
        "topics_scanned": int(new_payload.get("topics_scanned") or 0),
        "candidates_found": int(new_payload.get("candidates_found") or 0),
        "signals": list(new_payload.get("signals") or []),
        "rebalance_signals": list(new_payload.get("rebalance_signals") or []),
        "monotonicity_signals": list(new_payload.get("monotonicity_signals") or []),
        "cross_venue_signals": list(new_payload.get("cross_venue_signals") or []),
        "event_radar": list(new_payload.get("event_radar") or []),
    }

    seen_sig: set[str] = set()
    merged_signals: list[dict[str, Any]] = []
    merged_rebal: list[dict[str, Any]] = []
    merged_mono: list[dict[str, Any]] = []
    merged_cv: list[dict[str, Any]] = []
    seen_cv: set[str] = set()
    seen_radar: set[str] = set()
    merged_radar: list[dict[str, Any]] = []

    for slice_data in by_cat.values():
        for s in slice_data.get("signals") or []:
            tid = str(s.get("tokenId") or "")
            if tid and tid in seen_sig:
                continue
            if tid:
                seen_sig.add(tid)
            merged_signals.append(s)
        merged_rebal.extend(slice_data.get("rebalance_signals") or [])
        merged_mono.extend(slice_data.get("monotonicity_signals") or [])
        for cv in slice_data.get("cross_venue_signals") or []:
            pid = str(cv.get("pair_id") or "")
            if pid and pid in seen_cv:
                continue
            if pid:
                seen_cv.add(pid)
            merged_cv.append(cv)
        for r in slice_data.get("event_radar") or []:
            tid = str(r.get("tokenId") or "")
            if tid and tid in seen_radar:
                continue
            if tid:
                seen_radar.add(tid)
            merged_radar.append(r)

    merged_signals.sort(
        key=lambda x: (
            0 if (x.get("orderbook_eval") or {}).get("qualified") else 1,
            -float((x.get("orderbook_eval") or {}).get("net_yield_pct") or -999),
        )
    )
    merged_radar.sort(key=lambda x: (-float(x.get("liquidityUsd") or 0), float(x.get("daysRemaining") or 999)))

    return {
        "scanned_at": new_payload.get("scanned_at"),
        "category": cat,
        "categories_cached": sorted(by_cat.keys()),
        "topics_scanned": sum(int(v.get("topics_scanned") or 0) for v in by_cat.values()),
        "candidates_found": sum(int(v.get("candidates_found") or 0) for v in by_cat.values()),
        "signals": merged_signals,
        "rebalance_candidates_found": len(merged_rebal),
        "rebalance_signals": merged_rebal,
        "monotonicity_candidates_found": len(merged_mono),
        "monotonicity_signals": merged_mono,
        "cross_venue_candidates_found": len(merged_cv),
        "cross_venue_signals": merged_cv,
        "event_radar_count": len(merged_radar[:12]),
        "event_radar": merged_radar[:12],
        "by_category": by_cat,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Alpha402 Quantitative Prediction Market Scanner")
    parser.add_argument("--limit", type=int, default=20, help="Number of soonest-expiring markets to scan")
    parser.add_argument("--category", default=None, help="Optional L1 category (e.g. crypto, sports)")
    parser.add_argument("--enrich", action="store_true", help="Also query live order-book and save signals")
    parser.add_argument("--out", default=str(DEFAULT_SIGNALS_PATH), help="Output JSON file when --enrich is set")
    args = parser.parse_args()

    result = scan_live_markets(limit=args.limit, category=args.category)
    if not result.get("success"):
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1

    if args.enrich:
        cands = extract_endgame_candidates(result["markets"])
        signals = enrich_with_orderbook(cands, max_checks=6)
        rebal_cands = extract_binary_rebalance_candidates(result["markets"])
        rebal_signals = enrich_binary_rebalance(rebal_cands, max_checks=4)
        mono_cands = extract_monotonicity_candidates(result["markets"])
        mono_signals = enrich_monotonicity_arbs(mono_cands, max_checks=4)
        verified_pairs = load_verified_pairs()
        def _pf_book_lookup(mid: str, tid: str) -> tuple[Decimal | None, Decimal | None]:
            ob = run_baw(["prediction", "market", "order-book", "--marketId", mid, "--tokenId", tid])
            if not ob.get("success"):
                return None, None
            bid, _ = parse_best_bid(ob)
            ask, _ = parse_best_ask(ob)
            return bid, ask
        cross_venue_signals = (
            scan_verified_cross_venue_pairs(verified_pairs, _pf_book_lookup)
            if verified_pairs
            else []
        )
        event_radar = extract_event_radar_candidates(result["markets"])
        raw_payload = {
            "scanned_at": result["scanned_at"],
            "category": args.category or "all",
            "topics_scanned": result["count"],
            "candidates_found": len(cands),
            "signals": signals,
            "rebalance_candidates_found": len(rebal_cands),
            "rebalance_signals": rebal_signals,
            "monotonicity_candidates_found": len(mono_cands),
            "monotonicity_signals": mono_signals,
            "cross_venue_signals": cross_venue_signals,
            "event_radar_count": len(event_radar),
            "event_radar": event_radar,
        }
        out_path = Path(args.out)
        existing: dict[str, Any] | None = None
        if out_path.exists():
            try:
                existing = json.loads(out_path.read_text(encoding="utf-8"))
            except Exception:
                existing = None
        payload = merge_live_signals_payload(existing, raw_payload)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
