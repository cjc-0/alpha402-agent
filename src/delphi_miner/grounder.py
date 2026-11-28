"""Verbatim quote grounding gate for Delphi Evidence Mining (stdlib only)."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript"} and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data.strip():
            self._chunks.append(data.strip())

    def text(self) -> str:
        return " ".join(self._chunks)


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def extract_visible_text(html_or_text: str) -> str:
    parser = _TextExtractor()
    parser.feed(html_or_text or "")
    parser.close()
    extracted = normalize_whitespace(parser.text())
    return extracted if extracted else normalize_whitespace(html_or_text)


def verify_verbatim_quote(quote: str, source_text: str, min_chars: int = 24) -> dict[str, Any]:
    """Verify quote appears verbatim (after whitespace normalization) in source_text."""
    norm_quote = normalize_whitespace(quote)
    norm_source = normalize_whitespace(source_text)
    if len(norm_quote) < min_chars:
        return {
            "verified": False,
            "reason": f"quote_too_short(<{min_chars})",
            "quote_length": len(norm_quote),
        }
    if norm_quote in norm_source:
        return {
            "verified": True,
            "reason": "exact_verbatim_match",
            "quote_length": len(norm_quote),
        }
    return {
        "verified": False,
        "reason": "quote_not_found_verbatim",
        "quote_length": len(norm_quote),
    }


def default_fetch_text(url: str, timeout: int = 15) -> str:
    req = Request(
        url,
        headers={
            "User-Agent": "AgentGuard-Alpha402-DelphiMiner/1.0 (+https://api.windleaf.eu.cc)",
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_and_ground_url(
    url: str,
    quote: str,
    *,
    fetcher: Callable[[str], str] = default_fetch_text,
    min_chars: int = 24,
) -> dict[str, Any]:
    """Fetch an https:// URL and verify a quote appears verbatim in its visible text."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme != "https" or not parsed.netloc:
        return {"verified": False, "reason": "https_url_required", "url": url}
    raw = fetcher(url)
    visible = extract_visible_text(raw)
    res = verify_verbatim_quote(quote, visible, min_chars=min_chars)
    res["url"] = url
    return res
