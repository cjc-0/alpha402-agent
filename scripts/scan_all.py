#!/usr/bin/env python3
"""Unified single-command multi-category prediction market scanner.

Replaces ad-hoc parallel CLI invocations & inline `python3 -c` snippets with one
prefix-approvable entrypoint (`python3 scripts/scan_all.py`) that scans all 8
active categories, applies the live orderbook Bid-Ask Spread & Net EV Gate, and
writes aggregated qualified signals to `data/live_signals.json`.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src" / "prediction_scanner"))

import scanner  # noqa: E402

ALL_CATEGORIES = ["sports", "esports", "tech", "economy", "politics", "crypto", "finance", "culture"]


def aggregate_category_scans(
    categories: list[str],
    *,
    limit: int = 30,
    max_checks_per_category: int = 4,
) -> dict[str, Any]:
    all_signals: list[dict[str, Any]] = []
    all_rebalance: list[dict[str, Any]] = []
    all_radar: list[dict[str, Any]] = []
    per_category: dict[str, dict[str, int]] = {}
    total_topics = 0
    total_candidates = 0

    for cat in categories:
        res = scanner.scan_live_markets(limit=limit, category=cat)
        if not res.get("success"):
            per_category[cat] = {"topics": 0, "candidates": 0, "qualified": 0}
            continue
        topics = res.get("markets") or []
        cands = scanner.extract_endgame_candidates(topics)
        enriched = scanner.enrich_with_orderbook(cands, max_checks=max_checks_per_category)
        rebal_cands = scanner.extract_binary_rebalance_candidates(topics)
        rebal_sigs = scanner.enrich_binary_rebalance(rebal_cands, max_checks=2)
        radar = scanner.extract_event_radar_candidates(topics)

        qualified_in_cat = sum(1 for s in enriched if (s.get("orderbook_eval") or {}).get("qualified"))
        per_category[cat] = {
            "topics": len(topics),
            "candidates": len(cands),
            "qualified": qualified_in_cat,
        }
        total_topics += len(topics)
        total_candidates += len(cands)
        all_signals.extend(enriched)
        all_rebalance.extend(rebal_sigs)
        all_radar.extend(radar)

    # Deduplicate by tokenId and sort qualified first by net_yield_pct desc
    seen_tokens: set[str] = set()
    dedup_signals: list[dict[str, Any]] = []
    for s in all_signals:
        tid = str(s.get("tokenId") or "")
        if tid and tid in seen_tokens:
            continue
        if tid:
            seen_tokens.add(tid)
        dedup_signals.append(s)

    dedup_signals.sort(
        key=lambda x: (
            0 if (x.get("orderbook_eval") or {}).get("qualified") else 1,
            -float((x.get("orderbook_eval") or {}).get("net_yield_pct") or -999),
        )
    )
    all_radar.sort(key=lambda x: (-float(x.get("liquidityUsd") or 0), float(x.get("daysRemaining") or 999)))

    return {
        "scanned_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "category": ",".join(categories),
        "topics_scanned": total_topics,
        "candidates_found": total_candidates,
        "qualified_count": sum(1 for s in dedup_signals if (s.get("orderbook_eval") or {}).get("qualified")),
        "per_category": per_category,
        "signals": dedup_signals,
        "rebalance_candidates_found": len(all_rebalance),
        "rebalance_signals": all_rebalance,
        "event_radar_count": len(all_radar[:12]),
        "event_radar": all_radar[:12],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Single-command multi-category prediction scanner")
    parser.add_argument(
        "--categories",
        default=",".join(ALL_CATEGORIES),
        help="Comma-separated L1 categories",
    )
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--max-checks", type=int, default=4)
    parser.add_argument("--out", default=str(scanner.DEFAULT_SIGNALS_PATH))
    args = parser.parse_args()

    cats = [c.strip() for c in args.categories.split(",") if c.strip()]
    payload = aggregate_category_scans(cats, limit=args.limit, max_checks_per_category=args.max_checks)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
