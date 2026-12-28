"""Session tokens are hashed at rest in sessions.json (hardening queue T5).

Passwords were already bcrypt-hashed; session tokens were stored cleartext,
so anyone who could read sessions.json held live login sessions. The file now
stores sha256: digests as keys; raw tokens exist only in memory / the cookie.
Legacy files keyed by raw token migrate on load.
"""
import hashlib
import json
import time

from core import auth


def _digest(token: str) -> str:
    return "sha256:" + hashlib.sha256(token.encode()).hexdigest()


def test_sessions_file_contains_only_token_digests(tmp_path):
    auth_path = str(tmp_path / "auth.json")
    mgr = auth.AuthManager(auth_path)
    assert mgr.create_user("alice", "hunter2", is_admin=True)
    token = mgr.create_session_trusted("alice")
    assert token

    raw = (tmp_path / "sessions.json").read_text(encoding="utf-8")
    on_disk = json.loads(raw)
    assert token not in on_disk
    assert _digest(token) in on_disk
    assert token not in raw


def test_hashed_session_still_validates_and_revokes(tmp_path):
    auth_path = str(tmp_path / "auth.json")
    mgr = auth.AuthManager(auth_path)
    mgr.create_user("alice", "hunter2", is_admin=True)
    token = mgr.create_session_trusted("alice")
    other = mgr.create_session_trusted("alice")

    assert mgr.validate_token(token) is True
    assert mgr.get_username_for_token(token) == "alice"
    assert mgr.validate_token("0" * 64) is False

    revoked = mgr.revoke_user_sessions("alice", except_token=token)
    assert revoked == 1
    assert mgr.validate_token(token) is True
    assert mgr.validate_token(other) is False

    mgr.revoke_token(token)
    assert mgr.validate_token(token) is False
    on_disk = json.loads((tmp_path / "sessions.json").read_text(encoding="utf-8"))
    assert _digest(token) not in on_disk


def test_legacy_cleartext_sessions_file_migrates_on_load(tmp_path):
    auth_path = str(tmp_path / "auth.json")
    mgr = auth.AuthManager(auth_path)
    mgr.create_user("alice", "hunter2", is_admin=True)
    legacy_token = "ab" * 32  # token_hex(32) shape
    (tmp_path / "sessions.json").write_text(
        json.dumps({
            legacy_token: {
                "username": "alice",
                "expiry": time.time() + 3600,
                "owner_created": mgr.get_user_created_stamp("alice"),
            }
        }),
        encoding="utf-8",
    )

    reloaded = auth.AuthManager(auth_path)
    assert reloaded.validate_token(legacy_token) is True

    # Migration re-saves hashed keys immediately (no cleartext left at rest).
    on_disk = json.loads((tmp_path / "sessions.json").read_text(encoding="utf-8"))
    assert legacy_token not in on_disk
    assert _digest(legacy_token) in on_disk
