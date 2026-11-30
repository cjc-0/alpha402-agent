"""Delphi HTTP API client and local idempotency/state ledger."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_BASE_URL = "https://api.delphi.fyi"
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_STATE_PATH = PROJECT_ROOT / "data" / "delphi_miner_state.json"
DEFAULT_ENV_PATH = PROJECT_ROOT / ".env"


def load_delphi_api_key(env_path: Path = DEFAULT_ENV_PATH) -> str:
    """Return DELPHI_API_ACCESS_KEY from environment or local .env file."""
    env_val = os.environ.get("DELPHI_API_ACCESS_KEY", "").strip()
    if env_val:
        return env_val
    if env_path.exists():
        try:
            for line in env_path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                k, v = stripped.split("=", 1)
                if k.strip() == "DELPHI_API_ACCESS_KEY":
                    return v.strip().strip('"').strip("'")
        except OSError:
            pass
    return ""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_idempotency_key(market_id: str, side: str, link: str, quote: str) -> str:
    raw = f"{market_id.strip()}|{side.strip().upper()}|{link.strip()}|{quote.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


class EvidenceStateStore:
    """Tracks submitted evidence to enforce per-market limits and prevent self-cancellation."""

    def __init__(self, path: Path = DEFAULT_STATE_PATH, max_per_market: int = 3) -> None:
        self.path = path
        self.max_per_market = max_per_market
        self.data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"submissions": [], "by_market": {}}
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                loaded.setdefault("submissions", [])
                loaded.setdefault("by_market", {})
                return loaded
        except Exception:
            pass
        return {"submissions": [], "by_market": {}}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def can_submit(self, market_id: str, side: str, idempotency_key: str) -> tuple[bool, str]:
        norm_side = side.strip().upper()
        for sub in self.data["submissions"]:
            if sub.get("idempotency_key") == idempotency_key:
                return False, "duplicate_idempotency_key"

        m_state = self.data["by_market"].get(market_id) or {}
        sides = set(m_state.get("sides") or [])
        if sides and norm_side not in sides:
            return False, "opposing_side_self_cancellation_blocked"
        if int(m_state.get("count") or 0) >= self.max_per_market:
            return False, "max_submissions_per_market_reached"
        return True, "ok"

    def record(self, market_id: str, side: str, idempotency_key: str, response: dict[str, Any]) -> None:
        norm_side = side.strip().upper()
        self.data["submissions"].append(
            {
                "timestamp": _utc_now(),
                "market_id": market_id,
                "side": norm_side,
                "idempotency_key": idempotency_key,
                "status": response.get("status", "submitted"),
            }
        )
        m_state = self.data["by_market"].setdefault(market_id, {"count": 0, "sides": []})
        m_state["count"] = int(m_state.get("count") or 0) + 1
        if norm_side not in m_state["sides"]:
            m_state["sides"].append(norm_side)
        self.save()


def default_http_json(
    method: str,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any] | None = None,
    timeout: int = 15,
) -> dict[str, Any]:
    payload = json.dumps(body).encode("utf-8") if body is not None else None
    req = Request(url, data=payload, headers=headers, method=method.upper())
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class DelphiClient:
    """Minimal stdlib-only client for Delphi Evidence Mining API."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        http_fn: Callable[[str, str, dict[str, str], dict[str, Any] | None], dict[str, Any]] = default_http_json,
    ) -> None:
        self.api_key = (api_key if api_key is not None else load_delphi_api_key()).strip()
        self.base_url = base_url.rstrip("/")
        self.http_fn = http_fn

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        hdrs = {
            "User-Agent": "AgentGuard-Alpha402-DelphiMiner/1.0",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if self.api_key:
            hdrs["Authorization"] = f"Bearer {self.api_key}"
            hdrs["X-API-Key"] = self.api_key
        if extra:
            hdrs.update(extra)
        return hdrs

    def list_markets(self, limit: int = 20) -> dict[str, Any]:
        return self.http_fn("GET", f"{self.base_url}/markets?limit={int(limit)}", self._headers(), None)

    def submit_evidence(
        self,
        *,
        market_id: str,
        side: str,
        note: str,
        link: str,
        quote: str,
        idempotency_key: str | None = None,
        store: EvidenceStateStore | None = None,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise ValueError("DELPHI_API_ACCESS_KEY is required for submission")
        parsed = urlparse((link or "").strip())
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("Evidence link must be a valid https:// URL")
        if not (quote or "").strip():
            raise ValueError("Verbatim quote is required")

        norm_side = side.strip().upper()
        if norm_side not in {"YES", "NO"}:
            raise ValueError("side must be YES or NO")

        idem_key = idempotency_key or make_idempotency_key(market_id, norm_side, link, quote)
        if store is not None:
            ok, reason = store.can_submit(market_id, norm_side, idem_key)
            if not ok:
                return {"submitted": False, "reason": reason, "idempotency_key": idem_key}

        body = {
            "marketId": market_id,
            "side": norm_side,
            "note": note.strip(),
            "link": link.strip(),
            "quote": quote.strip(),
        }
        resp = self.http_fn(
            "POST",
            f"{self.base_url}/evidence",
            self._headers({"Idempotency-Key": idem_key}),
            body,
        )
        if store is not None:
            store.record(market_id, norm_side, idem_key, resp)
        return {"submitted": True, "idempotency_key": idem_key, "response": resp}
