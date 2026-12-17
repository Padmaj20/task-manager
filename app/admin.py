"""SQLAdmin panel at /admin: the equivalent of Django admin for user management."""
import hashlib
from typing import Any

from fastapi import FastAPI
from sqladmin import Admin, ModelView
from sqladmin.authentication import AuthenticationBackend
from starlette.requests import Request
from wtforms import PasswordField

from app.core.config import get_settings
from app.core.security import BCRYPT_MAX_BYTES, hash_password
from app.db import SessionLocal, engine
from app.models.task import Task
from app.models.user import Role, User
from app.services.users import authenticate_user

SESSION_KEY = "admin_user_id"


class AdminAuth(AuthenticationBackend):
    """Same email+password as the API, but only active admins get in."""

    async def login(self, request: Request) -> bool:
        form = await request.form()
        with SessionLocal() as db:
            user = authenticate_user(db, str(form.get("username", "")), str(form.get("password", "")))
            if user is None or user.role != Role.ADMIN or not user.is_active:
                return False  # one answer for every failure: no hints about which part was wrong
            request.session[SESSION_KEY] = user.id
        return True

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return True

    async def authenticate(self, request: Request) -> bool:
        # Re-checked on every request, like the API: demoting or disabling an admin
        # locks them out of the panel immediately, not when the cookie expires.
        user_id = request.session.get(SESSION_KEY)
        if user_id is None:
            return False
        with SessionLocal() as db:
            user = db.get(User, user_id)
            return user is not None and user.role == Role.ADMIN and user.is_active


class UserAdmin(ModelView, model=User):
    name = "User"
    name_plural = "Users"
    icon = "fa-solid fa-user"
    column_list = [User.id, User.email, User.full_name, User.role, User.is_active, User.created_at]
    column_searchable_list = [User.email, User.full_name]
    column_sortable_list = [User.id, User.email, User.role, User.is_active, User.created_at]
    column_details_exclude_list = [User.hashed_password]  # hash is never displayed
    # ASSUMES: users are disabled, never deleted (tasks reference them, and the database
    # refuses to delete a user who owns tasks anyway).
    can_delete = False
    form_columns = [User.email, User.full_name, User.role, User.is_active]

    async def scaffold_form(self, rules: Any = None) -> Any:
        form_class = await super().scaffold_form(rules)
        form_class.new_password = PasswordField("New password (leave blank to keep current)")
        return form_class

    async def on_model_change(self, data: dict, model: User, is_created: bool, request: Request) -> None:
        data["email"] = str(data["email"]).strip().lower()  # same rule as the API
        new_password = data.pop("new_password", None) or None
        if is_created and not new_password:
            raise ValueError("A password is required when creating a user")
        if new_password:
            if len(new_password) < 8 or len(new_password.encode()) > BCRYPT_MAX_BYTES:
                raise ValueError(f"Password must be 8 to {BCRYPT_MAX_BYTES} bytes long")
            model.hashed_password = hash_password(new_password)
        if not is_created and model.id == request.session.get(SESSION_KEY):
            # Stops the only admin from locking themselves out of the system.
            if data.get("role") != Role.ADMIN or not data.get("is_active"):
                raise ValueError("You cannot demote or disable your own account")


class TaskAdmin(ModelView, model=Task):
    name = "Task"
    name_plural = "Tasks"
    icon = "fa-solid fa-list-check"
    column_list = [Task.id, Task.title, Task.status, Task.priority, Task.owner_id, Task.assignee_id, Task.due_date]
    column_searchable_list = [Task.title]
    column_sortable_list = [Task.id, Task.status, Task.priority, Task.due_date]
    # ASSUMES: tasks are view-only here (the assignment asks for admin of *users*).
    can_create = False
    can_edit = False
    can_delete = False


def setup_admin(app: FastAPI) -> None:
    # Cookie-signing key derived from the JWT secret with a label, so the two uses of
    # the secret can't be confused for each other and no new setting is needed.
    cookie_key = hashlib.sha256(f"sqladmin:{get_settings().jwt_secret}".encode()).hexdigest()
    # https_only marks the session cookie "Secure" (browser sends it only over HTTPS).
    auth = AdminAuth(secret_key=cookie_key, https_only=get_settings().admin_cookie_secure)
    admin = Admin(app, engine, authentication_backend=auth, title="Task Manager Admin")
    admin.add_view(UserAdmin)
    admin.add_view(TaskAdmin)
