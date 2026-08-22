#!/usr/bin/env python
"""Provision an operator account.

The application has no public sign-up: accounts exist only because an
administrator created them. This is how the first one is made.

Usage::

    uv run python scripts/create_user.py --email you@example.com --role admin

The password is read from a prompt rather than an argument, so it never lands
in shell history or a process listing.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from backend.core.database import dispose_engine, session_scope
from backend.models.user import UserRole
from backend.services.auth import AuthService

MIN_PASSWORD_LENGTH = 12


async def create(email: str, password: str, full_name: str | None, role: UserRole) -> int:
    async with session_scope() as session:
        service = AuthService(session)

        if await service.users.get_by_email(email) is not None:
            print(f"An account already exists for {email}.", file=sys.stderr)
            return 1

        user = await service.create_user(
            email=email, password=password, full_name=full_name, role=role
        )
        await session.flush()
        print(f"Created {user.email} (id={user.id}, role={user.role.value}).")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an operator account.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", default=None, help="Full name (optional)")
    parser.add_argument(
        "--role",
        default=UserRole.ADMIN.value,
        choices=[role.value for role in UserRole],
    )
    parser.add_argument(
        "--password",
        default=None,
        help="Prompted for when omitted, which is the recommended way.",
    )
    args = parser.parse_args()

    password = args.password
    if not password:
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Confirm password: "):
            print("Passwords do not match.", file=sys.stderr)
            return 1

    if len(password) < MIN_PASSWORD_LENGTH:
        print(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters.",
            file=sys.stderr,
        )
        return 1

    async def run() -> int:
        try:
            return await create(args.email, password, args.name, UserRole(args.role))
        finally:
            await dispose_engine()

    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
