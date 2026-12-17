"""User routes: /users/me, GET /users, POST /users, plus how tokens are judged."""
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import verify_password
from app.models.user import Role, User


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------- who is calling?

def test_no_token_is_401(client):
    response = client.get("/users/me")
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


def test_garbage_token_is_401(client):
    assert client.get("/users/me", headers=_bearer("abc.def.ghi")).status_code == 401


def test_expired_token_is_401(client, alice):
    token = jwt.encode(
        {"sub": str(alice.id), "exp": datetime.now(UTC) - timedelta(seconds=1)},
        get_settings().jwt_secret, algorithm="HS256",
    )
    assert client.get("/users/me", headers=_bearer(token)).status_code == 401


def test_token_for_a_deleted_user_is_401(client, auth, alice, db):
    headers = auth(alice)
    db.delete(db.get(User, alice.id))
    db.commit()
    assert client.get("/users/me", headers=headers).status_code == 401


def test_token_of_a_disabled_user_is_refused_immediately(client, auth, alice, db):
    headers = auth(alice)
    assert client.get("/users/me", headers=headers).status_code == 200
    db.get(User, alice.id).is_active = False
    db.commit()
    response = client.get("/users/me", headers=headers)
    assert response.status_code == 403
    assert response.json() == {"detail": "Account is disabled"}


def test_role_change_applies_to_the_old_token_at_once(client, auth, manager, db):
    # The role is read from the database each request, not copied into the token.
    headers = auth(manager)
    assert client.get("/users", headers=headers).status_code == 200
    db.get(User, manager.id).role = Role.USER
    db.commit()
    assert client.get("/users", headers=headers).status_code == 403


# ---------------------------------------------------------------- GET /users/me

def test_me_returns_own_profile_without_secrets(client, auth, alice):
    response = client.get("/users/me", headers=auth(alice))
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == alice.email
    assert body["role"] == "user"
    assert body["is_active"] is True
    assert "hashed_password" not in body and "password" not in body


# ---------------------------------------------------------------- PATCH /users/me

def test_user_can_change_own_name_and_it_is_trimmed(client, auth, alice):
    response = client.patch("/users/me", headers=auth(alice), json={"full_name": "  New Name  "})
    assert response.status_code == 200
    assert response.json()["full_name"] == "New Name"


@pytest.mark.parametrize("body", [{}, {"full_name": ""}, {"full_name": "   "}, {"full_name": "x" * 101}])
def test_invalid_profile_updates_are_422(client, auth, alice, body):
    assert client.patch("/users/me", headers=auth(alice), json=body).status_code == 422


def test_new_password_without_current_password_is_422(client, auth, alice):
    response = client.patch("/users/me", headers=auth(alice), json={"new_password": "another-password"})
    assert response.status_code == 422


def test_wrong_current_password_is_400_and_changes_nothing(client, auth, alice, db):
    before = db.get(User, alice.id).hashed_password
    response = client.patch(
        "/users/me", headers=auth(alice),
        json={"current_password": "not-my-password", "new_password": "another-password"},
    )
    assert response.status_code == 400
    db.expire_all()
    assert db.get(User, alice.id).hashed_password == before


def test_password_change_works_and_old_password_stops_working(client, auth, alice):
    response = client.patch(
        "/users/me", headers=auth(alice),
        json={"current_password": alice.password, "new_password": "another-password"},
    )
    assert response.status_code == 200
    assert client.post("/auth/login", data={"username": alice.email, "password": alice.password}).status_code == 401
    assert client.post("/auth/login", data={"username": alice.email, "password": "another-password"}).status_code == 200


@pytest.mark.parametrize("new_password", ["short", "x" * 73])
def test_new_password_length_limits_are_422(client, auth, alice, new_password):
    response = client.patch(
        "/users/me", headers=auth(alice),
        json={"current_password": alice.password, "new_password": new_password},
    )
    assert response.status_code == 422


def test_role_and_email_cannot_be_changed_through_the_profile(client, auth, alice, db):
    response = client.patch(
        "/users/me", headers=auth(alice),
        json={"full_name": "Alice B", "role": "admin", "email": "hacker@example.com", "is_active": False},
    )
    assert response.status_code == 200  # unknown fields are ignored, the valid one applied
    db.expire_all()
    row = db.get(User, alice.id)
    assert (row.role, row.email, row.is_active, row.full_name) == (Role.USER, alice.email, True, "Alice B")


# ---------------------------------------------------------------- GET /users

def test_listing_users_needs_a_token(client):
    assert client.get("/users").status_code == 401


def test_normal_user_cannot_list_users(client, auth, alice):
    assert client.get("/users", headers=auth(alice)).status_code == 403


@pytest.mark.parametrize("actor", ["manager", "admin"])
def test_manager_and_admin_see_every_user_without_hashes(client, auth, request, actor, alice, bob):
    user = request.getfixturevalue(actor)
    response = client.get("/users", headers=auth(user))
    assert response.status_code == 200
    emails = {u["email"] for u in response.json()}
    assert {alice.email, bob.email, user.email} <= emails
    assert "hashed_password" not in response.text and "$2b$" not in response.text


def test_users_are_listed_in_id_order(client, auth, manager, alice, bob):
    ids = [u["id"] for u in client.get("/users", headers=auth(manager)).json()]
    assert ids == sorted(ids)


def test_filter_users_by_role_and_active(client, auth, manager, alice, make_user):
    make_user("off@example.com", is_active=False)
    headers = auth(manager)
    only_managers = client.get("/users", headers=headers, params={"role": "manager"}).json()
    assert [u["email"] for u in only_managers] == [manager.email]
    active_users = client.get("/users", headers=headers, params={"role": "user", "is_active": True}).json()
    assert [u["email"] for u in active_users] == [alice.email]
    disabled = client.get("/users", headers=headers, params={"is_active": False}).json()
    assert [u["email"] for u in disabled] == ["off@example.com"]


def test_user_listing_paging(client, auth, manager, alice, bob):
    headers = auth(manager)
    page1 = client.get("/users", headers=headers, params={"limit": 2}).json()
    page2 = client.get("/users", headers=headers, params={"limit": 2, "offset": 2}).json()
    assert len(page1) == 2 and len(page2) == 1
    assert not {u["id"] for u in page1} & {u["id"] for u in page2}


@pytest.mark.parametrize("params", [{"role": "boss"}, {"limit": 0}, {"limit": 101}, {"offset": -1}])
def test_invalid_listing_params_are_422(client, auth, manager, params):
    assert client.get("/users", headers=auth(manager), params=params).status_code == 422


# ---------------------------------------------------------------- POST /users

NEW_USER = {"email": "new@example.com", "full_name": "New Person", "password": "password-123"}


def test_admin_creates_a_user_with_default_role_user(client, auth, admin, db):
    response = client.post("/users", headers=auth(admin), json=NEW_USER)
    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "user" and body["is_active"] is True
    assert "hashed_password" not in body
    row = db.scalar(select(User).where(User.email == "new@example.com"))
    assert row.hashed_password.startswith("$2b$")
    assert verify_password("password-123", row.hashed_password)


@pytest.mark.parametrize("role", ["user", "manager", "admin"])
def test_admin_can_create_every_role_and_the_account_can_log_in(client, auth, admin, role):
    response = client.post("/users", headers=auth(admin), json={**NEW_USER, "role": role})
    assert response.status_code == 201
    assert response.json()["role"] == role
    login = client.post("/auth/login", data={"username": NEW_USER["email"], "password": NEW_USER["password"]})
    assert login.status_code == 200


def test_email_is_lowercased_and_duplicates_are_409_whatever_the_case(client, auth, admin):
    first = client.post("/users", headers=auth(admin), json={**NEW_USER, "email": "Mixed.Case@Example.com"})
    assert first.status_code == 201
    assert first.json()["email"] == "mixed.case@example.com"
    again = client.post("/users", headers=auth(admin), json={**NEW_USER, "email": "MIXED.CASE@example.com"})
    assert again.status_code == 409
    assert again.json() == {"detail": "Email already registered"}


@pytest.mark.parametrize("actor", ["manager", "alice"])
def test_only_admins_can_create_users(client, auth, request, actor):
    user = request.getfixturevalue(actor)
    assert client.post("/users", headers=auth(user), json=NEW_USER).status_code == 403


def test_creating_a_user_needs_a_token(client):
    assert client.post("/users", json=NEW_USER).status_code == 401


@pytest.mark.parametrize(
    "change",
    [
        {"role": "boss"},
        {"password": "short"},
        {"password": "x" * 73},
        {"email": "not-an-email"},
        {"full_name": "   "},
        {"full_name": ""},
    ],
)
def test_invalid_new_user_data_is_422(client, auth, admin, change):
    assert client.post("/users", headers=auth(admin), json={**NEW_USER, **change}).status_code == 422
