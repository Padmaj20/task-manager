"""POST /auth/login."""
from unittest.mock import patch

from app.core.security import DUMMY_HASH, decode_access_token, verify_password


def _login(client, email, password):
    # OAuth2 password flow: form fields, and the email goes in "username".
    return client.post("/auth/login", data={"username": email, "password": password})


def test_login_returns_a_bearer_token_for_the_right_user(client, alice):
    response = _login(client, alice.email, alice.password)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert decode_access_token(body["access_token"]) == alice.id


def test_login_works_for_every_role(client, admin, manager, alice):
    for user in (admin, manager, alice):
        assert _login(client, user.email, user.password).status_code == 200


def test_login_ignores_email_case(client, alice):
    assert _login(client, alice.email.upper(), alice.password).status_code == 200


def test_returned_token_works_on_a_protected_route(client, alice):
    token = _login(client, alice.email, alice.password).json()["access_token"]
    response = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["id"] == alice.id


def test_wrong_password_is_401(client, alice):
    response = _login(client, alice.email, "wrong-password")
    assert response.status_code == 401
    assert response.json() == {"detail": "Incorrect email or password"}
    assert response.headers["www-authenticate"] == "Bearer"


def test_unknown_email_gives_the_exact_same_answer_as_wrong_password(client, alice):
    wrong_password = _login(client, alice.email, "wrong-password")
    unknown_email = _login(client, "nobody@example.com", "wrong-password")
    assert unknown_email.status_code == wrong_password.status_code == 401
    assert unknown_email.json() == wrong_password.json()


def test_unknown_email_still_checks_a_dummy_hash_to_keep_timing_equal(client):
    # Mocking: watch verify_password to prove the dummy hash is checked for unknown emails.
    with patch("app.services.users.verify_password", wraps=verify_password) as spy:
        _login(client, "nobody@example.com", "whatever-password")
    spy.assert_called_once_with("whatever-password", DUMMY_HASH)


def test_disabled_account_with_correct_password_is_403(client, make_user):
    user = make_user("off@example.com", is_active=False)
    response = _login(client, user.email, user.password)
    assert response.status_code == 403
    assert response.json() == {"detail": "Account is disabled"}


def test_disabled_account_with_wrong_password_is_401_not_403(client, make_user):
    # "disabled" must only be revealed to someone who knows the password.
    user = make_user("off@example.com", is_active=False)
    assert _login(client, user.email, "wrong-password").status_code == 401


def test_missing_fields_is_422(client):
    assert client.post("/auth/login", data={"username": "a@example.com"}).status_code == 422
    assert client.post("/auth/login", data={}).status_code == 422


def test_json_body_is_not_accepted_only_the_form(client, alice):
    response = client.post("/auth/login", json={"username": alice.email, "password": alice.password})
    assert response.status_code == 422


def test_public_registration_does_not_exist(client):
    response = client.post(
        "/auth/register", json={"email": "new@example.com", "full_name": "N", "password": "password-123"}
    )
    assert response.status_code == 404
