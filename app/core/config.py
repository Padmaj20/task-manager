"""Application settings, read from environment variables / a local .env file.

Why this exists: secrets and per-environment values (database URL, JWT key)
must not be hard-coded. Docker, Kubernetes and CI will each supply these
differently later, and this one class is the single place the app reads them.
"""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # No defaults for DATABASE_URL / JWT_SECRET on purpose: if they are missing
    # the app refuses to start, instead of silently running with a weak key.
    database_url: str
    jwt_secret: str = Field(min_length=32)
    # ASSUMES: HS256 (one shared secret signs and verifies). Breaks if another
    # service must verify tokens without knowing the secret (then use RS256).
    jwt_algorithm: str = "HS256"
    # ASSUMES: 30-minute tokens, no refresh tokens. Users re-login after expiry.
    access_token_expire_minutes: int = Field(default=30, gt=0)
    # ASSUMES: off by default so plain-http local runs and the test client work.
    # Set ADMIN_COOKIE_SECURE=true when the app is served over HTTPS (behind
    # Nginx). If it is true but you open the admin panel over plain http, the
    # browser drops the cookie and admin login silently fails.
    admin_cookie_secure: bool = False

    # Reads .env locally; real environment variables override it (Docker/K8s).
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    """Build settings once and reuse them (parsing .env on every request is wasteful)."""
    return Settings()  # type: ignore[call-arg]  # values come from the environment
