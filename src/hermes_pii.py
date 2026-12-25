"""Pre-dispatch PII scrubber — never send secrets to free endpoints.

Both NVIDIA Trial and OpenRouter ``:free`` endpoints may log/train on
inputs. This module is an *optional* hook the router/harness calls before
every external dispatch. It is regex-based (no NER model download — the
4 GB RTX 3050 Ti box stays lightweight) and deliberately conservative:
better to redact a false positive than to leak a credential.

Enabled by default for ``:free`` deployments; disable with
``HERMES_PII_SCRUB=0`` for trusted paid endpoints. Every redaction is
counted (never logged with the original value).
"""

from __future__ import annotations

import os
import re
from typing import Dict, List, Tuple

# Order matters: most specific first.
_PATTERNS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[PRIVATE_KEY]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[TOKEN]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-+/=]{8,}"), "[TOKEN]"),
    (re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s/:@]+:[^\s/@]+@"), "[CREDENTIAL_URL]"),
    (re.compile(r"\b(?:nvapi|sk-or-v1|sk-ant|sk-proj|sk|gsk|AIza|xai|hf|csk)[-_][A-Za-z0-9\-_]{8,}\b"), "[API_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9\-_]{16,}\b"), "[API_KEY]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[GITHUB_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[AWS_KEY]"),
    (re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b"), "[SECRET]"),  # long base64-ish blobs
    (re.compile(r"(?i)\b(?:password|passwd|pwd|secret|token|api[_-]?key)\s*[:=]\s*\S+"), "[CREDENTIAL]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[EMAIL]"),
    (re.compile(r"\b(?:\+?\d[\d\s\-]{7,}\d)\b"), "[PHONE]"),  # loose; only when scrub on
    (re.compile(r"\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b"), "[CARD]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN]"),
]

# Phone pattern is noisy; keep it opt-in via env (default off).
# By replacement label, not index: pattern order changes must not silently
# repoint the phone gate (an off-by-N here once made AWS keys the "phone"
# pattern and enabled loose phone matching by default).
_PHONE_RE = next(rx for rx, repl in _PATTERNS if repl == "[PHONE]")


def scrub_enabled() -> bool:
    """True unless ``HERMES_PII_SCRUB=0/false/no/off``."""
    return (os.environ.get("HERMES_PII_SCRUB", "1") or "").strip().lower() not in {"0", "false", "no", "off"}


def scrub_text(text: str, *, include_phone: bool = False) -> Tuple[str, Dict[str, int]]:
    """Return ``(scrubbed, counts)``. Never raises; never logs originals."""
    if not isinstance(text, str) or not text:
        return text, {}
    counts: Dict[str, int] = {}
    out = text
    for rx, repl in _PATTERNS:
        if rx is _PHONE_RE and not include_phone:
            continue
        def _sub(m, _repl=repl):
            counts[_repl] = counts.get(_repl, 0) + 1
            return _repl
        out = rx.sub(_sub, out)
    return out, counts


def _scrub_value(value, counts: Dict[str, int], *, include_phone: bool):
    """Recursively scrub every string leaf of a message value.

    The previous implementation only handled top-level string values and
    list parts carrying a ``text`` field, so secrets nested in tool-call
    arguments (``tool_calls[].function.arguments``), ``image_url`` URLs, or
    any deeper dict/list structure passed through untouched — a bypass of
    the scrubber's whole purpose. Dict keys are scrubbed too (they are
    strings in the payload), structure and non-string leaves are preserved.
    """
    if isinstance(value, str):
        scrubbed, found = scrub_text(value, include_phone=include_phone)
        for k, v in found.items():
            counts[k] = counts.get(k, 0) + v
        return scrubbed
    if isinstance(value, dict):
        return {
            _scrub_value(k, counts, include_phone=include_phone) if isinstance(k, str) else k:
                _scrub_value(v, counts, include_phone=include_phone)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub_value(item, counts, include_phone=include_phone) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub_value(item, counts, include_phone=include_phone) for item in value)
    return value


def scrub_messages(messages: List[Dict], *, include_phone: bool = False) -> Tuple[List[Dict], Dict[str, int]]:
    """Scrub every string value in OpenAI-style messages, at any depth."""
    total: Dict[str, int] = {}
    cleaned: List[Dict] = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            cleaned.append(msg)
            continue
        cleaned.append(_scrub_value(msg, total, include_phone=include_phone))
    return cleaned, total


def contains_pii(text: str) -> bool:
    """True when scrubbing would change the text (for tests / warnings)."""
    scrubbed, _ = scrub_text(text or "")
    return scrubbed != (text or "")
