"""Middlewares for DB sessions, anti-double-click throttling, user context, ban & maintenance checks."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from quantum_vpn.core.i18n import t
from quantum_vpn.db.session import get_session_factory
from quantum_vpn.services.settings import get_setting
from quantum_vpn.services.users import upsert_user


class DbSessionMiddleware(BaseMiddleware):
    """Provides an AsyncSession per update, commits cleanly, and rolls back on errors."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        factory = get_session_factory()
        async with factory() as session:
            data["session"] = session
            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise


class ThrottleMiddleware(BaseMiddleware):
    """Anti-spam & anti-double-click middleware for rapid button taps."""

    def __init__(self, min_interval_sec: float = 0.45) -> None:
        self.min_interval = min_interval_sec
        self._last_seen: dict[tuple[int, str], float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        from_user = getattr(event, "from_user", None)
        if from_user is None:
            return await handler(event, data)

        key_suffix = event.data if isinstance(event, CallbackQuery) and event.data else "msg"
        key = (from_user.id, key_suffix)
        now = time.monotonic()
        prev = self._last_seen.get(key)
        if prev is not None and (now - prev) < self.min_interval:
            if isinstance(event, CallbackQuery):
                try:
                    await event.answer(t("throttle_warning"), show_alert=False)
                except Exception:
                    pass
            return None
        self._last_seen[key] = now
        # Periodically prune old entries to keep memory bounded
        if len(self._last_seen) > 5000:
            cutoff = now - 60.0
            self._last_seen = {k: v for k, v in self._last_seen.items() if v >= cutoff}
        return await handler(event, data)


class UserContextMiddleware(BaseMiddleware):
    """Upserts user, enforces ban list and maintenance mode (admins bypass maintenance)."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        from_user = getattr(event, "from_user", None)
        session = data.get("session")
        if from_user is None or session is None:
            return await handler(event, data)

        # Extract referral code if /start ref_CODE
        ref_code = None
        if isinstance(event, Message) and event.text and event.text.startswith("/start "):
            parts = event.text.split(maxsplit=1)
            if len(parts) == 2:
                ref_code = parts[1].strip()

        user, is_new = await upsert_user(
            session,
            tg_id=from_user.id,
            username=from_user.username,
            first_name=from_user.first_name or "",
            last_name=from_user.last_name,
            ref_code_used=ref_code,
        )
        data["db_user"] = user
        data["is_new_user"] = is_new

        if user.is_banned and not user.is_admin:
            text = t("banned_notice", user.lang)
            if isinstance(event, CallbackQuery):
                await event.answer(text, show_alert=True)
            elif isinstance(event, Message):
                await event.answer(text)
            return None

        maintenance = await get_setting(session, "maintenance_mode", False)
        if maintenance and not user.is_admin:
            text = t("maintenance_notice", user.lang)
            if isinstance(event, CallbackQuery):
                await event.answer(text, show_alert=True)
            elif isinstance(event, Message):
                await event.answer(text)
            return None

        return await handler(event, data)
