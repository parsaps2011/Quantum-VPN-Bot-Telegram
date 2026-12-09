"""Telegram Mini App initData HMAC-SHA256 authentication & FastAPI dependencies."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator

from aiogram.utils.web_app import WebAppInitData, safe_parse_webapp_init_data
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.config import get_settings
from quantum_vpn.db.models import User
from quantum_vpn.db.session import get_session_factory
from quantum_vpn.services.users import upsert_user

MAX_INIT_DATA_AGE_SECONDS = 86400  # 24 hours


async def get_db() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def verify_telegram_init_data(init_data_raw: str, bot_token: str | None = None) -> WebAppInitData:
    token = bot_token or get_settings().bot_token
    try:
        parsed = safe_parse_webapp_init_data(token=token, init_data=init_data_raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Telegram initData signature.",
        ) from exc

    if parsed.auth_date is not None:
        auth_ts = int(parsed.auth_date.timestamp()) if hasattr(parsed.auth_date, "timestamp") else int(parsed.auth_date)
        if abs(int(time.time()) - auth_ts) > MAX_INIT_DATA_AGE_SECONDS:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Expired Telegram initData.",
            )
    if parsed.user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing user in initData.",
        )
    return parsed


def _extract_init_data(authorization: str | None, x_telegram_init_data: str | None) -> str | None:
    if x_telegram_init_data:
        return x_telegram_init_data.strip()
    if authorization:
        low = authorization.lower()
        if low.startswith("tma "):
            return authorization[4:].strip()
        if low.startswith("bearer "):
            return authorization[7:].strip()
    return None


async def get_current_user(
    authorization: str | None = Header(default=None),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
    session: AsyncSession = Depends(get_db),
) -> User:
    settings = get_settings()
    raw = _extract_init_data(authorization, x_telegram_init_data)

    if not raw:
        if settings.allow_dev_webapp_auth:
            user, _ = await upsert_user(
                session,
                tg_id=settings.dev_webapp_user_id,
                username="dev_preview",
                first_name="کاربر تستی",
            )
            return user
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Telegram WebApp initData.",
        )

    parsed = verify_telegram_init_data(raw, settings.bot_token)
    assert parsed.user is not None
    user, _ = await upsert_user(
        session,
        tg_id=parsed.user.id,
        username=parsed.user.username,
        first_name=parsed.user.first_name or "",
        last_name=parsed.user.last_name,
    )
    if user.is_banned and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="حساب شما مسدود است.")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="دسترسی ادمین موردنیاز است.")
    return user
