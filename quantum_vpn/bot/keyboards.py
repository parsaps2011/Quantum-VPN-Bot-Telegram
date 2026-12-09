"""Reusable premium inline keyboards using Bot API 9.4+ styles and custom emoji icons."""

from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from quantum_vpn.bot.callbacks import AdminCB, MenuCB
from quantum_vpn.bot.ui import styled_btn
from quantum_vpn.config import get_settings
from quantum_vpn.core.i18n import t
from quantum_vpn.db.models import User


def main_menu_kb(user: User) -> InlineKeyboardMarkup:
    settings = get_settings()
    lang = user.lang
    rows = []

    # Prominent 3D Mini App CTA when WEBAPP_URL is configured (HTTPS)
    if settings.webapp_url.startswith("https://"):
        rows.append(
            [
                styled_btn(
                    f"🚀 {t('btn_webapp', lang)}",
                    web_app_url=settings.webapp_url,
                    style="primary",
                    emoji_key="ic_webapp",
                )
            ]
        )

    rows.append(
        [
            styled_btn(
                f"⚡ {t('btn_buy', lang)}",
                callback_data=MenuCB(target="buy").pack(),
                style="success",
                emoji_key="ic_buy",
            ),
            styled_btn(
                f"🛰️ {t('btn_my_subs', lang)}",
                callback_data=MenuCB(target="subs").pack(),
                style="primary",
                emoji_key="ic_services",
            ),
        ]
    )

    if not user.test_used:
        rows.append(
            [
                styled_btn(
                    f"🧪 {t('btn_test_account', lang)}",
                    callback_data=MenuCB(target="test").pack(),
                    style="primary",
                    emoji_key="ic_test",
                )
            ]
        )

    rows.append(
        [
            styled_btn(
                f"💎 {t('btn_wallet', lang)}",
                callback_data=MenuCB(target="wallet").pack(),
                emoji_key="ic_wallet",
            ),
            styled_btn(
                f"🤝 {t('btn_referral', lang)}",
                callback_data=MenuCB(target="referral").pack(),
                emoji_key="ic_referral",
            ),
        ]
    )

    rows.append(
        [
            styled_btn(
                f"📘 {t('btn_guides', lang)}",
                callback_data=MenuCB(target="guides").pack(),
                emoji_key="ic_guide",
            ),
            styled_btn(
                f"📜 {t('btn_rules', lang)}",
                callback_data=MenuCB(target="rules").pack(),
                emoji_key="ic_rules",
            ),
        ]
    )

    rows.append(
        [
            styled_btn(
                f"🎧 {t('btn_support', lang)}",
                callback_data=MenuCB(target="support").pack(),
                emoji_key="ic_support",
            ),
            styled_btn(
                "📡 وضعیت اپراتورها",
                callback_data=MenuCB(target="status").pack(),
                emoji_key="ic_globe",
            ),
        ]
    )

    if user.is_admin:
        rows.append(
            [
                styled_btn(
                    f"🛡️ {t('btn_admin', lang)}",
                    callback_data=AdminCB(section="home").pack(),
                    style="danger",
                    emoji_key="ic_admin",
                )
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_to_main_kb(lang: str = "fa") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn(
                    f"🔙 {t('btn_main_menu', lang)}",
                    callback_data=MenuCB(target="main").pack(),
                    emoji_key="ic_back",
                )
            ]
        ]
    )


def cancel_kb(target: str = "main", lang: str = "fa") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn(
                    f"❌ {t('btn_cancel', lang)}",
                    callback_data=MenuCB(target=target).pack(),
                    style="danger",
                    emoji_key="ic_error",
                )
            ]
        ]
    )
