#!/usr/bin/env python3
"""CLI for Delphi × Gensyn Evidence Mining."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR.parent) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR.parent))

from delphi_miner.client import DelphiClient, EvidenceStateStore  # noqa: E402
from delphi_miner.grounder import fetch_and_ground_url  # noqa: E402
from delphi_miner.kl_gate import evaluate_evidence_candidate  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Alpha402 Delphi Evidence Miner CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Check DELPHI_API_ACCESS_KEY readiness & local state")

    p_mk = sub.add_parser("markets", help="List live Delphi markets")
    p_mk.add_argument("--limit", type=int, default=20)

    p_vg = sub.add_parser("verify-quote", help="Check verbatim quote grounding & KL gate")
    p_vg.add_argument("--url", required=True)
    p_vg.add_argument("--quote", required=True)
    p_vg.add_argument("--market-prob", type=float, required=True)
    p_vg.add_argument("--estimated-prob", type=float, required=True)
    p_vg.add_argument("--side", required=True, choices=["YES", "NO", "yes", "no"])

    p_sub = sub.add_parser("submit", help="Verify and submit grounded evidence to Delphi")
    p_sub.add_argument("--market", required=True)
    p_sub.add_argument("--side", required=True, choices=["YES", "NO", "yes", "no"])
    p_sub.add_argument("--url", required=True)
    p_sub.add_argument("--quote", required=True)
    p_sub.add_argument("--note", required=True)
    p_sub.add_argument("--market-prob", type=float, required=True)
    p_sub.add_argument("--estimated-prob", type=float, required=True)

    args = parser.parse_args()

    if args.cmd == "status":
        configured = bool(os.environ.get("DELPHI_API_ACCESS_KEY", "").strip())
        store = EvidenceStateStore()
        print(
            json.dumps(
                {
                    "api_key_configured": configured,
                    "submissions_logged": len(store.data.get("submissions") or []),
                    "markets_touched": len(store.data.get("by_market") or {}),
                },
                indent=2,
            )
        )
        return 0

    if args.cmd == "markets":
        client = DelphiClient()
        print(json.dumps(client.list_markets(limit=args.limit), indent=2, ensure_ascii=False))
        return 0

    if args.cmd in {"verify-quote", "submit"}:
        ground = fetch_and_ground_url(args.url, args.quote)
        gate = evaluate_evidence_candidate(
            market_prob=args.market_prob,
            estimated_prob=args.estimated_prob,
            side=args.side,
            quote_verified=bool(ground.get("verified")),
        )
        if args.cmd == "verify-quote" or not gate.get("qualified"):
            print(json.dumps({"grounding": ground, "kl_gate": gate}, indent=2, ensure_ascii=False))
            return 0 if gate.get("qualified") else 1

        client = DelphiClient()
        store = EvidenceStateStore()
        res = client.submit_evidence(
            market_id=args.market,
            side=args.side,
            note=args.note,
            link=args.url,
            quote=args.quote,
            store=store,
        )
        print(json.dumps({"grounding": ground, "kl_gate": gate, "submission": res}, indent=2, ensure_ascii=False))
        return 0 if res.get("submitted") else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
