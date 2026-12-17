from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import DUMMY_HASH, hash_password, verify_password
from app.models.user import Role, User
from app.schemas.user import UserRegister


def create_user(db: Session, data: UserRegister, role: Role) -> User:
    """Insert a user with the given role; 409 if the email is taken.

    The unique index on email decides, so two simultaneous requests with the
    same email can't both succeed (a "check then insert" would race).
    """
    user = User(
        email=data.email,
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
        role=role,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered") from None
    return user


def authenticate_user(db: Session, email: str, password: str) -> User | None:
    """Return the user if email+password match, else None (never says which was wrong).

    For an unknown email a dummy hash is checked, so both failures take the same time
    and an attacker can't discover which emails are registered by timing the response.
    Does NOT check is_active or role; callers decide that.
    """
    user = db.scalar(select(User).where(User.email == email.lower()))
    password_ok = verify_password(password, user.hashed_password if user else DUMMY_HASH)
    return user if user is not None and password_ok else None
