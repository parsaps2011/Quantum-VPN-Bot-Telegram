"""Modern Telegram Bot API 9.4+ UI helpers: styled buttons, custom emoji icons, copy buttons, message effects, safe edits."""

from __future__ import annotations

import logging
from typing import Any

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)

from quantum_vpn.core.emoji import btn_icon

logger = logging.getLogger("quantum_vpn.bot.ui")

# Popular Telegram message effect IDs (Bot API 7.4+, private chats only)
EFFECT_CELEBRATION = "5046509860389126442"  # 🎉
EFFECT_FIRE = "5104841245755180586"         # 🔥
EFFECT_HEART = "5159385139981059251"        # ❤️


def styled_btn(
    text: str,
    *,
    callback_data: str | None = None,
    url: str | None = None,
    web_app_url: str | None = None,
    copy_text: str | None = None,
    style: str | None = None,  # "primary" | "success" | "danger"
    emoji_key: str | None = None,
) -> InlineKeyboardButton:
    """Create an InlineKeyboardButton using Bot API 9.4 `style` and `icon_custom_emoji_id`."""
    kwargs: dict[str, Any] = {"text": text}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    elif url is not None:
        kwargs["url"] = url
    elif web_app_url is not None:
        kwargs["web_app"] = WebAppInfo(url=web_app_url)
    elif copy_text is not None:
        kwargs["copy_text"] = CopyTextButton(text=copy_text)
    else:
        raise ValueError("Button requires one of callback_data, url, web_app_url, or copy_text")

    if style in ("primary", "success", "danger"):
        kwargs["style"] = style

    if emoji_key:
        cid = btn_icon(emoji_key)
        if cid:
            kwargs["icon_custom_emoji_id"] = cid

    return InlineKeyboardButton(**kwargs)


async def send_with_effect(
    target: Message,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    effect_id: str | None = EFFECT_CELEBRATION,
) -> Message:
    """Send a message with a Telegram message effect, gracefully retrying without it if rejected."""
    try:
        return await target.answer(
            text,
            parse_mode="HTML",
            reply_markup=reply_markup,
            message_effect_id=effect_id,
            disable_web_page_preview=True,
        )
    except TelegramBadRequest as exc:
        logger.debug("Message effect fallback (%s): retrying without effect", exc)
        return await target.answer(
            text,
            parse_mode="HTML",
            reply_markup=reply_markup,
            disable_web_page_preview=True,
        )


async def edit_or_answer(
    event: Message | CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> Message | None:
    """Safely edit a callback message or send a new one; handles stale/photo/unmodified messages."""
    if isinstance(event, CallbackQuery):
        msg = event.message
        if isinstance(msg, Message):
            try:
                if msg.photo or msg.document:
                    await msg.delete()
                    return await msg.answer(
                        text,
                        parse_mode="HTML",
                        reply_markup=reply_markup,
                        disable_web_page_preview=True,
                    )
                return await msg.edit_text(
                    text,
                    parse_mode="HTML",
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
            except TelegramBadRequest as exc:
                low = str(exc).lower()
                if "message is not modified" in low:
                    return msg
                return await msg.answer(
                    text,
                    parse_mode="HTML",
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
        return None

    return await event.answer(
        text,
        parse_mode="HTML",
        reply_markup=reply_markup,
        disable_web_page_preview=True,
    )


async def safe_answer_cb(cb: CallbackQuery, text: str | None = None, show_alert: bool = False) -> None:
    try:
        await cb.answer(text=text, show_alert=show_alert)
    except TelegramBadRequest:
        pass
