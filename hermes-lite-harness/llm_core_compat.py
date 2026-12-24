"""Standalone replacement for Odysseus' `src.llm_core` fallback chain.

The app degrades to its own key-pool + fallback chain when litellm is missing.
Standalone there is no llm_core, so this raises a clear error instead: the twin
always talks to providers through `litellm.Router` (see router_client.py).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional


class StandaloneFallbackUnavailable(RuntimeError):
    """Raised when the Odysseus-only degraded path is reached standalone."""


def _unavailable(*_args: Any, **_kwargs: Any):
    raise StandaloneFallbackUnavailable(
        "litellm is required in standalone mode: pip install 'litellm>=1.100.4'"
    )


llm_call_async = _unavailable
llm_call_async_with_fallback = _unavailable
stream_llm_with_fallback = _unavailable
