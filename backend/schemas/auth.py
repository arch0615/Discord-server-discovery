"""Authentication schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import EmailStr, Field

from backend.models.user import UserRole
from backend.schemas.common import APIModel

# Long enough to resist guessing, short enough that a password manager entry
# is not rejected. Argon2 has no practical upper bound, but an unbounded field
# is a cheap denial-of-service target, so it is capped.
Password = Annotated[str, Field(min_length=12, max_length=256)]


class LoginRequest(APIModel):
    """Credentials submitted by the sign-in form."""

    email: EmailStr
    password: Password


class UserRead(APIModel):
    """The authenticated account, as returned to the client.

    Deliberately has no password field of any kind — not even the hash — so a
    careless response model change cannot leak one.
    """

    id: int
    email: str
    full_name: str | None
    role: UserRole
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class LoginResponse(APIModel):
    """Result of a successful sign-in.

    Carries no token: the session travels in an httpOnly cookie the browser
    attaches automatically, which JavaScript cannot read.
    """

    user: UserRead


class UserCreate(APIModel):
    """Payload for provisioning an account."""

    email: EmailStr
    password: Password
    full_name: str | None = Field(default=None, max_length=160)
    role: UserRole = UserRole.RESEARCHER
