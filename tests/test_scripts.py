"""scripts/create_admin.py: the one-time command that makes the first admin."""
import sys

import pytest
from sqlalchemy import select

from app.core.security import verify_password
from app.models.user import Role, User
from scripts import create_admin


def _run(monkeypatch, email, name, *passwords):
    """Run the script as if typed on the command line, answering the hidden prompts in order."""
    answers = iter(passwords)
    monkeypatch.setattr(sys, "argv", ["create_admin", email, name])
    monkeypatch.setattr(create_admin.getpass, "getpass", lambda prompt="": next(answers))
    return create_admin.main()


def _find(db, email):
    db.expire_all()
    return db.scalar(select(User).where(User.email == email))


def test_creates_an_admin_with_a_hashed_password(monkeypatch, db, capsys):
    assert _run(monkeypatch, "boss@example.com", "The Boss", "boss-password", "boss-password") == 0
    row = _find(db, "boss@example.com")
    assert row.role == Role.ADMIN and row.is_active and row.full_name == "The Boss"
    assert verify_password("boss-password", row.hashed_password)
    assert "boss@example.com created" in capsys.readouterr().out


def test_email_is_lowercased(monkeypatch, db):
    assert _run(monkeypatch, "Boss@Example.COM", "Boss", "boss-password", "boss-password") == 0
    assert _find(db, "boss@example.com") is not None


def test_the_created_admin_can_log_in(monkeypatch, client):
    _run(monkeypatch, "boss@example.com", "Boss", "boss-password", "boss-password")
    response = client.post("/auth/login", data={"username": "boss@example.com", "password": "boss-password"})
    assert response.status_code == 200


def test_mismatched_passwords_create_nothing(monkeypatch, db, capsys):
    assert _run(monkeypatch, "boss@example.com", "Boss", "boss-password", "different-password") == 1
    assert _find(db, "boss@example.com") is None
    assert "do not match" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("email", "password"),
    [("not-an-email", "boss-password"), ("boss@example.com", "short"), ("boss@example.com", "x" * 73)],
)
def test_invalid_input_is_rejected_with_exit_code_1(monkeypatch, db, email, password):
    assert _run(monkeypatch, email, "Boss", password, password) == 1
    assert db.scalar(select(User).where(User.role == Role.ADMIN)) is None


def test_existing_email_is_refused_and_nothing_changes(monkeypatch, db, alice, capsys):
    before = _find(db, alice.email).hashed_password
    assert _run(monkeypatch, alice.email, "Imposter", "imposter-pass", "imposter-pass") == 1
    row = _find(db, alice.email)
    assert row.role == Role.USER and row.hashed_password == before
    assert "already exists" in capsys.readouterr().err
