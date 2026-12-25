"""Audit A-3: remote first-run setup must be refused by default.

POST /api/auth/setup is unauthenticated by design (on a fresh install
there is nobody to log in as), so without a gate the first remote caller
becomes the admin. ``_setup_permitted`` admits only direct loopback
requests, a host-provisioned bootstrap secret header, or an explicit
operator opt-in.
"""
from types import SimpleNamespace

import pytest

from routes.auth_routes import _setup_permitted


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("ODYSSEUS_SETUP_TOKEN", raising=False)
    monkeypatch.delenv("ODYSSEUS_ALLOW_REMOTE_SETUP", raising=False)


def _request(host="127.0.0.1", headers=None):
    return SimpleNamespace(
        client=SimpleNamespace(host=host) if host is not None else None,
        headers=headers or {},
        base_url="http://testserver/",
    )


def test_direct_loopback_is_permitted():
    assert _setup_permitted(_request("127.0.0.1"))
    assert _setup_permitted(_request("::1"))


def test_remote_is_refused_by_default():
    assert not _setup_permitted(_request("203.0.113.9"))
    assert not _setup_permitted(_request("198.51.100.23", {"x-setup-token": "anything"}))
    assert not _setup_permitted(_request(None))


def test_proxy_forwarded_loopback_is_not_direct():
    # A loopback client carrying forwarding headers arrived via a proxy:
    # its real origin is unknown, so loopback trust must not apply.
    assert not _setup_permitted(_request("127.0.0.1", {"x-forwarded-for": "203.0.113.9"}))
    assert not _setup_permitted(_request("127.0.0.1", {"sec-fetch-site": "cross-site"}))


def test_bootstrap_token_admits_remote_setup(monkeypatch):
    monkeypatch.setenv("ODYSSEUS_SETUP_TOKEN", "s3cr3t-bootstrap")
    assert _setup_permitted(_request("203.0.113.9", {"x-setup-token": "s3cr3t-bootstrap"}))
    assert not _setup_permitted(_request("203.0.113.9", {"x-setup-token": "wrong"}))
    assert not _setup_permitted(_request("203.0.113.9"))
    # The token also rescues a proxy-forwarded request.
    assert _setup_permitted(_request(
        "127.0.0.1",
        {"x-forwarded-for": "203.0.113.9", "x-setup-token": "s3cr3t-bootstrap"},
    ))


def test_remote_setup_opt_in(monkeypatch):
    monkeypatch.setenv("ODYSSEUS_ALLOW_REMOTE_SETUP", "1")
    assert _setup_permitted(_request("203.0.113.9"))
    monkeypatch.setenv("ODYSSEUS_ALLOW_REMOTE_SETUP", "0")
    assert not _setup_permitted(_request("203.0.113.9"))
    monkeypatch.setenv("ODYSSEUS_ALLOW_REMOTE_SETUP", "")
    assert not _setup_permitted(_request("203.0.113.9"))
