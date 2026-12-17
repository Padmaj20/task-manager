"""Smoke tests: prove the test setup itself works before real tests rely on it."""
from sqlalchemy import func, select

from app.db import engine
from app.models.user import Role, User


def test_health_endpoint_returns_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_tests_use_a_test_database_never_the_real_one():
    assert engine.url.database.endswith("_test")


def test_every_test_starts_with_empty_tables(db):
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_ids_restart_at_one_for_each_test(alice):
    # Only true if the previous tests' rows were truncated AND the id counter reset.
    assert alice.id == 1


def test_make_user_stores_a_hashed_password_and_role(db, manager):
    row = db.get(User, manager.id)
    assert row.role == Role.MANAGER
    assert row.hashed_password != manager.password
    assert row.hashed_password.startswith("$2b$")


def test_auth_fixture_produces_a_working_token(client, auth, alice):
    response = client.get("/users/me", headers=auth(alice))
    assert response.status_code == 200
    assert response.json()["email"] == "alice@example.com"
