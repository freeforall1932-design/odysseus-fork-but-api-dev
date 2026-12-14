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
_PHONE_RE = _PATTERNS[7]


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


def scrub_messages(messages: List[Dict], *, include_phone: bool = False) -> Tuple[List[Dict], Dict[str, int]]:
    """Scrub every string value in OpenAI-style messages."""
    total: Dict[str, int] = {}
    cleaned: List[Dict] = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            cleaned.append(msg)
            continue
        new_msg = dict(msg)
        for key, value in list(new_msg.items()):
            if isinstance(value, str):
                scrubbed, counts = scrub_text(value, include_phone=include_phone)
                new_msg[key] = scrubbed
                for k, v in counts.items():
                    total[k] = total.get(k, 0) + v
            elif isinstance(value, list):
                new_parts = []
                for part in value:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        scrubbed, counts = scrub_text(part["text"], include_phone=include_phone)
                        new_part = dict(part)
                        new_part["text"] = scrubbed
                        new_parts.append(new_part)
                        for k, v in counts.items():
                            total[k] = total.get(k, 0) + v
                    else:
                        new_parts.append(part)
                new_msg[key] = new_parts
        cleaned.append(new_msg)
    return cleaned, total


def contains_pii(text: str) -> bool:
    """True when scrubbing would change the text (for tests / warnings)."""
    scrubbed, _ = scrub_text(text or "")
    return scrubbed != (text or "")
