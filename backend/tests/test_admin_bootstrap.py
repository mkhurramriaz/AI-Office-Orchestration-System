import secrets

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.security import verify_password
from app.database.base import Base
from app.models.enums import Department, UserRole
from app.models.user import User
from app.schemas.auth import LoginRequest
from app.schemas.user import UserCreate
from app.services.auth_service import AuthService
from scripts.bootstrap_admin import (
    AdminAlreadyExistsError,
    create_first_admin,
    ensure_local_development_database,
)


@pytest.fixture
async def bootstrap_sessions():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    yield sessions
    await engine.dispose()


def admin_payload(password: str) -> UserCreate:
    return UserCreate(
        full_name="Local Development Admin",
        email="local-admin@example.com",
        password=password,
        role=UserRole.ADMIN,
        department=Department.OPERATIONS,
        job_title="Administrator",
    )


@pytest.mark.asyncio
async def test_bootstrap_hashes_password_and_admin_can_log_in(bootstrap_sessions):
    password = secrets.token_urlsafe(24)
    user = await create_first_admin(bootstrap_sessions, admin_payload(password))

    assert user.role == UserRole.ADMIN
    assert user.hashed_password != password
    assert verify_password(password, user.hashed_password)
    async with bootstrap_sessions() as session:
        token = await AuthService(session).login(
            LoginRequest(email=user.email, password=password)
        )
        assert token.access_token


@pytest.mark.asyncio
async def test_second_bootstrap_attempt_is_rejected_without_duplicate(bootstrap_sessions):
    await create_first_admin(bootstrap_sessions, admin_payload(secrets.token_urlsafe(24)))

    with pytest.raises(AdminAlreadyExistsError):
        await create_first_admin(bootstrap_sessions, admin_payload(secrets.token_urlsafe(24)))

    async with bootstrap_sessions() as session:
        users = (await session.scalars(select(User))).all()
        assert len(users) == 1


def test_bootstrap_refuses_non_local_or_non_development_configuration():
    with pytest.raises(RuntimeError):
        ensure_local_development_database("production", "postgresql+asyncpg://x:y@localhost/db")
    with pytest.raises(RuntimeError):
        ensure_local_development_database("development", "postgresql+asyncpg://x:y@db.example/db")
