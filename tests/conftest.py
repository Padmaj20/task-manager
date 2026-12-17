"""Shared test setup, loaded automatically by pytest before any test file.

What lives here:
  * the safety rule + test-database configuration (below, runs at import time)
  * `_database`   - creates the test database once and migrates it with Alembic
  * `_clean_tables` - empties the tables before every test, so tests never affect each other
  * `client`, `db`, `make_user`, `auth` and ready-made users (admin, manager, alice, bob)
"""
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import psycopg
import pytest
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent


def _resolve_test_database_url() -> str:
    """Pick the database the tests will use. It is NEVER the real application database.

    Order: TEST_DATABASE_URL env var, else the configured DATABASE_URL (env var or .env)
    with `_test` appended to the database name (unless it already ends in `_test`).
    """
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit
    base = os.environ.get("DATABASE_URL") or dotenv_values(ROOT / ".env").get("DATABASE_URL")
    if not base:
        pytest.exit("Set DATABASE_URL (or TEST_DATABASE_URL) so the tests know which Postgres to use.", 2)
    url = make_url(base)
    name = url.database or ""
    if not name.endswith("_test"):
        url = url.set(database=f"{name}_test")
    return url.render_as_string(hide_password=False)


TEST_DATABASE_URL = _resolve_test_database_url()
_TEST_URL = make_url(TEST_DATABASE_URL)

# SAFETY RULE: tests wipe tables. Refuse to run against anything not clearly a test database.
if not (_TEST_URL.database or "").endswith("_test"):
    pytest.exit(f"Refusing to run: database '{_TEST_URL.database}' does not end in '_test'.", 2)

# These must be set BEFORE any `app` module is imported: the app reads its settings once,
# and its database engine is created at import time.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
# Fixed fake secret so tests never depend on (or leak) the real one from .env.
os.environ["JWT_SECRET"] = "test-only-secret-not-for-real-use-0123456789"
os.environ["JWT_ALGORITHM"] = "HS256"
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "30"

from fastapi.testclient import TestClient  # noqa: E402  (must come after the env setup above)

from app.core.security import create_access_token, hash_password  # noqa: E402
from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.task import Task  # noqa: E402
from app.models.user import Role, User  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _database() -> None:
    """Create the test database if missing, then build its tables using the real migrations.

    Running `alembic upgrade head` here means the migrations themselves are tested too.
    It runs in a subprocess so Alembic's logging setup cannot interfere with test logging.
    """
    # ASSUMES: a maintenance database named "postgres" exists (it does by default).
    with psycopg.connect(
        host=_TEST_URL.host, port=_TEST_URL.port, user=_TEST_URL.username,
        password=_TEST_URL.password, dbname="postgres", autocommit=True,
    ) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (_TEST_URL.database,)).fetchone()
        if not exists:
            conn.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(_TEST_URL.database)))
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, env=os.environ.copy(), capture_output=True, text=True,
    )
    assert result.returncode == 0, f"alembic upgrade failed:\n{result.stderr}"


@pytest.fixture(autouse=True)
def _clean_tables(_database: None) -> None:
    """Empty both tables (and restart ids at 1) before every test."""
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE tasks, users RESTART IDENTITY CASCADE"))


@pytest.fixture
def client() -> TestClient:
    """An HTTP client that calls the app in-process (no server needed)."""
    return TestClient(app)


@pytest.fixture
def db() -> Iterator[SessionLocal]:  # type: ignore[valid-type]
    """A database session for tests that need to look at (or change) rows directly."""
    with SessionLocal() as session:
        yield session


@cache
def _hash(password: str) -> str:
    # bcrypt is deliberately slow (~0.2s). Hashing each distinct password once per test run
    # keeps the suite fast without weakening what the app itself does.
    return hash_password(password)


@dataclass(frozen=True)
class UserInfo:
    """What a test needs to know about a user it created (the plain password included)."""

    id: int
    email: str
    password: str
    role: Role


MakeUser = Callable[..., UserInfo]


@pytest.fixture
def make_user(db) -> MakeUser:  # noqa: ANN001
    """Factory: make_user("a@x.com", Role.MANAGER) inserts a user and returns its details."""

    def _make(
        email: str,
        role: Role = Role.USER,
        password: str = "password-123",
        is_active: bool = True,
        full_name: str = "Test User",
    ) -> UserInfo:
        user = User(
            email=email.lower(), full_name=full_name, hashed_password=_hash(password),
            role=role, is_active=is_active,
        )
        db.add(user)
        db.commit()
        return UserInfo(id=user.id, email=user.email, password=password, role=role)

    return _make


@pytest.fixture
def auth() -> Callable[[UserInfo], dict[str, str]]:
    """auth(user) -> the Authorization header for that user (skips the login call)."""

    def _headers(user: UserInfo) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(user.id)}"}

    return _headers


@pytest.fixture
def admin(make_user: MakeUser) -> UserInfo:
    return make_user("admin@example.com", Role.ADMIN)


@pytest.fixture
def manager(make_user: MakeUser) -> UserInfo:
    return make_user("manager@example.com", Role.MANAGER)


@pytest.fixture
def other_manager(make_user: MakeUser) -> UserInfo:
    return make_user("manager2@example.com", Role.MANAGER)


@pytest.fixture
def alice(make_user: MakeUser) -> UserInfo:
    return make_user("alice@example.com", Role.USER, full_name="Alice")


@pytest.fixture
def bob(make_user: MakeUser) -> UserInfo:
    return make_user("bob@example.com", Role.USER, full_name="Bob")


@pytest.fixture
def make_task(db):  # noqa: ANN001
    """Factory: insert a task directly in the database (so task tests don't rely on POST /tasks)."""

    def _make(owner: UserInfo, title: str = "Task", assignee: UserInfo | None = None, **fields) -> Task:  # noqa: ANN003
        task = Task(title=title, owner_id=owner.id, assignee_id=assignee.id if assignee else None, **fields)
        db.add(task)
        db.commit()
        return task

    return _make


@pytest.fixture
def panel() -> TestClient:
    """Client for the /admin panel. It does NOT follow redirects, so tests can see them."""
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def admin_panel(panel: TestClient, admin: UserInfo) -> TestClient:
    """A panel client already logged in as the admin."""
    response = panel.post("/admin/login", data={"username": admin.email, "password": admin.password})
    assert response.status_code == 302
    return panel
