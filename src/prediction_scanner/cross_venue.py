#!/usr/bin/env python3
"""Polymarket Leader -> Predict.fun Laggard Cross-Venue Lag Scanner.

Zero third-party dependencies (stdlib only). Strictly fail-closed:
- Only pairs explicitly verified in `configs/cross_venue_pairs.json` (with
  `verified: true` and audited `resolution_delta_buffer`) can produce
  `qualified: true` actionable signals via `arb_engine.evaluate_cross_venue_signal`.
- Unverified title/date matches are emitted solely to `cross_venue_watchlist`
  (`verified: false`) for AI/human resolution-rule audit — never auto-traded.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from arb_engine import evaluate_cross_venue_best_side, evaluate_cross_venue_signal  # noqa: E402
from pricing import d, q4  # noqa: E402

PROJECT_ROOT = SCRIPT_DIR.parent.parent
DEFAULT_PAIRS_PATH = PROJECT_ROOT / "configs" / "cross_venue_pairs.json"
GAMMA_API_BASE = "https://gamma-api.polymarket.com"
CLOB_API_BASE = "https://clob.polymarket.com"

JsonFetcher = Callable[[str], Any]


def default_fetch_json(url: str, timeout: int = 12) -> Any:
    req = Request(
        url,
        headers={
            "User-Agent": "AgentGuard-Alpha402/1.0 (+https://api.windleaf.eu.cc)",
            "Accept": "application/json",
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_verified_pairs(path: Path = DEFAULT_PAIRS_PATH) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        pairs = raw.get("pairs") if isinstance(raw, dict) else raw
        return [p for p in (pairs or []) if isinstance(p, dict)]
    except Exception:
        return []


def _parse_json_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return []


def parse_clob_book_metrics(
    book: dict[str, Any],
    *,
    max_levels: int = 3,
) -> dict[str, Decimal | None]:
    """Extract best bid, best ask, and top-N bid depth in USD from Polymarket CLOB book."""
    bids = book.get("bids") or []
    asks = book.get("asks") or []

    parsed_bids: list[tuple[Decimal, Decimal]] = []
    for lvl in bids:
        if isinstance(lvl, dict) and lvl.get("price") is not None and lvl.get("size") is not None:
            p, s = d(lvl["price"]), d(lvl["size"])
            if 0 < p < 1 and s > 0:
                parsed_bids.append((p, s))
    parsed_bids.sort(key=lambda x: x[0], reverse=True)

    parsed_asks: list[tuple[Decimal, Decimal]] = []
    for lvl in asks:
        if isinstance(lvl, dict) and lvl.get("price") is not None and lvl.get("size") is not None:
            p, s = d(lvl["price"]), d(lvl["size"])
            if 0 < p < 1 and s > 0:
                parsed_asks.append((p, s))
    parsed_asks.sort(key=lambda x: x[0])

    best_bid = parsed_bids[0][0] if parsed_bids else None
    best_ask = parsed_asks[0][0] if parsed_asks else None
    bid_depth_usd = sum((p * s for p, s in parsed_bids[:max_levels]), Decimal("0"))

    return {
        "best_bid": best_bid,
        "best_ask": best_ask,
        "bid_depth_usd": q4(bid_depth_usd),
    }


def fetch_polymarket_quote_by_slug(
    slug: str,
    outcome_label: str = "Yes",
    *,
    fetch_json: JsonFetcher = default_fetch_json,
) -> dict[str, Any] | None:
    """Fetch live Polymarket CLOB best bid/ask and top-3 bid depth for a given slug + outcome."""
    url = f"{GAMMA_API_BASE}/markets?{urlencode({'slug': slug})}"
    markets = fetch_json(url)
    if not isinstance(markets, list) or not markets:
        return None
    market = markets[0]
    outcomes = [str(o).strip().lower() for o in _parse_json_list(market.get("outcomes"))]
    token_ids = [str(t) for t in _parse_json_list(market.get("clobTokenIds"))]
    target = outcome_label.strip().lower()
    if target not in outcomes:
        return None
    idx = outcomes.index(target)
    if idx >= len(token_ids):
        return None

    token_id = token_ids[idx]
    book = fetch_json(f"{CLOB_API_BASE}/book?{urlencode({'token_id': token_id})}")
    if not isinstance(book, dict):
        return None
    metrics = parse_clob_book_metrics(book)
    if metrics["best_bid"] is None or metrics["best_ask"] is None:
        return None

    return {
        "slug": slug,
        "question": market.get("question"),
        "outcome": outcome_label,
        "clob_token_id": token_id,
        "best_bid": metrics["best_bid"],
        "best_ask": metrics["best_ask"],
        "bid_depth_usd": metrics["bid_depth_usd"],
        "liquidity_num": float(market.get("liquidityNum") or 0),
        "end_date": market.get("endDate"),
    }


def calc_days_to_end(
    end_date_iso: str | None,
    *,
    now: datetime | None = None,
) -> float | None:
    """Return remaining calendar days until ISO resolution timestamp, floored at 0.25d."""
    if not end_date_iso:
        return None
    try:
        end_dt = datetime.fromisoformat(str(end_date_iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    ref = now or datetime.now(timezone.utc)
    if end_dt.tzinfo is None:
        end_dt = end_dt.replace(tzinfo=timezone.utc)
    days = (end_dt - ref).total_seconds() / 86400.0
    if days <= 0:
        return 0.25
    return round(days, 2)


def scan_verified_cross_venue_pairs(
    pairs: list[dict[str, Any]],
    pf_book_lookup: Callable[[str, str], tuple[Decimal | None, Decimal | None]],
    *,
    fetch_json: JsonFetcher = default_fetch_json,
    order_usd: Decimal = Decimal("4"),
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Evaluate verified Polymarket <-> Predict.fun pairs prioritized by capital velocity."""
    results: list[dict[str, Any]] = []
    for pair in pairs:
        slug = str(pair.get("poly_slug") or "").strip()
        pf_market_id = str(pair.get("predict_market_id") or "").strip()
        pf_token_id = str(pair.get("predict_token_id") or "").strip()
        outcome = str(pair.get("outcome") or "Yes").strip()
        if not (slug and pf_market_id and pf_token_id):
            continue

        verified = bool(pair.get("verified", False))
        delta_buf = d(pair.get("resolution_delta_buffer", "0.01"))
        fee_bps = int(pair.get("fee_rate_bps", 200))

        try:
            poly = fetch_polymarket_quote_by_slug(slug, outcome, fetch_json=fetch_json)
            pf_bid, pf_ask = pf_book_lookup(pf_market_id, pf_token_id)
        except Exception:
            continue

        if poly is None or pf_ask is None:
            continue

        ev = evaluate_cross_venue_best_side(
            pf_ask=pf_ask,
            pf_bid=pf_bid,
            poly_bid=poly["best_bid"],
            poly_ask=poly["best_ask"],
            poly_bid_depth_usd=poly["bid_depth_usd"],
            verified_pair=verified,
            resolution_delta_buffer=delta_buf,
            fee_rate_bps=fee_bps,
            order_usd=order_usd,
        )
        days_to_end = calc_days_to_end(poly.get("end_date"), now=now)
        net_roi = float(ev.get("net_ev_roi_pct") or 0.0)
        annualized_roi = (
            round(net_roi * (365.0 / max(days_to_end, 1.0)), 2)
            if days_to_end is not None
            else None
        )
        long_lockup = bool(days_to_end is not None and days_to_end > 90.0)
        results.append(
            {
                "pair_id": pair.get("id") or f"{slug}:{pf_market_id}",
                "poly_slug": slug,
                "poly_question": poly["question"],
                "predict_market_id": pf_market_id,
                "predict_token_id": pf_token_id,
                "outcome": outcome,
                "verified": verified,
                "end_date": poly.get("end_date"),
                "days_to_end": days_to_end,
                "annualized_roi_pct": annualized_roi,
                "long_lockup": long_lockup,
                "pf_ask": float(q4(pf_ask)),
                "pf_bid": float(q4(pf_bid)) if pf_bid is not None else None,
                "poly_bid": float(q4(poly["best_bid"])),
                "poly_ask": float(q4(poly["best_ask"])),
                "poly_bid_depth_usd": float(poly["bid_depth_usd"]),
                "cross_venue_eval": ev,
            }
        )

    results.sort(
        key=lambda r: (
            0 if r["cross_venue_eval"].get("qualified") else 1,
            0 if not r.get("long_lockup") else 1,
            -float(
                r.get("annualized_roi_pct")
                if r.get("annualized_roi_pct") is not None
                else (r["cross_venue_eval"].get("net_ev_roi_pct") or -999)
            ),
            -float(r["cross_venue_eval"].get("net_ev_roi_pct") or -999),
        )
    )
    return results


_STOPWORDS = frozenset(
    {
        "will", "the", "be", "in", "on", "of", "to", "a", "an", "by", "at", "for",
        "is", "are", "or", "and", "end", "before", "after", "has", "have", "win",
    }
)


def _normalize_numeric_token(token: str) -> str:
    if re.fullmatch(r"\d+\.\d+", token):
        return token.rstrip("0").rstrip(".")
    return token


def _normalize_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", (text or "").lower())
    return {
        _normalize_numeric_token(w)
        for w in words
        if w not in _STOPWORDS and (any(ch.isdigit() for ch in w) or len(w) >= 2)
    }


def _extract_numeric_tokens(text: str) -> set[str]:
    return {
        _normalize_numeric_token(w)
        for w in re.findall(r"\d+(?:\.\d+)?", (text or "").lower())
    }


def discover_unverified_watchlist(
    pf_markets: list[dict[str, Any]],
    poly_markets: list[dict[str, Any]],
    *,
    min_jaccard: float = 0.45,
) -> list[dict[str, Any]]:
    """Suggest potential cross-venue pairs for manual resolution-rule audit (always verified=False)."""
    poly_index = [
        (
            m,
            _normalize_tokens(str(m.get("question") or "")),
            _extract_numeric_tokens(str(m.get("question") or "")),
        )
        for m in poly_markets
        if m.get("question") and m.get("slug")
    ]
    watchlist: list[dict[str, Any]] = []
    for pf in pf_markets:
        pf_q = str(pf.get("question") or pf.get("topicTitle") or "")
        pf_tokens = _normalize_tokens(pf_q)
        if len(pf_tokens) < 3:
            continue
        pf_nums = _extract_numeric_tokens(pf_q)
        best_score = 0.0
        best_poly: dict[str, Any] | None = None
        for pm, pm_tokens, pm_nums in poly_index:
            if not pm_tokens or pf_nums != pm_nums:
                continue
            union = len(pf_tokens | pm_tokens)
            score = len(pf_tokens & pm_tokens) / union if union else 0.0
            if score > best_score:
                best_score = score
                best_poly = pm
        if best_poly is not None and best_score >= min_jaccard:
            watchlist.append(
                {
                    "verified": False,
                    "similarity": round(best_score, 4),
                    "predict_question": pf_q,
                    "predict_market_id": str(pf.get("marketId") or ""),
                    "poly_slug": best_poly.get("slug"),
                    "poly_question": best_poly.get("question"),
                    "poly_liquidity_usd": float(best_poly.get("liquidityNum") or 0),
                }
            )
    watchlist.sort(key=lambda x: (-x["similarity"], -x["poly_liquidity_usd"]))
    return watchlist
