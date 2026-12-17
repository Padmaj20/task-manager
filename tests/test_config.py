"""Settings validation: the app must refuse to start with missing or weak configuration."""
import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings

GOOD = {"database_url": "postgresql+psycopg://u:p@localhost/db", "jwt_secret": "s" * 32}


def test_valid_settings_load_with_documented_defaults():
    s = Settings(_env_file=None, **GOOD)
    assert s.jwt_algorithm == "HS256"
    assert s.access_token_expire_minutes == 30


def test_secret_shorter_than_32_characters_is_rejected():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{**GOOD, "jwt_secret": "short"})


def test_missing_database_url_is_rejected(monkeypatch):
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, jwt_secret="s" * 32)


def test_missing_secret_is_rejected(monkeypatch):
    monkeypatch.delenv("JWT_SECRET")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=GOOD["database_url"])


@pytest.mark.parametrize("minutes", [0, -5])
def test_token_lifetime_must_be_positive(minutes):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **GOOD, access_token_expire_minutes=minutes)


def test_get_settings_is_cached():
    assert get_settings() is get_settings()


def test_admin_cookie_is_not_secure_by_default():
    # Plain-http local runs and the test client need this to be off.
    assert Settings(_env_file=None, **GOOD).admin_cookie_secure is False


def test_admin_cookie_secure_can_be_turned_on_from_the_environment(monkeypatch):
    monkeypatch.setenv("ADMIN_COOKIE_SECURE", "true")
    assert Settings(_env_file=None, **GOOD).admin_cookie_secure is True
