from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.security import hash_password, verify_password
from app.models.user import Role, User
from app.schemas.user import UserCreateByAdmin, UserOut, UserUpdate
from app.services.users import create_user

router = APIRouter(prefix="/users", tags=["users"])


@router.get(
    "",
    response_model=list[UserOut],
    dependencies=[Depends(require_roles(Role.MANAGER, Role.ADMIN))],
)
def list_users(
    db: DbSession,
    role: Role | None = None,
    is_active: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[User]:
    """Managers and admins: list every user (all roles), e.g. to find an id to assign a task to.

    ASSUMES: managers may see all accounts' names and emails. Breaks if managers must not
    see admins; then filter by role for managers here.
    Password hashes are never returned (UserOut has no such field).
    """
    stmt = select(User)
    if role is not None:
        stmt = stmt.where(User.role == role)
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)
    return list(db.scalars(stmt.order_by(User.id).limit(limit).offset(offset)))


@router.get("/me", response_model=UserOut)
def read_me(user: CurrentUser) -> User:
    return user


@router.patch("/me", response_model=UserOut)
def update_me(body: UserUpdate, user: CurrentUser, db: DbSession) -> User:
    if body.full_name is not None:
        user.full_name = body.full_name
    if body.new_password is not None:
        # current_password presence is guaranteed by the schema; correctness is checked here.
        if not verify_password(body.current_password or "", user.hashed_password):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
        user.hashed_password = hash_password(body.new_password)
    db.add(user)  # `user` was loaded by the dependency's session, which is this same session
    db.commit()
    return user


@router.post(
    "",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles(Role.ADMIN))],
)
def admin_create_user(body: UserCreateByAdmin, db: DbSession) -> User:
    """Admin only: create a user with any role (this is how managers come into being)."""
    return create_user(db, body, body.role)
