"""Start command, forced channel join check, rules acceptance, and main menu dashboard."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.bot.callbacks import MenuCB
from quantum_vpn.bot.keyboards import main_menu_kb
from quantum_vpn.bot.ui import edit_or_answer, safe_answer_cb, styled_btn
from quantum_vpn.core.emoji import em
from quantum_vpn.core.formatting import format_toman, safe_html, to_persian_digits
from quantum_vpn.core.network_mode import get_mode_profile
from quantum_vpn.db.models import User
from quantum_vpn.services.settings import get_setting
from quantum_vpn.services.subscriptions import list_user_subscriptions
from quantum_vpn.services.users import accept_rules, get_loyalty_info

router = Router(name="user_start")


async def _check_forced_join(bot, user_id: int, session: AsyncSession) -> str | None:
    channel = (await get_setting(session, "forced_join_channel", "") or "").strip().lstrip("@")
    if not channel:
        return None
    try:
        member = await bot.get_chat_member(chat_id=f"@{channel}", user_id=user_id)
        if member.status in ("left", "kicked"):
            return channel
    except Exception:
        # If bot cannot check channel membership, do not lock users out
        return None
    return None


async def render_main_menu(
    event: Message | CallbackQuery,
    session: AsyncSession,
    db_user: User,
) -> None:
    subs = await list_user_subscriptions(session, db_user.id)
    active_count = sum(1 for s in subs if s.status == "active")
    tier_label, tier_disc = get_loyalty_info(db_user.loyalty_tier)
    mode_profile = get_mode_profile()

    disc_line = (
        f" ({to_persian_digits(tier_disc)}٪ تخفیف دائمی)"
        if tier_disc > 0
        else ""
    )
    text = (
        f"{em('ic_quantum')} <b>کوانتوم وی‌پی‌ان | Quantum VPN</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"{em('ic_sparkle')} سلام <b>{safe_html(db_user.first_name)}</b> عزیز!\n"
        f"<i>{mode_profile.banner_fa}</i>\n\n"
        f"{em('ic_wallet')} <b>موجودی کیف پول:</b> <code>{format_toman(int(db_user.balance))}</code>\n"
        f"{em('ic_services')} <b>اشتراک‌های فعال:</b> <b>{to_persian_digits(active_count)}</b> عدد\n"
        f"{em('ic_crown')} <b>سطح وفاداری:</b> {tier_label}{disc_line}\n"
        f"{em('ic_globe')} <b>وضعیت شبکه:</b> {mode_profile.badge_fa}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"👇 از منوی زیر یا <b>مینی‌اپ سه‌بعدی کوانتوم</b> بخش موردنظرتان را انتخاب کنید:"
    )
    await edit_or_answer(event, text, reply_markup=main_menu_kb(db_user))


async def _show_rules_gate(event: Message | CallbackQuery, session: AsyncSession) -> None:
    rules_text = await get_setting(session, "rules_text", "")
    text = (
        f"{em('ic_rules')} <b>قوانین و شرایط استفاده از کوانتوم وی‌پی‌ان</b>\n\n"
        f"<blockquote expandable>{safe_html(rules_text)}</blockquote>\n\n"
        f"برای شروع و استفاده از خدمات، لطفاً قوانین بالا را تایید کنید:"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn(
                    "✅ قوانین را مطالعه کردم و می‌پذیرم",
                    callback_data=MenuCB(target="accept_rules").pack(),
                    style="success",
                    emoji_key="ic_success",
                )
            ]
        ]
    )
    await edit_or_answer(event, text, reply_markup=kb)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    missing_channel = await _check_forced_join(message.bot, db_user.id, session)
    if missing_channel and not db_user.is_admin:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [styled_btn(f"📢 عضویت در @{missing_channel}", url=f"https://t.me/{missing_channel}", style="primary")],
                [styled_btn("✅ عضو شدم • بررسی مجدد", callback_data=MenuCB(target="check_join").pack(), style="success")],
            ]
        )
        await message.answer(
            f"{em('ic_bell')} برای استفاده از ربات <b>کوانتوم وی‌پی‌ان</b>، ابتدا عضو کانال رسمی ما شوید:",
            parse_mode="HTML",
            reply_markup=kb,
        )
        return

    if not db_user.accepted_rules:
        await _show_rules_gate(message, session)
        return

    await render_main_menu(message, session, db_user)


@router.callback_query(MenuCB.filter(F.target == "check_join"))
async def cb_check_join(cb: CallbackQuery, session: AsyncSession, db_user: User) -> None:
    missing = await _check_forced_join(cb.bot, db_user.id, session)
    if missing:
        await safe_answer_cb(cb, "هنوز عضو کانال نشده‌اید!", show_alert=True)
        return
    await safe_answer_cb(cb, "عضویت شما تایید شد ✅")
    if not db_user.accepted_rules:
        await _show_rules_gate(cb, session)
        return
    await render_main_menu(cb, session, db_user)


@router.callback_query(MenuCB.filter(F.target == "accept_rules"))
async def cb_accept_rules(cb: CallbackQuery, session: AsyncSession, db_user: User) -> None:
    await accept_rules(session, db_user.id)
    db_user.accepted_rules = True
    await safe_answer_cb(cb, "خوش آمدید! قوانین تایید شد 🎉")
    await render_main_menu(cb, session, db_user)


@router.callback_query(MenuCB.filter(F.target == "main"))
async def cb_main_menu(cb: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    await safe_answer_cb(cb)
    await render_main_menu(cb, session, db_user)
