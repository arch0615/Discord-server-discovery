"""Authentication service."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.errors import AuthenticationError
from backend.core.logging import get_logger
from backend.core.security import (
    TokenType,
    create_token,
    hash_password,
    password_needs_rehash,
    verify_password,
)
from backend.models.user import User, UserRole
from backend.repositories.user import UserRepository

logger = get_logger(__name__)

# A hash of a value nobody can supply, used to keep the failure paths
# equal-cost. Computed once at import.
_DUMMY_HASH = hash_password("no-such-user-timing-equaliser")


class AuthService:
    """Credential checking and token issuance."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.users = UserRepository(session)

    async def authenticate(self, email: str, password: str) -> User:
        """Verify credentials and return the account.

        A missing account still runs a password verification against a dummy
        hash. Without that, "no such user" returns in microseconds while a real
        user's wrong password takes the full Argon2 cost, and the difference
        tells an attacker which addresses are registered.
        """
        user = await self.users.get_by_email(email)

        if user is None:
            verify_password(password, _DUMMY_HASH)
            logger.info("Login failed", extra={"reason": "unknown_email"})
            raise AuthenticationError("Incorrect email or password.")

        if not verify_password(password, user.password_hash):
            logger.info("Login failed", extra={"reason": "bad_password", "user_id": user.id})
            raise AuthenticationError("Incorrect email or password.")

        if not user.is_active:
            # Same message as a bad password: whether an account exists but is
            # disabled is not something an unauthenticated caller should learn.
            logger.info("Login failed", extra={"reason": "inactive", "user_id": user.id})
            raise AuthenticationError("Incorrect email or password.")

        # Transparently upgrade the stored hash when the cost factor has risen.
        if password_needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)
            logger.info("Upgraded password hash", extra={"user_id": user.id})

        user.last_login_at = datetime.now(UTC)
        logger.info("Login succeeded", extra={"user_id": user.id, "role": user.role.value})
        return user

    def issue_tokens(self, user: User) -> tuple[str, str]:
        """Mint an access and a refresh token for an authenticated account."""
        access = create_token(user.id, token_type=TokenType.ACCESS, role=user.role.value)
        refresh = create_token(user.id, token_type=TokenType.REFRESH)
        return access, refresh

    async def create_user(
        self,
        *,
        email: str,
        password: str,
        full_name: str | None = None,
        role: UserRole = UserRole.RESEARCHER,
    ) -> User:
        """Create an account. The plaintext password is never stored or logged."""
        user = User(
            email=email.strip(),
            password_hash=hash_password(password),
            full_name=full_name,
            role=role,
        )
        return await self.users.add(user)
