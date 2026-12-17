"""Password hashing and JWT helpers, tested directly (no web requests)."""
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import jwt

from app.core.config import get_settings
from app.core.security import (
    DUMMY_HASH,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def _encode(payload: dict, secret: str | None = None, algorithm: str = "HS256") -> str:
    return jwt.encode(payload, secret or get_settings().jwt_secret, algorithm=algorithm)


def _future() -> datetime:
    return datetime.now(UTC) + timedelta(minutes=5)


# ---- passwords ----

def test_hash_is_not_the_password_and_verifies():
    hashed = hash_password("correct-horse")
    assert hashed != "correct-horse"
    assert hashed.startswith("$2b$")
    assert verify_password("correct-horse", hashed) is True


def test_wrong_password_does_not_verify():
    assert verify_password("wrong-password", hash_password("correct-horse")) is False


def test_same_password_hashes_differently_each_time_because_of_salt():
    first = hash_password("same-password")
    second = hash_password("same-password")
    assert first != second


def test_malformed_hash_is_treated_as_no_match_not_a_crash():
    assert verify_password("anything", "this-is-not-a-bcrypt-hash") is False


def test_over_long_password_is_treated_as_no_match_not_a_crash():
    assert verify_password("x" * 100, hash_password("short-password")) is False


def test_dummy_hash_never_matches_a_real_password():
    assert verify_password("password-123", DUMMY_HASH) is False


# ---- tokens ----

def test_token_round_trip_returns_the_user_id():
    assert decode_access_token(create_access_token(42)) == 42


def test_token_expires_after_the_configured_minutes():
    payload = jwt.decode(create_access_token(1), options={"verify_signature": False})
    assert payload["exp"] - payload["iat"] == get_settings().access_token_expire_minutes * 60


def test_token_contains_only_subject_and_times_never_a_role():
    payload = jwt.decode(create_access_token(1), options={"verify_signature": False})
    assert set(payload) == {"sub", "iat", "exp"}


def test_token_created_in_the_past_is_expired():
    # Mocking: fake "now" as 2020, so the token that gets created is long expired.
    with patch("app.core.security.datetime") as fake:
        fake.now.return_value = datetime(2020, 1, 1, tzinfo=UTC)
        token = create_access_token(1)
    assert decode_access_token(token) is None


def test_expired_token_is_rejected():
    token = _encode({"sub": "1", "exp": datetime.now(UTC) - timedelta(seconds=1)})
    assert decode_access_token(token) is None


def test_token_signed_with_another_secret_is_rejected():
    assert decode_access_token(_encode({"sub": "1", "exp": _future()}, secret="x" * 40)) is None


def test_token_without_expiry_is_rejected():
    assert decode_access_token(_encode({"sub": "1"})) is None


def test_token_without_subject_is_rejected():
    assert decode_access_token(_encode({"exp": _future()})) is None


def test_token_with_non_numeric_subject_is_rejected():
    assert decode_access_token(_encode({"sub": "not-a-number", "exp": _future()})) is None


def test_unsigned_alg_none_token_is_rejected():
    token = jwt.encode({"sub": "1", "exp": _future()}, key=None, algorithm="none")
    assert decode_access_token(token) is None


def test_garbage_token_is_rejected():
    assert decode_access_token("abc.def.ghi") is None
    assert decode_access_token("") is None
