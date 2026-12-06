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


def _fetch_polymarket_markets(pages: int = 4, page_size: int = 100) -> list[dict]:
    """Fetch top active Polymarket markets across multiple paginated slices."""
    all_markets: list[dict] = []
    seen_slugs: set[str] = set()
    for page in range(max(1, pages)):
        poly_url = (
            f"{cross_venue.GAMMA_API_BASE}/markets?"
            + urlencode(
                {
                    "active": "true",
                    "closed": "false",
                    "limit": str(page_size),
                    "offset": str(page * page_size),
                    "order": "volume24hr",
                    "ascending": "false",
                }
            )
        )
        batch = cross_venue.default_fetch_json(poly_url, timeout=15)
        if not isinstance(batch, list) or not batch:
            break
        for pm in batch:
            slug = str(pm.get("slug") or "")
            if slug and slug not in seen_slugs:
                seen_slugs.add(slug)
                all_markets.append(pm)
        if len(batch) < page_size:
            break
    return all_markets


def main() -> int:
    parser = argparse.ArgumentParser(description="Discover Predict.fun vs Polymarket cross-venue overlaps")
    parser.add_argument(
        "--category",
        default=None,
        help="Optional Predict.fun category or comma-separated list (e.g. crypto,politics,economy)",
    )
    parser.add_argument("--limit", type=int, default=40, help="Predict.fun topics per category")
    parser.add_argument("--poly-pages", type=int, default=4, help="Polymarket Gamma API pages (100/page)")
    parser.add_argument("--min-jaccard", type=float, default=0.45, help="Minimum title token Jaccard similarity")
    parser.add_argument("--top", type=int, default=25, help="Max top matches to print")
    args = parser.parse_args()

    categories = [c.strip() for c in str(args.category).split(",") if c.strip()] if args.category else [None]
    pf_flat: list[dict] = []
    seen_mids: set[str] = set()

    # 1. Fetch top Predict.fun markets using scanner.scan_live_markets (exact CLI schema)
    for cat in categories:
        res = scanner.scan_live_markets(limit=args.limit, category=cat)
        if not res.get("success"):
            continue
        topics = res.get("markets") or []
        for t in topics:
            topic_title = t.get("topicTitle") or t.get("title") or ""
            markets = t.get("markets") or [t]
            for m in markets:
                mid = str(m.get("marketId") or m.get("id") or "")
                if not mid or mid in seen_mids:
                    continue
                seen_mids.add(mid)
                q = m.get("question") or m.get("marketTitle") or m.get("title") or topic_title
                outcomes = m.get("outcomes") or []
                yes_tok = None
                yes_price = None
                for o in outcomes:
                    if str(o.get("outcomeName") or o.get("name") or o.get("outcome") or "").strip().lower() == "yes":
                        yes_tok = o.get("tokenId") or o.get("onChainId")
                        yes_price = o.get("price")
                        break
                pf_flat.append(
                    {
                        "marketId": mid,
                        "topicTitle": topic_title,
                        "question": q,
                        "yesTokenId": str(yes_tok or ""),
                        "yesPrice": float(yes_price) if yes_price is not None else None,
                        "feeRateBps": int(m.get("feeRateBps") or t.get("feeRateBps") or 200),
                        "category": cat or "all",
                    }
                )

    if not pf_flat:
        print(json.dumps({"error": "predict_fun_fetch_failed"}, indent=2))
        return 1

    # 2. Fetch paginated top Polymarket active markets by volume
    poly_markets = _fetch_polymarket_markets(pages=args.poly_pages)
    if not poly_markets:
        print(json.dumps({"error": "polymarket_fetch_failed"}, indent=2))
        return 1

    watchlist = cross_venue.discover_unverified_watchlist(pf_flat, poly_markets, min_jaccard=args.min_jaccard)
    by_mid = {p["marketId"]: p for p in pf_flat}
    poly_by_slug = {str(pm.get("slug") or ""): pm for pm in poly_markets}
    for item in watchlist:
        pf = by_mid.get(item["predict_market_id"], {})
        pm = poly_by_slug.get(str(item.get("poly_slug") or ""), {})
        item["predict_yes_token_id"] = pf.get("yesTokenId", "")
        item["predict_yes_price"] = pf.get("yesPrice")
        item["predict_fee_rate_bps"] = pf.get("feeRateBps", 200)
        item["predict_category"] = pf.get("category")
        prices = cross_venue._parse_json_list(pm.get("outcomePrices"))
        outcomes = [str(o).strip().lower() for o in cross_venue._parse_json_list(pm.get("outcomes"))]
        poly_yes = None
        if "yes" in outcomes:
            idx = outcomes.index("yes")
            if idx < len(prices):
                try:
                    poly_yes = float(prices[idx])
                except (TypeError, ValueError):
                    poly_yes = None
        item["poly_yes_price"] = poly_yes
        item["abs_price_gap"] = (
            round(abs(float(pf["yesPrice"]) - poly_yes), 4)
            if pf.get("yesPrice") is not None and poly_yes is not None
            else None
        )

    watchlist.sort(
        key=lambda x: (
            -round(float(x.get("similarity") or 0), 2),
            -(float(x.get("abs_price_gap") or 0.0)),
            -float(x.get("poly_liquidity_usd") or 0.0),
        )
    )

    print(
        json.dumps(
            {
                "predict_markets_scanned": len(pf_flat),
                "polymarket_markets_scanned": len(poly_markets),
                "unverified_matches": len(watchlist),
                "top_matches": watchlist[: args.top],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
