"""The /admin panel (SQLAdmin). Uses a client that does not follow redirects."""
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models.user import Role, User


def _form(email, role="user", name="Test Person", active=True, password=""):
    data = {"email": email, "full_name": name, "role": role, "new_password": password}
    if active:  # an HTML checkbox is sent only when ticked
        data["is_active"] = "y"
    return data


def _get_user(db, email):
    db.expire_all()
    return db.scalar(select(User).where(User.email == email))


# ================================================================ logging in

def test_anonymous_visitors_are_redirected_to_the_login_page(panel):
    response = panel.get("/admin/user/list")
    assert response.status_code == 302
    assert response.headers["location"].endswith("/admin/login")


def test_login_page_is_shown(panel):
    assert panel.get("/admin/login").status_code == 200


def test_admin_can_log_in_and_see_the_panel(panel, admin):
    assert panel.post("/admin/login", data={"username": admin.email, "password": admin.password}).status_code == 302
    assert panel.get("/admin/").status_code == 200
    assert panel.get("/admin/user/list").status_code == 200


def test_login_ignores_email_case(panel, admin):
    response = panel.post("/admin/login", data={"username": admin.email.upper(), "password": admin.password})
    assert response.status_code == 302


def test_wrong_password_is_refused(panel, admin):
    assert panel.post("/admin/login", data={"username": admin.email, "password": "nope-nope-1"}).status_code == 400


def test_unknown_email_is_refused(panel):
    response = panel.post("/admin/login", data={"username": "ghost@example.com", "password": "password-123"})
    assert response.status_code == 400


@pytest.mark.parametrize("actor", ["manager", "alice"])
def test_non_admins_cannot_log_in_even_with_the_right_password(panel, request, actor):
    user = request.getfixturevalue(actor)
    assert panel.post("/admin/login", data={"username": user.email, "password": user.password}).status_code == 400
    assert panel.get("/admin/user/list").status_code == 302


def test_disabled_admin_cannot_log_in(panel, make_user):
    off = make_user("off-admin@example.com", Role.ADMIN, is_active=False)
    assert panel.post("/admin/login", data={"username": off.email, "password": off.password}).status_code == 400


def test_logout_ends_the_session(admin_panel):
    assert admin_panel.get("/admin/user/list").status_code == 200
    assert admin_panel.get("/admin/logout").status_code == 302
    assert admin_panel.get("/admin/user/list").status_code == 302


def test_demoted_admin_is_locked_out_on_the_next_request(admin_panel, admin, db):
    assert admin_panel.get("/admin/user/list").status_code == 200
    db.get(User, admin.id).role = Role.USER
    db.commit()
    assert admin_panel.get("/admin/user/list").status_code == 302


def test_disabled_admin_is_locked_out_on_the_next_request(admin_panel, admin, db):
    db.get(User, admin.id).is_active = False
    db.commit()
    assert admin_panel.get("/admin/user/list").status_code == 302


def test_deleted_admin_is_locked_out(admin_panel, admin, db):
    db.delete(db.get(User, admin.id))
    db.commit()
    assert admin_panel.get("/admin/user/list").status_code == 302


# ================================================================ viewing

def test_user_list_never_shows_password_hashes(admin_panel, alice):
    page = admin_panel.get("/admin/user/list")
    assert alice.email in page.text
    assert "$2b$" not in page.text and "hashed_password" not in page.text


def test_user_details_never_show_the_hash(admin_panel, alice):
    page = admin_panel.get(f"/admin/user/details/{alice.id}")
    assert page.status_code == 200
    assert alice.email in page.text
    assert "$2b$" not in page.text and "hashed_password" not in page.text


def test_user_list_search(admin_panel, alice, bob):
    page = admin_panel.get("/admin/user/list", params={"search": "alice"})
    assert alice.email in page.text and bob.email not in page.text


def test_details_of_a_missing_user_is_404(admin_panel):
    assert admin_panel.get("/admin/user/details/999999").status_code == 404


def test_task_pages_are_view_only(admin_panel, alice, make_task):
    task = make_task(alice, "Visible task")
    assert "Visible task" in admin_panel.get("/admin/task/list").text
    assert admin_panel.get(f"/admin/task/details/{task.id}").status_code == 200
    assert admin_panel.get("/admin/task/create").status_code == 403
    assert admin_panel.get(f"/admin/task/edit/{task.id}").status_code == 403
    assert admin_panel.delete(f"/admin/task/delete?pks={task.id}").status_code == 403


def test_users_cannot_be_deleted_from_the_panel(admin_panel, alice, db):
    assert admin_panel.delete(f"/admin/user/delete?pks={alice.id}").status_code == 403
    assert _get_user(db, alice.email) is not None


# ================================================================ creating

def test_create_form_shows_a_password_field_and_the_three_roles(admin_panel):
    page = admin_panel.get("/admin/user/create").text
    assert 'name="new_password"' in page
    for role in ("admin", "manager", "user"):
        assert f'value="{role}"' in page


def test_admin_creates_a_manager_with_lowercased_email_and_hashed_password(admin_panel, db, client):
    response = admin_panel.post(
        "/admin/user/create", data=_form(" New.Mgr@Example.com ", "manager", password="manager-pass-1")
    )
    assert response.status_code == 302
    row = _get_user(db, "new.mgr@example.com")
    assert row.role == Role.MANAGER and row.hashed_password.startswith("$2b$")
    login = client.post("/auth/login", data={"username": "new.mgr@example.com", "password": "manager-pass-1"})
    assert login.status_code == 200


@pytest.mark.parametrize("password", ["", "short", "é" * 40])  # blank, too short, 80 bytes
def test_create_requires_a_valid_password(admin_panel, db, password):
    assert admin_panel.post("/admin/user/create", data=_form("new@example.com", password=password)).status_code == 400
    assert _get_user(db, "new@example.com") is None


# ================================================================ editing

def test_edit_changes_role_and_name_but_keeps_the_password_when_blank(admin_panel, alice, db):
    before = _get_user(db, alice.email).hashed_password
    response = admin_panel.post(f"/admin/user/edit/{alice.id}", data=_form(alice.email, "manager", "Alice Two"))
    assert response.status_code == 302
    row = _get_user(db, alice.email)
    assert (row.role, row.full_name, row.hashed_password) == (Role.MANAGER, "Alice Two", before)


def test_edit_can_reset_a_password(admin_panel, alice, client):
    admin_panel.post(f"/admin/user/edit/{alice.id}", data=_form(alice.email, password="brand-new-pass"))
    assert client.post("/auth/login", data={"username": alice.email, "password": alice.password}).status_code == 401
    assert client.post("/auth/login", data={"username": alice.email, "password": "brand-new-pass"}).status_code == 200


def test_edit_rejects_a_weak_new_password(admin_panel, alice, client):
    response = admin_panel.post(f"/admin/user/edit/{alice.id}", data=_form(alice.email, password="short"))
    assert response.status_code == 400
    assert client.post("/auth/login", data={"username": alice.email, "password": alice.password}).status_code == 200


def test_edit_can_disable_a_user_and_the_api_notices(admin_panel, alice, client, auth):
    headers = auth(alice)
    assert admin_panel.post(f"/admin/user/edit/{alice.id}", data=_form(alice.email, active=False)).status_code == 302
    assert client.get("/users/me", headers=headers).status_code == 403
    assert client.post("/auth/login", data={"username": alice.email, "password": alice.password}).status_code == 403


def test_admin_cannot_demote_themselves(admin_panel, admin, db):
    response = admin_panel.post(f"/admin/user/edit/{admin.id}", data=_form(admin.email, "user"))
    assert response.status_code == 400
    assert _get_user(db, admin.email).role == Role.ADMIN


def test_admin_cannot_disable_themselves(admin_panel, admin, db):
    response = admin_panel.post(f"/admin/user/edit/{admin.id}", data=_form(admin.email, "admin", active=False))
    assert response.status_code == 400
    assert _get_user(db, admin.email).is_active is True


def test_admin_can_edit_their_own_name_while_staying_admin(admin_panel, admin, db):
    response = admin_panel.post(f"/admin/user/edit/{admin.id}", data=_form(admin.email, "admin", "Renamed Admin"))
    assert response.status_code == 302
    assert _get_user(db, admin.email).full_name == "Renamed Admin"


def test_one_admin_can_demote_another_admin(admin_panel, make_user, db):
    other = make_user("other-admin@example.com", Role.ADMIN)
    assert admin_panel.post(f"/admin/user/edit/{other.id}", data=_form(other.email, "user")).status_code == 302
    assert _get_user(db, other.email).role == Role.USER


def _admin_login_cookie(secure_setting: bool, admin) -> str:
    """Log in to a fresh app whose settings say secure_setting; return the Set-Cookie header."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.admin import setup_admin
    from app.core.config import Settings, get_settings

    base = get_settings()
    patched = Settings(
        _env_file=None,
        database_url=base.database_url,
        jwt_secret=base.jwt_secret,
        admin_cookie_secure=secure_setting,
    )
    fresh = FastAPI()
    with patch("app.admin.get_settings", return_value=patched):
        setup_admin(fresh)
    # https:// base URL so a Secure cookie is accepted by the client's own cookie rules.
    client = TestClient(fresh, base_url="https://testserver", follow_redirects=False)
    response = client.post("/admin/login", data={"username": admin.email, "password": admin.password})
    assert response.status_code == 302
    return response.headers["set-cookie"].lower()


def test_admin_session_cookie_is_marked_secure_when_enabled(admin):
    assert "secure" in _admin_login_cookie(True, admin)


def test_admin_session_cookie_is_not_secure_when_disabled(admin):
    assert "secure" not in _admin_login_cookie(False, admin)
