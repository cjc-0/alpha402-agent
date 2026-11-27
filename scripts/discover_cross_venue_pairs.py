#!/usr/bin/env python3
"""Read-only discovery script matching Predict.fun markets against Polymarket Gamma API.

Outputs unverified candidate pairs (`verified: false`) for explicit resolution-rule
audit before adding any entry to `configs/cross_venue_pairs.json`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlencode

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src" / "prediction_scanner"))

import cross_venue  # noqa: E402
import scanner  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Discover Predict.fun vs Polymarket cross-venue overlaps")
    parser.add_argument("--category", default=None, help="Optional Predict.fun category (e.g. crypto, politics, economy)")
    parser.add_argument("--limit", type=int, default=30, help="Predict.fun topics to fetch")
    parser.add_argument("--min-jaccard", type=float, default=0.40, help="Minimum title token Jaccard similarity")
    args = parser.parse_args()

    # 1. Fetch top Predict.fun markets using scanner.scan_live_markets (exact CLI schema)
    res = scanner.scan_live_markets(limit=args.limit, category=args.category)
    if not res.get("success"):
        print(json.dumps({"error": "predict_fun_fetch_failed", "detail": res}, indent=2))
        return 1

    topics = res.get("markets") or []
    pf_flat: list[dict] = []
    for t in topics:
        topic_title = t.get("topicTitle") or t.get("title") or ""
        markets = t.get("markets") or [t]
        for m in markets:
            q = m.get("question") or m.get("marketTitle") or m.get("title") or topic_title
            outcomes = m.get("outcomes") or []
            yes_tok = None
            for o in outcomes:
                if str(o.get("outcomeName") or o.get("name") or o.get("outcome") or "").strip().lower() == "yes":
                    yes_tok = o.get("tokenId") or o.get("onChainId")
                    break
            pf_flat.append(
                {
                    "marketId": str(m.get("marketId") or m.get("id") or ""),
                    "topicTitle": topic_title,
                    "question": q,
                    "yesTokenId": str(yes_tok or ""),
                    "feeRateBps": int(m.get("feeRateBps") or t.get("feeRateBps") or 200),
                }
            )

    # 2. Fetch top Polymarket active markets by volume
    poly_url = (
        f"{cross_venue.GAMMA_API_BASE}/markets?"
        + urlencode({"active": "true", "closed": "false", "limit": "100", "order": "volume24hr", "ascending": "false"})
    )
    poly_markets = cross_venue.default_fetch_json(poly_url, timeout=15)
    if not isinstance(poly_markets, list):
        print(json.dumps({"error": "polymarket_fetch_failed"}, indent=2))
        return 1

    watchlist = cross_venue.discover_unverified_watchlist(pf_flat, poly_markets, min_jaccard=args.min_jaccard)
    # Attach Predict.fun token info for easy auditing
    by_mid = {p["marketId"]: p for p in pf_flat}
    for item in watchlist:
        pf = by_mid.get(item["predict_market_id"], {})
        item["predict_yes_token_id"] = pf.get("yesTokenId", "")
        item["predict_fee_rate_bps"] = pf.get("feeRateBps", 200)

    print(
        json.dumps(
            {
                "predict_markets_scanned": len(pf_flat),
                "polymarket_markets_scanned": len(poly_markets),
                "unverified_matches": len(watchlist),
                "top_matches": watchlist[:15],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
