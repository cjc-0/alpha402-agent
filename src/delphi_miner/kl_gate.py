"""Information-gain (KL-divergence) gate for Delphi Evidence Mining."""

from __future__ import annotations

import math
from typing import Any

DEFAULT_MIN_KL_NATS = 0.005
_EPS = 1e-6


def _clamp_prob(p: float) -> float:
    return max(_EPS, min(1.0 - _EPS, float(p)))


def binary_kl_divergence(p_new: float, p_prior: float) -> float:
    """Compute D_KL(P_new || P_prior) in nats for a binary distribution."""
    p = _clamp_prob(p_new)
    q = _clamp_prob(p_prior)
    return p * math.log(p / q) + (1.0 - p) * math.log((1.0 - p) / (1.0 - q))


def evaluate_evidence_candidate(
    *,
    market_prob: float,
    estimated_prob: float,
    side: str,
    quote_verified: bool,
    min_kl_nats: float = DEFAULT_MIN_KL_NATS,
) -> dict[str, Any]:
    """Fail-closed check ensuring directional alignment, grounded quote, and >= min_kl_nats."""
    norm_side = (side or "").strip().upper()
    if norm_side not in {"YES", "NO"}:
        return {"qualified": False, "reason": "invalid_side", "kl_nats": 0.0}

    if not quote_verified:
        return {"qualified": False, "reason": "quote_not_grounded", "kl_nats": 0.0}

    if norm_side == "YES" and estimated_prob <= market_prob:
        return {"qualified": False, "reason": "side_does_not_raise_yes_prob", "kl_nats": 0.0}
    if norm_side == "NO" and estimated_prob >= market_prob:
        return {"qualified": False, "reason": "side_does_not_lower_yes_prob", "kl_nats": 0.0}

    kl = binary_kl_divergence(estimated_prob, market_prob)
    if kl < min_kl_nats:
        return {
            "qualified": False,
            "reason": "insufficient_kl_information_gain",
            "kl_nats": round(kl, 6),
        }

    return {
        "qualified": True,
        "reason": "ok",
        "side": norm_side,
        "kl_nats": round(kl, 6),
        "prob_shift": round(estimated_prob - market_prob, 6),
    }
