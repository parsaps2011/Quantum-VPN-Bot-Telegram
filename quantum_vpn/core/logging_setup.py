"""Structured rotating file logging + Telegram admin log channel notifier."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from quantum_vpn.config import get_settings

_LOG_BOT: Any = None


def setup_logging(level: str | None = None, log_file: str | None = None) -> logging.Logger:
    settings = get_settings()
    lvl = getattr(logging, (level or settings.log_level).upper(), logging.INFO)
    file_path = Path(log_file or settings.log_file)
    file_path.parent.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger("quantum_vpn")
    root.setLevel(lvl)
    root.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console = logging.StreamHandler()
    console.setLevel(lvl)
    console.setFormatter(fmt)
    root.addHandler(console)

    file_handler = RotatingFileHandler(
        file_path,
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(lvl)
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    return root


def register_log_bot(bot: Any) -> None:
    """Attach the aiogram Bot instance so important audit events also mirror to LOG_CHANNEL_ID."""
    global _LOG_BOT
    _LOG_BOT = bot


async def send_log_channel(text: str) -> None:
    """Best-effort send of a formatted HTML log message to the configured Telegram log channel."""
    settings = get_settings()
    if not _LOG_BOT or not settings.log_channel_id:
        return
    try:
        await _LOG_BOT.send_message(
            chat_id=settings.log_channel_id,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception as exc:
        logging.getLogger("quantum_vpn.log_channel").warning(
            "Failed to send message to LOG_CHANNEL_ID=%s: %s",
            settings.log_channel_id,
            exc,
        )
