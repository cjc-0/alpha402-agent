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

from delphi_miner.client import DelphiClient, EvidenceStateStore, load_delphi_api_key  # noqa: E402
from delphi_miner.grounder import extract_matching_excerpts, fetch_and_ground_url  # noqa: E402
from delphi_miner.kl_gate import evaluate_evidence_candidate  # noqa: E402
from delphi_miner.queue import drain_ready_queue, enqueue_candidate, summarize_queue  # noqa: E402


def summarize_competition_markets(
    markets: list[dict],
    *,
    touched_markets: set[str] | None = None,
    unsubmitted_only: bool = False,
    limit: int = 20,
) -> list[dict]:
    """Sort open competition markets by earliest cutoff into compact AI-readable summaries."""
    touched = {m.lower() for m in (touched_markets or set())}
    filtered = [
        m for m in markets if not unsubmitted_only or (m.get("address") or "").lower() not in touched
    ]
    filtered.sort(key=lambda m: m.get("evidenceCutoffAt", ""))
    return [
        {
            "address": m.get("address"),
            "cutoff": m.get("evidenceCutoffAt"),
            "yes": round(float((m.get("odds") or {}).get("yes") or 0.0), 4),
            "judgement_pot_usdc": round(int((m.get("potsRemaining") or {}).get("judgement") or 0) / 1e6, 2),
            "question": m.get("question"),
            "sources": m.get("dataSources") or [],
        }
        for m in filtered[:limit]
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Alpha402 Delphi Evidence Miner CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Check DELPHI_API_ACCESS_KEY readiness & local state")

    p_mk = sub.add_parser("markets", help="List live Delphi markets")
    p_mk.add_argument("--limit", type=int, default=20)

    p_cm = sub.add_parser("competition-markets", help="List open Delphi Agent Competition markets from competition.delphi.fyi/markets.json")
    p_cm.add_argument("--limit", type=int, default=20)
    p_cm.add_argument("--all", action="store_true", help="Include closed/evidence-closed markets")
    p_cm.add_argument("--summary", action="store_true", help="Return compact cutoff-sorted summaries instead of full raw JSON")
    p_cm.add_argument("--unsubmitted", action="store_true", help="Exclude markets already present in local state")

    p_ft = sub.add_parser("fetch-text", help="Fetch https URL visible text and extract verbatim excerpts")
    p_ft.add_argument("--url", required=True)
    p_ft.add_argument("--query", default=None)
    p_ft.add_argument("--limit", type=int, default=5)

    sub.add_parser("limits", help="Check Evidence API limits (GET https://delphi.fyi/v1/limits)")
    sub.add_parser("terms", help="Check Evidence API terms (GET https://delphi.fyi/v1/terms)")

    p_at = sub.add_parser("accept-terms", help="Accept Evidence API terms version")
    p_at.add_argument("--version", required=True)

    p_es = sub.add_parser("entry-state", help="Check per-market entry state")
    p_es.add_argument("--market", required=True)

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
    p_sub.add_argument("--competition", action="store_true", help="Submit to official https://delphi.fyi/v1/submissions multipart endpoint")

    p_qa = sub.add_parser("queue-add", help="Add pre-verified Delphi competition pack to persistent hourly queue")
    p_qa.add_argument("--market", required=True)
    p_qa.add_argument("--side", required=True, choices=["YES", "NO", "yes", "no"])
    p_qa.add_argument("--url", required=True)
    p_qa.add_argument("--quote", required=True)
    p_qa.add_argument("--note", required=True)
    p_qa.add_argument("--estimated-prob", type=float, required=True)
    p_qa.add_argument("--cutoff", default="")
    p_qa.add_argument("--question", default="")
    p_qa.add_argument("--min-kl", type=float, default=0.01)
    p_qa.add_argument("--expected-kl", type=float, default=None)

    sub.add_parser("queue-status", help="Inspect persistent Delphi ready queue")

    p_qd = sub.add_parser("queue-drain", help="Drain persistent Delphi ready queue up to hourly quota")
    p_qd.add_argument("--max-submits", type=int, default=None)

    args = parser.parse_args()

    if args.cmd == "status":
        configured = bool(load_delphi_api_key())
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

    if args.cmd == "competition-markets":
        client = DelphiClient()
        mkts = client.list_competition_markets(only_open=not args.all)
        if args.summary:
            touched = set((EvidenceStateStore().data.get("by_market") or {}).keys()) if args.unsubmitted else set()
            items = summarize_competition_markets(
                mkts,
                touched_markets=touched,
                unsubmitted_only=args.unsubmitted,
                limit=args.limit,
            )
            print(json.dumps({"total_open": len(mkts), "shown": len(items), "markets": items}, indent=2, ensure_ascii=False))
            return 0
        print(json.dumps({"count": len(mkts), "markets": mkts[: args.limit]}, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "fetch-text":
        res = extract_matching_excerpts(args.url, query=args.query, limit=args.limit)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    if args.cmd == "limits":
        print(json.dumps(DelphiClient().get_limits(), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "terms":
        print(json.dumps(DelphiClient().get_terms(), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "accept-terms":
        print(json.dumps(DelphiClient().accept_terms(args.version), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "entry-state":
        print(json.dumps(DelphiClient().get_entry_state(args.market), indent=2, ensure_ascii=False))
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
        if getattr(args, "competition", False):
            res = client.submit_competition_evidence(
                market_address=args.market,
                side=args.side,
                note=args.note,
                links=[args.url],
                quote=args.quote,
                store=store,
            )
        else:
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

    if args.cmd == "queue-add":
        res = enqueue_candidate(
            market_address=args.market,
            side=args.side,
            url=args.url,
            quote=args.quote,
            note=args.note,
            estimated_prob=args.estimated_prob,
            cutoff=args.cutoff,
            question=args.question,
            min_kl_nats=args.min_kl,
            expected_kl=args.expected_kl,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("added") else 1

    if args.cmd == "queue-status":
        print(json.dumps(summarize_queue(), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "queue-drain":
        res = drain_ready_queue(max_submits=args.max_submits)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
