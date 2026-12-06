"""Persistent pre-verified Delphi submission queue drained hourly by an external scheduler."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from delphi_miner.client import (
    PROJECT_ROOT,
    DelphiClient,
    EvidenceStateStore,
    make_idempotency_key,
)
from delphi_miner.grounder import fetch_and_ground_url
from delphi_miner.kl_gate import evaluate_evidence_candidate

DEFAULT_QUEUE_PATH = PROJECT_ROOT / "data" / "delphi_ready_queue.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_queue(path: Path = DEFAULT_QUEUE_PATH) -> dict[str, Any]:
    if not path.exists():
        return {"items": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data
    except Exception:
        pass
    return {"items": []}


def save_queue(queue: dict[str, Any], path: Path = DEFAULT_QUEUE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    queue["updated_at"] = _utc_now()
    path.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def enqueue_candidate(
    *,
    market_address: str,
    side: str,
    url: str,
    quote: str,
    note: str,
    estimated_prob: float,
    cutoff: str = "",
    min_kl_nats: float = 0.01,
    expected_kl: float | None = None,
    question: str = "",
    queue_path: Path = DEFAULT_QUEUE_PATH,
) -> dict[str, Any]:
    """Validate and persist a pre-researched Delphi evidence pack for hourly auto-drain."""
    addr = market_address.strip()
    norm_side = side.strip().upper()
    if norm_side not in {"YES", "NO"}:
        return {"added": False, "reason": "invalid_side"}
    parsed = urlparse((url or "").strip())
    if parsed.scheme != "https" or not parsed.netloc:
        return {"added": False, "reason": "https_url_required"}
    if len((quote or "").strip()) < 24:
        return {"added": False, "reason": "quote_too_short"}
    if not (0.0 < float(estimated_prob) < 1.0):
        return {"added": False, "reason": "invalid_estimated_prob"}

    queue = load_queue(queue_path)
    for item in queue["items"]:
        if str(item.get("market_address") or "").lower() == addr.lower() and item.get("status") in {"pending", "submitted"}:
            return {"added": False, "reason": f"already_{item.get('status')}", "market_address": addr}

    entry = {
        "market_address": addr,
        "question": question.strip(),
        "side": norm_side,
        "url": url.strip(),
        "quote": quote.strip(),
        "note": note.strip(),
        "estimated_prob": float(estimated_prob),
        "min_kl_nats": float(min_kl_nats),
        "expected_kl": float(expected_kl) if expected_kl is not None else None,
        "cutoff": cutoff.strip(),
        "status": "pending",
        "queued_at": _utc_now(),
    }
    queue["items"].append(entry)
    save_queue(queue, queue_path)
    return {"added": True, "market_address": addr, "pending_count": summarize_queue(queue_path)["pending_count"]}


def summarize_queue(queue_path: Path = DEFAULT_QUEUE_PATH) -> dict[str, Any]:
    queue = load_queue(queue_path)
    items = queue.get("items") or []
    counts: dict[str, int] = {}
    pending_addrs: list[str] = []
    for item in items:
        st = str(item.get("status") or "unknown")
        counts[st] = counts.get(st, 0) + 1
        if st == "pending":
            pending_addrs.append(str(item.get("market_address") or ""))
    return {
        "total": len(items),
        "pending_count": counts.get("pending", 0),
        "submitted_count": counts.get("submitted", 0),
        "counts": counts,
        "pending_markets": pending_addrs,
    }


def drain_ready_queue(
    *,
    client: DelphiClient | None = None,
    store: EvidenceStateStore | None = None,
    queue_path: Path = DEFAULT_QUEUE_PATH,
    grounder_fn: Callable[[str, str], dict[str, Any]] = fetch_and_ground_url,
    max_submits: int | None = None,
) -> dict[str, Any]:
    """Re-verify live odds + quote grounding and submit up to hourly quota."""
    queue = load_queue(queue_path)
    pending = [item for item in queue["items"] if item.get("status") == "pending"]
    if not pending:
        return {"status": "empty", "submitted": [], "skipped": [], "pending_remaining": 0}

    cli = client or DelphiClient()
    st = store or EvidenceStateStore()
    limits = cli.get_limits()
    standing = limits.get("standing") or {}
    strikes = int(((standing.get("strikes") or {}).get("inWindow")) or 0)
    restricted = standing.get("restrictedReasons") or []
    if strikes >= 3 or restricted:
        return {
            "status": "risk_guard_blocked",
            "strikes": strikes,
            "restricted": restricted,
            "submitted": [],
            "skipped": [],
            "pending_remaining": len(pending),
        }

    submits_left = int(limits.get("submitsLeftThisHour") or 0)
    if max_submits is not None:
        submits_left = min(submits_left, max(0, int(max_submits)))
    if submits_left <= 0:
        return {
            "status": "no_hourly_quota",
            "submitted": [],
            "skipped": [],
            "pending_remaining": len(pending),
            "submits_left_after": 0,
        }

    open_markets = cli.list_competition_markets(only_open=True)
    open_by_addr = {str(m.get("address") or "").lower(): m for m in open_markets}

    pending.sort(key=lambda x: (str(x.get("cutoff") or "9999"), -float(x.get("expected_kl") or 0.0)))

    submitted: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    dirty = False

    for item in pending:
        if submits_left <= 0:
            break
        addr = str(item.get("market_address") or "").strip()
        mkt = open_by_addr.get(addr.lower())
        if mkt is None:
            item["status"] = "expired_or_closed"
            item["updated_at"] = _utc_now()
            skipped.append({"market_address": addr, "reason": "expired_or_closed"})
            dirty = True
            continue

        live_yes = float((mkt.get("odds") or {}).get("yes") or 0.0)
        try:
            ground = grounder_fn(item["url"], item["quote"])
        except Exception as exc:
            item["last_error"] = f"transient_ground_error: {exc}"
            item["updated_at"] = _utc_now()
            dirty = True
            continue

        if not ground.get("verified"):
            reason = str(ground.get("reason") or "quote_not_grounded")
            item["status"] = f"skipped_{reason}"
            item["updated_at"] = _utc_now()
            skipped.append({"market_address": addr, "reason": reason})
            dirty = True
            continue

        gate = evaluate_evidence_candidate(
            market_prob=live_yes,
            estimated_prob=float(item["estimated_prob"]),
            side=item["side"],
            quote_verified=True,
            min_kl_nats=float(item.get("min_kl_nats") or 0.01),
        )
        if not gate.get("qualified"):
            reason = str(gate.get("reason") or "kl_gate_rejected")
            item["status"] = f"skipped_{reason}"
            item["live_market_prob"] = live_yes
            item["kl_nats"] = gate.get("kl_nats")
            item["updated_at"] = _utc_now()
            skipped.append({"market_address": addr, "reason": reason, "live_yes": live_yes, "kl_nats": gate.get("kl_nats")})
            dirty = True
            continue

        idem_key = make_idempotency_key(addr, item["side"], item["url"], item["quote"])
        can_ok, can_reason = st.can_submit(addr, item["side"], idem_key)
        if not can_ok:
            item["status"] = f"blocked_{can_reason}"
            item["updated_at"] = _utc_now()
            skipped.append({"market_address": addr, "reason": can_reason})
            dirty = True
            continue

        try:
            res = cli.submit_competition_evidence(
                market_address=addr,
                side=item["side"],
                note=item["note"],
                links=[item["url"]],
                quote=item["quote"],
                idempotency_key=idem_key,
                store=st,
            )
        except Exception as exc:
            item["last_error"] = f"submit_error: {exc}"
            item["updated_at"] = _utc_now()
            dirty = True
            continue

        if res.get("submitted"):
            resp = res.get("response") or {}
            sub_id = resp.get("id") or resp.get("submissionId")
            item["status"] = "submitted"
            item["submitted_at"] = _utc_now()
            item["live_market_prob"] = live_yes
            item["kl_nats"] = gate.get("kl_nats")
            item["submission_id"] = sub_id
            submits_left -= 1
            submitted.append(
                {
                    "market_address": addr,
                    "side": item["side"],
                    "live_yes": live_yes,
                    "estimated_prob": item["estimated_prob"],
                    "kl_nats": gate.get("kl_nats"),
                    "submission_id": sub_id,
                }
            )
            dirty = True
        else:
            item["status"] = f"blocked_{res.get('reason', 'submit_rejected')}"
            item["updated_at"] = _utc_now()
            skipped.append({"market_address": addr, "reason": res.get("reason")})
            dirty = True

    if dirty:
        save_queue(queue, queue_path)

    rem = sum(1 for item in queue["items"] if item.get("status") == "pending")
    return {
        "status": "ok",
        "submitted": submitted,
        "skipped": skipped,
        "pending_remaining": rem,
        "submits_left_after": submits_left,
    }
