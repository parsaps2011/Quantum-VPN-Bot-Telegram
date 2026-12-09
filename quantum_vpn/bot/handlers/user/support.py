"""Support ticket system handler for users."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.bot.callbacks import AdminCB, MenuCB, TicketCB
from quantum_vpn.bot.keyboards import cancel_kb
from quantum_vpn.bot.states import TicketStates
from quantum_vpn.bot.ui import edit_or_answer, safe_answer_cb, styled_btn
from quantum_vpn.config import get_settings
from quantum_vpn.core.emoji import em
from quantum_vpn.core.formatting import format_jalali, safe_html, to_persian_digits
from quantum_vpn.db.models import Ticket, User
from quantum_vpn.services.tickets import (
    close_ticket,
    create_ticket,
    list_user_tickets,
    reply_ticket,
)

router = Router(name="user_support")

TICKET_CATEGORIES = {
    "connection": "📡 مشکل اتصال / سرعت",
    "payment": "💳 پیگیری پرداخت / فیش",
    "sales": "⚡ مشاوره خرید / تمدید",
    "general": "💬 سوالات عمومی",
}


@router.callback_query(MenuCB.filter(F.target == "support"))
async def cb_support_home(cb: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    await safe_answer_cb(cb)
    tickets = await list_user_tickets(session, db_user.id, limit=8)
    support_user = get_settings().support_username.lstrip("@")

    rows = [
        [styled_btn("✉️ ارسال تیکت جدید", callback_data=TicketCB(action="new").pack(), style="success", emoji_key="ic_support")],
    ]
    for tkt in tickets:
        badge = {"open": "🟡 باز", "answered": "🟢 پاسخ داده‌شده", "closed": "⚪ بسته"}.get(tkt.status, tkt.status)
        rows.append(
            [
                styled_btn(
                    f"#{to_persian_digits(tkt.id)} • {tkt.subject[:28]} ({badge})",
                    callback_data=TicketCB(action="view", ticket_id=tkt.id).pack(),
                )
            ]
        )
    if support_user:
        rows.append([styled_btn("💬 ارتباط مستقیم با پشتیبانی", url=f"https://t.me/{support_user}", style="primary")])
    rows.append([styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack(), emoji_key="ic_back")])

    await edit_or_answer(
        cb,
        (
            f"{em('ic_support')} <b>مرکز پشتیبانی کوانتوم وی‌پی‌ان</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"تیم فنی ما آماده پاسخ‌گویی به سوالات شماست. می‌توانید تیکت جدید ثبت کنید یا تیکت‌های قبلی را پیگیری نمایید:"
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(TicketCB.filter(F.action == "new"))
async def cb_ticket_pick_cat(cb: CallbackQuery) -> None:
    await safe_answer_cb(cb)
    rows = [
        [styled_btn(label, callback_data=TicketCB(action="cat", extra=key).pack(), style="primary")]
        for key, label in TICKET_CATEGORIES.items()
    ]
    rows.append([styled_btn("🔙 بازگشت", callback_data=MenuCB(target="support").pack())])
    await edit_or_answer(
        cb,
        f"{em('ic_support')} <b>موضوع تیکت را انتخاب کنید:</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(TicketCB.filter(F.action == "cat"))
async def cb_ticket_cat_selected(cb: CallbackQuery, callback_data: TicketCB, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(TicketStates.waiting_subject)
    await state.update_data(ticket_category=callback_data.extra)
    await edit_or_answer(
        cb,
        "📝 یک <b>عنوان کوتاه</b> برای تیکت خود بنویسید (مثلاً: مشکل اتصال روی همراه اول):",
        reply_markup=cancel_kb("support"),
    )


@router.message(TicketStates.waiting_subject)
async def msg_ticket_subject(message: Message, state: FSMContext) -> None:
    subj = (message.text or "").strip()
    if len(subj) < 3:
        await message.answer("لطفاً یک عنوان معتبر (حداقل ۳ کاراکتر) ارسال کنید.")
        return
    await state.update_data(ticket_subject=subj[:180])
    await state.set_state(TicketStates.waiting_body)
    await message.answer(
        "💬 حالا <b>توضیحات کامل</b> مشکل یا سوال خود را ارسال کنید:",
        parse_mode="HTML",
        reply_markup=cancel_kb("support"),
    )


@router.message(TicketStates.waiting_body)
async def msg_ticket_body(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    body = (message.text or message.caption or "").strip()
    file_id = message.photo[-1].file_id if message.photo else None
    if not body:
        await message.answer("لطفاً متن توضیحات تیکت را بنویسید.")
        return
    data = await state.get_data()
    tkt = await create_ticket(
        session,
        user_id=db_user.id,
        subject=data.get("ticket_subject", "تیکت پشتیبانی"),
        text=body,
        category=data.get("ticket_category", "general"),
        file_id=file_id,
    )
    await state.clear()
    await message.answer(
        f"{em('ic_success')} <b>تیکت #{to_persian_digits(tkt.id)} ثبت شد!</b>\n"
        f"به محض پاسخ ادمین، پیام آن همین‌جا برای شما ارسال می‌شود.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 بازگشت به پشتیبانی", callback_data=MenuCB(target="support").pack())]]
        ),
    )

    # Notify admins
    for admin_id in get_settings().admin_ids:
        try:
            await message.bot.send_message(
                chat_id=admin_id,
                text=(
                    f"🎧 <b>تیکت جدید #{tkt.id}</b>\n"
                    f"• کاربر: {safe_html(db_user.first_name)} (<code>{db_user.id}</code>)\n"
                    f"• موضوع: <b>{safe_html(tkt.subject)}</b>\n"
                    f"• متن: {safe_html(body[:400])}"
                ),
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            styled_btn(
                                "💬 پاسخ به تیکت",
                                callback_data=AdminCB(section="tkt_reply", target_id=tkt.id).pack(),
                                style="primary",
                            )
                        ]
                    ]
                ),
            )
        except Exception:
            pass


@router.callback_query(TicketCB.filter(F.action == "view"))
async def cb_ticket_view(cb: CallbackQuery, callback_data: TicketCB, session: AsyncSession, db_user: User) -> None:
    tkt = await session.get(Ticket, callback_data.ticket_id)
    if tkt is None or tkt.user_id != db_user.id:
        await safe_answer_cb(cb, "تیکت یافت نشد.", show_alert=True)
        return
    await safe_answer_cb(cb)
    lines = []
    for m in tkt.messages[-10:]:
        who = "👤 شما" if m.sender_role == "user" else "🛡️ پشتیبانی"
        lines.append(f"<b>{who}</b> ({format_jalali(m.created_at)}):\n{safe_html(m.text)}")

    rows = []
    if tkt.status != "closed":
        rows.append(
            [
                styled_btn("💬 ارسال پاسخ", callback_data=TicketCB(action="reply", ticket_id=tkt.id).pack(), style="primary"),
                styled_btn("✅ بستن تیکت", callback_data=TicketCB(action="close", ticket_id=tkt.id).pack(), style="success"),
            ]
        )
    rows.append([styled_btn("🔙 لیست تیکت‌ها", callback_data=MenuCB(target="support").pack())])
    await edit_or_answer(
        cb,
        f"🎧 <b>تیکت #{to_persian_digits(tkt.id)}: {safe_html(tkt.subject)}</b>\n━━━━━━━━━━━━━━━━━━\n"
        + "\n\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(TicketCB.filter(F.action == "reply"))
async def cb_ticket_reply_prompt(cb: CallbackQuery, callback_data: TicketCB, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(TicketStates.waiting_reply)
    await state.update_data(reply_ticket_id=callback_data.ticket_id)
    await edit_or_answer(cb, "💬 پاسخ خود را ارسال کنید:", reply_markup=cancel_kb("support"))


@router.message(TicketStates.waiting_reply)
async def msg_ticket_reply(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    data = await state.get_data()
    tkt_id = int(data.get("reply_ticket_id") or 0)
    await state.clear()
    try:
        await reply_ticket(session, tkt_id, db_user.id, "user", message.text or "")
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await message.answer(
        f"{em('ic_success')} پاسخ شما به تیکت #{to_persian_digits(tkt_id)} ارسال شد.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 مشاهده تیکت", callback_data=TicketCB(action="view", ticket_id=tkt_id).pack())]]
        ),
    )


@router.callback_query(TicketCB.filter(F.action == "close"))
async def cb_ticket_close(cb: CallbackQuery, callback_data: TicketCB, session: AsyncSession, db_user: User) -> None:
    tkt = await session.get(Ticket, callback_data.ticket_id)
    if tkt is None or tkt.user_id != db_user.id:
        await safe_answer_cb(cb, "تیکت یافت نشد.", show_alert=True)
        return
    await close_ticket(session, tkt.id)
    await safe_answer_cb(cb, "تیکت بسته شد. سپاس از همراهی شما ✅", show_alert=True)
    await cb_support_home(cb, state=None, session=session, db_user=db_user) if False else await edit_or_answer(
        cb,
        f"{em('ic_success')} تیکت #{to_persian_digits(tkt.id)} با موفقیت بسته شد.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 بازگشت به پشتیبانی", callback_data=MenuCB(target="support").pack())]]
        ),
    )
