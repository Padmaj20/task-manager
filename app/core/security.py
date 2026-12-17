"""Password hashing and JWT helpers. No database or HTTP code lives here."""
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.core.config import get_settings

# bcrypt only reads the first 72 bytes of a password and bcrypt 5.x raises on more.
# Schemas enforce this limit so users get a clear 422 instead of a 500.
BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    """Return a salted bcrypt hash (the salt is embedded in the result)."""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:  # malformed hash or over-long password: treat as "no match"
        return False


# A real hash of a random password, used to burn the same CPU time when the email
# is unknown. Without it, "unknown email" answers faster than "wrong password",
# which lets an attacker discover which emails are registered.
DUMMY_HASH = hash_password("not-a-real-password")


def create_access_token(user_id: int) -> str:
    """Sign a short-lived JWT. It carries only the user id ('sub') and expiry.

    The role is deliberately NOT in the token: it is read from the database on
    every request, so demoting or disabling a user takes effect immediately
    instead of when their old token expires.
    """
    s = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=s.access_token_expire_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def decode_access_token(token: str) -> int | None:
    """Return the user id if the token is valid and unexpired, else None."""
    s = get_settings()
    try:
        payload = jwt.decode(
            token, s.jwt_secret, algorithms=[s.jwt_algorithm], options={"require": ["exp", "sub"]}
        )
        return int(payload["sub"])
    except (jwt.PyJWTError, ValueError):
        return None
