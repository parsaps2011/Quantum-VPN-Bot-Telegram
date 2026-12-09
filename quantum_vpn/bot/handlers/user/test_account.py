"""Free test account handler with atomic claim, QR code, copy_text button, and celebration effect."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.bot.callbacks import MenuCB, SubCB
from quantum_vpn.bot.ui import (
    EFFECT_CELEBRATION,
    safe_answer_cb,
    send_with_effect,
    styled_btn,
)
from quantum_vpn.core.emoji import em
from quantum_vpn.core.formatting import format_bytes, format_jalali
from quantum_vpn.db.models import User
from quantum_vpn.services.subscriptions import (
    build_app_deep_links,
    create_test_subscription,
    generate_qr_png,
)

router = Router(name="user_test_account")


@router.callback_query(MenuCB.filter(F.target == "test"))
async def cb_claim_test_account(cb: CallbackQuery, session: AsyncSession, db_user: User) -> None:
    sub, err = await create_test_subscription(session, db_user.id)
    if err or sub is None:
        await safe_answer_cb(cb, err or "امکان ایجاد اکانت تست وجود ندارد.", show_alert=True)
        return

    db_user.test_used = True
    await safe_answer_cb(cb, "اکانت تست شما آماده شد! 🎉")

    links = build_app_deep_links(sub.sub_link, sub.name)
    text = (
        f"{em('ic_test')} <b>اکانت تست رایگان کوانتوم آماده است!</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"{em('ic_diamond')} <b>نام سرویس:</b> {sub.name}\n"
        f"{em('ic_chart')} <b>حجم کل:</b> {format_bytes(int(sub.traffic_bytes))}\n"
        f"{em('ic_clock')} <b>اعتبار تا:</b> {format_jalali(sub.expire_at)}\n\n"
        f"{em('ic_link')} <b>لینک اشتراک (برای کپی لمس کنید):</b>\n"
        f"<code>{sub.sub_link}</code>\n\n"
        f"💡 از دکمه کپی زیر استفاده کنید یا کد QR را در اپلیکیشن خود اسکن نمایید."
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn(
                    "📋 کپی سریع لینک اشتراک",
                    copy_text=sub.sub_link,
                    style="success",
                    emoji_key="ic_link",
                )
            ],
            [
                styled_btn("📲 دریافت QR Code", callback_data=SubCB(action="qr", sub_id=sub.id).pack(), style="primary", emoji_key="ic_qr"),
                styled_btn("📘 راهنمای اتصال", callback_data=MenuCB(target="guides").pack(), emoji_key="ic_guide"),
            ],
            [
                styled_btn("⚡ خرید اشتراک اصلی", callback_data=MenuCB(target="buy").pack(), style="success", emoji_key="ic_buy"),
                styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack(), emoji_key="ic_back"),
            ],
        ]
    )

    if isinstance(cb.message, Message):
        await send_with_effect(cb.message, text, reply_markup=kb, effect_id=EFFECT_CELEBRATION)
        # Also send QR image right away for maximum delight
        qr_bytes = generate_qr_png(sub.sub_link)
        await cb.message.answer_photo(
            photo=BufferedInputFile(qr_bytes, filename="quantum_test_qr.png"),
            caption=(
                f"{em('ic_qr')} <b>QR Code اکانت تست</b>\n"
                f"• لینک مستقیم Hiddify: <code>{links['hiddify']}</code>"
            ),
            parse_mode="HTML",
        )
