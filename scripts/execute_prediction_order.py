#!/usr/bin/env python3
"""Atomic quote-and-place executor for Binance Agentic Wallet prediction markets.

Solves short quote expiry (~3s) by running quote -> price guard -> place-order
in a single invocation, then checking recent order history.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Any


def run_baw(args: list[str]) -> dict[str, Any]:
    cmd = ["baw", *args, "--json"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    raw = proc.stdout.strip() or proc.stderr.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"success": False, "error": {"message": raw or f"Exit {proc.returncode}"}}


def main() -> int:
    parser = argparse.ArgumentParser(description="Atomic prediction quote + place-order")
    parser.add_argument("--chain-id", default="56")
    parser.add_argument("--topic-id", required=True)
    parser.add_argument("--token-id", required=True)
    parser.add_argument("--side", default="BUY", choices=["BUY", "SELL"])
    parser.add_argument("--amount", required=True)
    parser.add_argument("--order-type", default="MARKET", choices=["MARKET", "LIMIT"])
    parser.add_argument("--price-limit", type=float, default=None, help="Limit price in USDT (required for LIMIT)")
    parser.add_argument("--max-price", type=float, default=0.98)
    args = parser.parse_args()

    if args.order_type == "LIMIT" and args.price_limit is None:
        print(json.dumps({"stage": "arg_error", "error": "--price-limit is required for LIMIT orders"}))
        return 1

    quote_cmd = [
        "prediction",
        "trade",
        "quote",
        "--binanceChainId",
        args.chain_id,
        "--tokenId",
        args.token_id,
        "--marketTopicId",
        args.topic_id,
        "--side",
        args.side,
        "--amount",
        args.amount,
        "--orderType",
        args.order_type,
    ]
    if args.order_type == "LIMIT":
        quote_cmd.extend(["--priceLimit", str(args.price_limit)])

    quote = run_baw(quote_cmd)
    if not quote.get("success"):
        print(json.dumps({"stage": "quote", "result": quote}, ensure_ascii=False, indent=2))
        return 1

    qdata = quote["data"]
    avg_price = float(qdata.get("averagePrice", 1.0))
    check_price = args.price_limit if args.order_type == "LIMIT" else avg_price
    if args.side == "BUY" and check_price > args.max_price:
        print(
            json.dumps(
                {
                    "stage": "price_guard_rejected",
                    "checkPrice": check_price,
                    "averagePrice": avg_price,
                    "maxPrice": args.max_price,
                    "quote": qdata,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    place_cmd = [
        "prediction",
        "trade",
        "place-order",
        "--quoteId",
        str(qdata["quoteId"]),
        "--slippageBps",
        str(qdata.get("slippageBps", 1000)),
        "--orderType",
        args.order_type,
    ]
    if args.order_type == "LIMIT":
        place_cmd.extend(["--priceLimit", str(args.price_limit)])

    placed = run_baw(place_cmd)
    history = run_baw(["prediction", "order", "history", "--limit", "3"])
    print(
        json.dumps(
            {
                "stage": "executed",
                "quote": qdata,
                "place_order": placed,
                "recent_orders": history,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if placed.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
