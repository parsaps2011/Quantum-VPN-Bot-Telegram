"""Telegram Bot assembly, dispatcher builder, menu button setup, and polling entrypoint."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, MenuButtonWebApp, WebAppInfo

from quantum_vpn.bot.handlers.admin import panel as admin_panel
from quantum_vpn.bot.handlers.user import (
    buy,
    guides_and_rules,
    referral,
    start,
    subscriptions,
    support,
    test_account,
    wallet,
)
from quantum_vpn.bot.middlewares import (
    DbSessionMiddleware,
    ThrottleMiddleware,
    UserContextMiddleware,
)
from quantum_vpn.bot.ui import safe_answer_cb
from quantum_vpn.config import get_settings
from quantum_vpn.core.i18n import t
from quantum_vpn.core.logging_setup import register_log_bot, setup_logging
from quantum_vpn.db.session import get_session_factory, init_db
from quantum_vpn.scheduler.jobs import create_scheduler
from quantum_vpn.services.settings import seed_initial_data

logger = logging.getLogger("quantum_vpn.bot")

fallback_router = Router(name="fallback")


@fallback_router.callback_query()
async def cb_stale_fallback(cb: CallbackQuery) -> None:
    """Gracefully handle any stale or unrecognized callback buttons."""
    await safe_answer_cb(cb, t("stale_callback"), show_alert=True)


def build_dispatcher(throttle_interval: float = 0.45) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())

    db_mw = DbSessionMiddleware()
    throttle_mw = ThrottleMiddleware(min_interval_sec=throttle_interval)
    user_mw = UserContextMiddleware()

    dp.message.outer_middleware(db_mw)
    dp.message.outer_middleware(throttle_mw)
    dp.message.outer_middleware(user_mw)

    dp.callback_query.outer_middleware(db_mw)
    dp.callback_query.outer_middleware(throttle_mw)
    dp.callback_query.outer_middleware(user_mw)

    routers = [
        start.router,
        test_account.router,
        buy.router,
        subscriptions.router,
        wallet.router,
        referral.router,
        guides_and_rules.router,
        support.router,
        admin_panel.router,
        fallback_router,
    ]
    for r in routers:
        if r._parent_router is not None:
            r._parent_router = None
        dp.include_router(r)
    return dp


def create_bot() -> Bot:
    settings = get_settings()
    return Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


async def run_bot() -> None:
    setup_logging()
    await init_db()
    factory = get_session_factory()
    async with factory() as session:
        await seed_initial_data(session)
        await session.commit()

    bot = create_bot()
    register_log_bot(bot)
    dp = build_dispatcher()

    settings = get_settings()
    if settings.webapp_url.startswith("https://"):
        try:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="🚀 مینی‌اپ کوانتوم",
                    web_app=WebAppInfo(url=settings.webapp_url),
                )
            )
        except Exception as exc:
            logger.warning("Could not set WebApp menu button: %s", exc)

    scheduler = create_scheduler(bot=bot)
    scheduler.start()
    logger.info("Quantum VPN Bot started (polling)...")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(run_bot())
