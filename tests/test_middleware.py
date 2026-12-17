"""Request-logging middleware: request ids and the access log line."""
import logging

import pytest
from fastapi.testclient import TestClient

from app.main import app

ACCESS_LOGGER = "app.access"


def test_every_response_has_a_request_id(client):
    request_id = client.get("/health").headers["x-request-id"]
    assert len(request_id) == 32  # a uuid4 in hex form


def test_each_request_gets_a_different_id(client):
    first = client.get("/health").headers["x-request-id"]
    second = client.get("/health").headers["x-request-id"]
    assert first != second


def test_a_sensible_id_from_a_proxy_is_kept(client):
    response = client.get("/health", headers={"X-Request-ID": "proxy-abc.123_X"})
    assert response.headers["x-request-id"] == "proxy-abc.123_X"


@pytest.mark.parametrize("bad_id", ["has spaces in it", "x" * 65, "semi;colon", "<script>"])
def test_an_unsafe_id_from_a_client_is_replaced(client, bad_id):
    returned = client.get("/health", headers={"X-Request-ID": bad_id}).headers["x-request-id"]
    assert returned != bad_id and len(returned) == 32


def test_access_log_has_method_path_status_and_duration(client, caplog):
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER):
        response = client.get("/health")
    line = next(r.getMessage() for r in caplog.records if r.name == ACCESS_LOGGER)
    assert f"id={response.headers['x-request-id']}" in line
    assert "GET /health -> 200" in line and line.endswith("ms")


def test_error_statuses_are_logged_too(client, caplog):
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER):
        client.get("/users/me")
    assert any("GET /users/me -> 401" in r.getMessage() for r in caplog.records)


def test_query_strings_are_never_logged(client, caplog):
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER):
        client.get("/health?token=SECRET123&password=hunter2")
    # Only our app's access log counts: the test client (httpx2) logs the full URL itself.
    logged = " ".join(r.getMessage() for r in caplog.records if r.name == ACCESS_LOGGER)
    assert "GET /health -> 200" in logged
    assert "SECRET123" not in logged and "hunter2" not in logged


@pytest.fixture
def exploding_route():
    """Temporarily add a route that always crashes, to test the unhandled-error path."""

    def boom() -> None:
        raise RuntimeError("deliberate test failure")

    app.add_api_route("/__boom__", boom, methods=["GET"])
    yield
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") != "/__boom__"]


def test_unhandled_errors_are_logged_as_500_with_the_request_id(exploding_route, caplog):
    crash_client = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER):
        response = crash_client.get("/__boom__")
    assert response.status_code == 500
    errors = [r for r in caplog.records if r.name == ACCESS_LOGGER and r.levelno == logging.ERROR]
    assert errors and "GET /__boom__ -> 500 (unhandled)" in errors[0].getMessage()
