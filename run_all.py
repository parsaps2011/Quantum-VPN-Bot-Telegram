"""Run both the Quantum VPN Telegram Bot and the FastAPI 3D Mini App in a single async process."""

from __future__ import annotations

import asyncio
import logging

import uvicorn

from quantum_vpn.bot.main import build_dispatcher, create_bot
from quantum_vpn.config import get_settings
from quantum_vpn.core.logging_setup import register_log_bot, setup_logging
from quantum_vpn.db.session import get_session_factory, init_db
from quantum_vpn.scheduler.jobs import create_scheduler
from quantum_vpn.services.settings import seed_initial_data
from quantum_vpn.web.app import app as fastapi_app

logger = logging.getLogger("quantum_vpn.runner")


async def main() -> None:
    setup_logging()
    await init_db()
    factory = get_session_factory()
    async with factory() as session:
        await seed_initial_data(session)
        await session.commit()

    settings = get_settings()
    bot = create_bot()
    register_log_bot(bot)
    dp = build_dispatcher()
    scheduler = create_scheduler(bot=bot)
    scheduler.start()

    uvi_config = uvicorn.Config(
        fastapi_app,
        host=settings.webapp_host,
        port=settings.webapp_port,
        log_level=settings.log_level.lower(),
    )
    server = uvicorn.Server(uvi_config)

    logger.info("Starting Quantum VPN Bot + Mini App on %s:%s", settings.webapp_host, settings.webapp_port)
    try:
        await asyncio.gather(
            server.serve(),
            dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types()),
        )
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
