"""Create the first administrator in a local development PostgreSQL database.

Run from ``backend`` with ``python -m scripts.bootstrap_admin``. This command
never prints or stores the plaintext password and refuses non-local databases.
"""

from __future__ import annotations

import asyncio
import getpass
import sys

from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.database.session import async_session_factory, engine
from app.models.enums import Department, ProfessionalRole, UserRole
from app.models.user import User
from app.schemas.user import UserCreate
from app.services.user_service import UserService


class AdminAlreadyExistsError(RuntimeError):
    """Raised when an administrator is already present."""


def ensure_local_development_database(environment: str, database_url: str) -> None:
    """Refuse to bootstrap unless configuration clearly targets local development."""
    url = make_url(database_url)
    local_hosts = {"localhost", "127.0.0.1", "::1"}
    if environment.strip().lower() not in {"development", "dev", "local"}:
        raise RuntimeError("Bootstrap is allowed only in a local development environment.")
    if not url.drivername.startswith("postgresql") or (url.host or "").lower() not in local_hosts:
        raise RuntimeError("Bootstrap requires a local PostgreSQL database host.")


async def create_first_admin(
    session_factory: async_sessionmaker[AsyncSession],
    user_in: UserCreate,
) -> User:
    """Create exactly one Admin inside a transaction, using the normal user service."""
    if user_in.role != UserRole.ADMIN:
        raise ValueError("Bootstrap payload must use the ADMIN account role.")

    async with session_factory.begin() as session:
        # Serialize concurrent bootstrap attempts on PostgreSQL before checking.
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            await session.execute(text("SELECT pg_advisory_xact_lock(7319462051843)"))

        count = await session.scalar(
            select(func.count(User.id)).where(User.role == UserRole.ADMIN)
        )
        if count:
            raise AdminAlreadyExistsError("An Admin account already exists; no account was created.")

        return await UserService(session).create_user(user_in)


def _prompt_required(label: str) -> str:
    value = input(f"{label}: ").strip()
    if not value:
        raise ValueError(f"{label} is required.")
    return value


def _prompt_enum(label: str, enum_type: type[Department] | type[ProfessionalRole], *, optional: bool = False):
    choices = ", ".join(item.value for item in enum_type)
    optional_text = " (press Enter for none)" if optional else ""
    answer = input(f"{label} [{choices}]{optional_text}: ").strip().upper()
    if not answer and optional:
        return None
    try:
        return enum_type(answer)
    except ValueError as exc:
        raise ValueError(f"Choose one of the listed {label.lower()} values.") from exc


def collect_user_input() -> UserCreate:
    """Prompt for profile fields and validate them with the existing request schema."""
    full_name = _prompt_required("Full name")
    email = _prompt_required("Email")
    password = getpass.getpass("Password (input hidden): ")
    confirmation = getpass.getpass("Confirm password (input hidden): ")
    if not password or len(password) < 8 or len(password) > 128:
        raise ValueError("Password must be between 8 and 128 characters.")
    if password != confirmation:
        raise ValueError("Passwords did not match.")

    job_title = _prompt_required("Designation")
    professional_role = _prompt_enum("Professional role", ProfessionalRole, optional=True)
    department = _prompt_enum("Department", Department)
    try:
        return UserCreate(
            full_name=full_name,
            email=email,
            password=password,
            role=UserRole.ADMIN,
            job_title=job_title,
            professional_role=professional_role,
            department=department,
            is_active=True,
        )
    except ValidationError as exc:
        # Pydantic may include submitted values in its formatting; do not print it.
        raise ValueError("One or more account fields failed validation.") from exc


async def _run() -> int:
    try:
        ensure_local_development_database(settings.ENVIRONMENT, settings.DATABASE_URL)
        user_in = collect_user_input()
        user = await create_first_admin(async_session_factory, user_in)
    except (AdminAlreadyExistsError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        # Do not print exception details; driver errors can include connection data.
        print(f"Bootstrap failed ({type(exc).__name__}); no credentials were logged.", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()

    print("Created the first Admin account successfully.")
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(_run()))


if __name__ == "__main__":
    main()
