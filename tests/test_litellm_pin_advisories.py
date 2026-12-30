"""The LiteLLM pin must be a version with no *known* open advisories.

The handoff mandated `litellm>=1.82.9` (skipping the compromised 1.82.7/1.82.8
releases). That floor still admitted 20 advisories, including four critical
ones. This test keeps the floor honest: the newest closed advisory is
GHSA-7hp6-4w63-5g45 (privilege escalation), fixed in 1.100.4, so anything
below that is refused.

No network: the advisory table below is the snapshot taken from the GitHub
advisory database on 2026-12-14, extended 2026-12-30 with
GHSA-237m-2qxv-ww7c (semantic-cache cross-tenant responses, fixed in
1.101.0), which the original snapshot missed — 1.100.4 was therefore NOT
clean, and the safe floor moved to the pinned/tested 1.114.2 (which also
skips every GHSA-7hp6-4w63-5g45 backport window in the 1.101-1.103 lines).
When a new advisory lands, add its range here and update
``src.hermes_pacer.LITELLM_MIN_VERSION``.
"""
from __future__ import annotations

import re

from src.hermes_pacer import (
    LITELLM_COMPROMISED,
    LITELLM_MIN_SAFE_VERSION,
    LITELLM_MIN_VERSION,
    litellm_version_ok,
)

# (ghsa_id, fixed_in, vulnerable_ranges) — ranges as published, comma = AND.
ADVISORIES = [
    ("GHSA-g5ff-637f-6q2m", "1.95.0", ["< 1.95.0"]),
    ("GHSA-hhww-mrg2-969h", "1.85.0", [">= 1.65.5, < 1.85.0"]),
    ("GHSA-7hp6-4w63-5g45", "1.100.4",
     [">= 1.91.0, < 1.100.4", ">= 1.101.0, < 1.101.3",
      ">= 1.102.0, < 1.102.2", ">= 1.103.0, < 1.103.1"]),
    ("GHSA-237m-2qxv-ww7c", "1.101.0", [">= 1.90.0, < 1.101.0"]),
    ("GHSA-3cv6-jpf6-8222", "1.96.2", ["< 1.88.6", ">= 1.89.0, < 1.89.7"]),
    ("GHSA-hx8v-g79f-8w5f", "1.83.8", ["<= 1.83.8"]),
    ("GHSA-6wvf-77m9-58rm", "1.83.7", ["< 1.83.7"]),
    ("GHSA-7488-6r32-c95q", "1.84.0", ["< 1.84.0"]),
    ("GHSA-4g5m-c9r5-49xf", "1.83.10", ["< 1.83.10"]),
    ("GHSA-5jmr-gcrj-2c9q", "1.83.7", ["< 1.83.7"]),
    ("GHSA-72m8-9m7m-h278", "1.82.0", ["< 1.82.0"]),
    ("GHSA-m2v5-74w2-qhcj", "1.82.2", ["<= 1.82.2"]),
    ("GHSA-c693-x898-5g4h", "1.82.2", ["<= 1.82.2"]),
    ("GHSA-p897-vf7j-f5h8", "1.82.5", ["<= 1.82.5"]),
]


def _ver(text: str) -> tuple:
    match = re.match(r"(\d+)\.(\d+)\.(\d+)(?:rc(\d+))?", text.strip())
    assert match, f"unparsable version {text!r}"
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)),
            int(match.group(4) or 0))


def _affected(version: str, ranges) -> bool:
    current = _ver(version)
    for spec in ranges:
        in_range = True
        for part in [p.strip() for p in spec.split(",")]:
            op, _, bound = part.partition(" ")
            other = _ver(bound)
            in_range = in_range and {
                "<": current < other, "<=": current <= other,
                ">": current > other, ">=": current >= other,
            }[op]
        if in_range:
            return True
    return False


def test_documented_floor_is_still_unsafe():
    """The handoff's 1.82.9 floor is what we are *raising above* — prove why."""
    open_ones = [ghsa for ghsa, _fixed, ranges in ADVISORIES
                 if _affected(LITELLM_MIN_VERSION, ranges)]
    assert open_ones, (
        "the advisory table says 1.82.9 is clean now — re-check the handoff's "
        "rationale and this file"
    )
    assert not litellm_version_ok(LITELLM_MIN_VERSION)


def test_effective_floor_has_no_known_advisories():
    open_ones = [ghsa for ghsa, _fixed, ranges in ADVISORIES
                 if _affected(LITELLM_MIN_SAFE_VERSION, ranges)]
    assert not open_ones, (
        f"LITELLM_MIN_SAFE_VERSION={LITELLM_MIN_SAFE_VERSION} still admits "
        f"{open_ones}; raise it to the newest fixed version"
    )


def test_min_safe_version_is_the_newest_fix():
    fixes = sorted(_ver(fixed) for _ghsa, fixed, _ranges in ADVISORIES)
    assert _ver(LITELLM_MIN_SAFE_VERSION) >= fixes[-1]


def test_pin_rejects_compromised_and_old_versions():
    assert litellm_version_ok(LITELLM_MIN_SAFE_VERSION)
    assert litellm_version_ok("1.114.2")
    assert litellm_version_ok("1.116.0")
    for bad in LITELLM_COMPROMISED:
        assert not litellm_version_ok(bad)
    # 1.100.4 was the old floor: still inside GHSA-237m's range. 1.101.0 /
    # 1.102.0 / 1.103.0 sit inside GHSA-7hp6 backport windows. 1.113.4 predates
    # the pinned floor (requirements.txt / hermes-lite-harness: >=1.114.2).
    for old in ("1.80.0", "1.82.0", "1.88.6", "1.96.2", "1.100.3", "1.100.4",
                "1.101.0", "1.102.0", "1.103.0", "1.113.4"):
        assert not litellm_version_ok(old), old
    assert not litellm_version_ok(None)


def test_requirements_and_standalone_pin_agree():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    floor = _ver(LITELLM_MIN_SAFE_VERSION)
    for rel in ("requirements.txt", "hermes-lite-harness/requirements.txt"):
        text = (root / rel).read_text(encoding="utf-8")
        # Semantic floor check: Dependabot may raise the pin above the safe
        # floor (it did: >=1.114.2); only a floor below the safe version fails.
        m = re.search(r"^litellm>=([^\s#]+)", text, re.MULTILINE)
        assert m, f"{rel} must pin litellm>={LITELLM_MIN_SAFE_VERSION}"
        assert _ver(m.group(1)) >= floor, (
            f"{rel} pins litellm>={m.group(1)} below safe floor {LITELLM_MIN_SAFE_VERSION}"
        )
        for bad in ("1.82.7", "1.82.8"):
            assert f">={bad}" not in text and f"=={bad}" not in text


def test_docs_and_config_mention_the_safe_floor():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for rel in ("docs/HERMES_HARNESS.md", "hermes-lite-harness/README.md"):
        text = (root / rel).read_text(encoding="utf-8")
        assert LITELLM_MIN_SAFE_VERSION in text, f"{rel} must state the safe floor"
