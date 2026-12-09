"""Shared pytest fixtures using an isolated in-memory async SQLite database + mock adapters."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure test environment never reads a stray .env
os.environ.setdefault("BOT_TOKEN", "123456789:TEST_BOT_TOKEN_FOR_UNIT_TESTS")
os.environ.setdefault("ADMIN_IDS", "900001")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("PANEL_ADAPTER", "mock")
os.environ.setdefault("PAYMENT_GATEWAY", "mock")

from quantum_vpn.config import get_settings
from quantum_vpn.db.base import Base
from quantum_vpn.db.session import configure_db
from quantum_vpn.panels.mock import MockVPNPanelAdapter
from quantum_vpn.panels.registry import set_panel_adapter
from quantum_vpn.payments.mock import MockPaymentGateway
from quantum_vpn.payments.registry import set_payment_gateway
from quantum_vpn.services.settings import seed_initial_data


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    get_settings.cache_clear()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    configure_db(engine, factory)
    set_panel_adapter(MockVPNPanelAdapter())
    set_payment_gateway(MockPaymentGateway())

    import quantum_vpn.db.models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with factory() as session:
        await seed_initial_data(session)
        await session.commit()

    async with factory() as session:
        yield session

    await engine.dispose()
