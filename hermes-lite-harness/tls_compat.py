"""TLS verification shim for the standalone harness.

Odysseus lets the operator relax TLS verification through `src.tls_overrides`.
Standalone, we honour the same two environment variables directly.
"""
from __future__ import annotations

import os
import ssl


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def llm_verify():
    """Return the `verify=` value for httpx: a CA bundle path, or True/False."""
    ca_bundle = os.environ.get("LLM_CA_BUNDLE") or os.environ.get("SSL_CERT_FILE")
    if ca_bundle and not _truthy(os.environ.get("LLM_INSECURE_SKIP_VERIFY")):
        return ca_bundle
    if _truthy(os.environ.get("LLM_INSECURE_SKIP_VERIFY")):
        return False
    return ssl.create_default_context()
