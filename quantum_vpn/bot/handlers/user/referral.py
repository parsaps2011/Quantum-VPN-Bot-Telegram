"""Referral and passive revenue dashboard handler."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.bot.callbacks import MenuCB
from quantum_vpn.bot.ui import edit_or_answer, safe_answer_cb, styled_btn
from quantum_vpn.config import get_settings
from quantum_vpn.core.emoji import em
from quantum_vpn.core.formatting import format_toman, safe_html, to_persian_digits
from quantum_vpn.db.models import User
from quantum_vpn.services.referral import get_referral_leaderboard, get_referral_stats

router = Router(name="user_referral")


@router.callback_query(MenuCB.filter(F.target == "referral"))
async def cb_referral(cb: CallbackQuery, session: AsyncSession, db_user: User) -> None:
    await safe_answer_cb(cb)
    stats = await get_referral_stats(session, db_user.id)
    board = await get_referral_leaderboard(session, limit=5)
    bot_username = get_settings().bot_username.lstrip("@")
    invite_link = f"https://t.me/{bot_username}?start=ref_{db_user.ref_code}"

    board_lines = []
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    for idx, row in enumerate(board):
        board_lines.append(
            f"{medals[idx]} {safe_html(row['name'])} — <b>{format_toman(row['earned'])}</b>"
        )
    board_block = (
        "\n\n🏆 <b>برترین همکاران کوانتوم:</b>\n" + "\n".join(board_lines)
        if board_lines
        else ""
    )

    text = (
        f"{em('ic_referral')} <b>سیستم زیرمجموعه‌گیری و کسب درآمد کوانتوم</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"با معرفی دوستانتان به کوانتوم وی‌پی‌ان، <b>{to_persian_digits(stats['rate_percent'])}٪ از مبلغ هر خرید آن‌ها</b> به‌صورت آنی و خودکار به کیف پول شما واریز می‌شود!\n\n"
        f"👥 <b>دعوت‌شدگان شما:</b> {to_persian_digits(stats['invited_count'])} نفر\n"
        f"🛒 <b>خریدهای ثبت‌شده:</b> {to_persian_digits(stats['orders_count'])} سفارش\n"
        f"💰 <b>کل درآمد شما:</b> <b>{format_toman(stats['total_earned'])}</b>\n\n"
        f"🔗 <b>لینک اختصاصی دعوت شما:</b>\n"
        f"<code>{invite_link}</code>"
        f"{board_block}"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("📋 کپی لینک دعوت اختصاصی", copy_text=invite_link, style="success", emoji_key="ic_link")],
            [styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack(), emoji_key="ic_back")],
        ]
    )
    await edit_or_answer(cb, text, reply_markup=kb)
