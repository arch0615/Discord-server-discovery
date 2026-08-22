"""User queries."""

from __future__ import annotations

from sqlalchemy import select

from backend.models.user import User
from backend.repositories.base import Repository


class UserRepository(Repository[User]):
    model = User

    async def get_by_email(self, email: str) -> User | None:
        """Look up an account by email.

        Email is matched case-insensitively: addresses are stored as entered,
        but a login must not fail because of capitalisation.
        """
        statement = select(User).where(User.email.ilike(email.strip()))
        return (await self.session.execute(statement)).scalar_one_or_none()
