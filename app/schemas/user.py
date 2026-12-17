from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.core.security import BCRYPT_MAX_BYTES
from app.models.user import Role


class UserRegister(BaseModel):
    """Validated account details (email, name, password). Used when an admin creates a user."""

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=100)
    # ASSUMES: min 8 chars, no complexity rules. Breaks if policy demands more.
    password: str = Field(min_length=8)

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, v: str) -> str:
        return v.lower()  # "A@x.com" and "a@x.com" must be the same account

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("full_name must not be blank")
        return v

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, v: str) -> str:
        if len(v.encode()) > BCRYPT_MAX_BYTES:
            raise ValueError(f"password must be at most {BCRYPT_MAX_BYTES} bytes")
        return v


class UserOut(BaseModel):
    """What the API returns about a user. Never includes the password hash."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    role: Role
    is_active: bool
    created_at: datetime


class UserCreateByAdmin(UserRegister):
    """Account details plus the role. Only reachable through the admin-only POST /users."""

    role: Role = Role.USER


class UserUpdate(BaseModel):
    """Profile edits. Email and role are deliberately NOT editable here."""

    full_name: str | None = Field(default=None, min_length=1, max_length=100)
    current_password: str | None = None
    new_password: str | None = Field(default=None, min_length=8)

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("full_name must not be blank")
        return v

    @field_validator("new_password")
    @classmethod
    def password_fits_bcrypt(cls, v: str | None) -> str | None:
        if v is not None and len(v.encode()) > BCRYPT_MAX_BYTES:
            raise ValueError(f"password must be at most {BCRYPT_MAX_BYTES} bytes")
        return v

    @model_validator(mode="after")
    def check_combination(self) -> "UserUpdate":
        if self.new_password is not None and self.current_password is None:
            raise ValueError("current_password is required to set a new password")
        if self.full_name is None and self.new_password is None:
            raise ValueError("nothing to update: send full_name and/or new_password")
        return self
