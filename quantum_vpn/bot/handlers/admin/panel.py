"""Comprehensive Admin Panel inside Telegram Bot: KPIs, payments, plans, discounts, users, broadcast, tickets, settings, cards, logs."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, TelegramObject
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.bot.callbacks import AdminCB, MenuCB, SubCB
from quantum_vpn.bot.states import AdminStates
from quantum_vpn.bot.ui import (
    EFFECT_CELEBRATION,
    edit_or_answer,
    safe_answer_cb,
    styled_btn,
)
from quantum_vpn.core.emoji import em, get_emoji_manager
from quantum_vpn.core.formatting import (
    format_jalali,
    format_toman,
    mask_card,
    safe_html,
    to_english_digits,
    to_persian_digits,
)
from quantum_vpn.db.models import Plan, Ticket, User
from quantum_vpn.services.audit import list_audit_logs, record_audit
from quantum_vpn.services.broadcast import (
    SEGMENTS,
    create_broadcast,
    resolve_segment_user_ids,
)
from quantum_vpn.services.discounts import (
    create_discount,
    end_discount_manually,
    list_discounts,
)
from quantum_vpn.services.gift_cards import create_gift_card
from quantum_vpn.services.orders import (
    approve_card_payment,
    list_pending_card_payments,
    reject_card_payment,
)
from quantum_vpn.services.plans import create_plan, list_plans, update_plan
from quantum_vpn.services.settings import (
    add_bank_card,
    get_all_settings,
    list_bank_cards,
    set_setting,
    toggle_bank_card,
)
from quantum_vpn.services.stats import get_admin_stats
from quantum_vpn.services.tickets import list_open_tickets, reply_ticket
from quantum_vpn.services.users import get_user, search_users, set_ban_status
from quantum_vpn.services.wallet import adjust_balance


class AdminOnlyFilter(BaseFilter):
    async def __call__(self, event: TelegramObject, db_user: User | None = None) -> bool:
        return bool(db_user and db_user.is_admin)


router = Router(name="admin_panel")
router.message.filter(AdminOnlyFilter())
router.callback_query.filter(AdminOnlyFilter())


async def _render_admin_home(event: Message | CallbackQuery, session: AsyncSession) -> None:
    st = await get_admin_stats(session)
    emoji_info = get_emoji_manager().summary()
    text = (
        f"{em('ic_admin')} <b>پنل مدیریت کوانتوم وی‌پی‌ان</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"👥 <b>کاربران:</b> {to_persian_digits(st['total_users'])} (۲۴ساعت اخیر: +{to_persian_digits(st['new_users_24h'])})\n"
        f"🛰️ <b>اشتراک‌ها:</b> {to_persian_digits(st['active_subs'])} فعال | {to_persian_digits(st['expired_subs'])} منقضی\n"
        f"🧪 <b>تبدیل تست به خرید:</b> {to_persian_digits(st['trial_conversion_pct'])}٪\n"
        f"💰 <b>درآمد امروز:</b> {format_toman(st['revenue_today'])}\n"
        f"📊 <b>درآمد ماه:</b> {format_toman(st['revenue_month'])} | <b>کل:</b> {format_toman(st['revenue_total'])}\n"
        f"✨ <b>ایموجی اختصاصی:</b> {to_persian_digits(emoji_info['configured'])}/{to_persian_digits(emoji_info['total'])}\n"
        f"━━━━━━━━━━━━━━━━━━"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn(
                    f"💳 فیش‌های در انتظار ({to_persian_digits(st['pending_payments'])})",
                    callback_data=AdminCB(section="payments").pack(),
                    style="primary" if st["pending_payments"] else None,
                ),
                styled_btn(
                    f"🎧 تیکت‌های باز ({to_persian_digits(st['open_tickets'])})",
                    callback_data=AdminCB(section="tickets").pack(),
                    style="primary" if st["open_tickets"] else None,
                ),
            ],
            [
                styled_btn("📦 مدیریت پلن‌ها و قیمت‌ها", callback_data=AdminCB(section="plans").pack()),
                styled_btn("🏷️ کدهای تخفیف و آفرها", callback_data=AdminCB(section="discounts").pack()),
            ],
            [
                styled_btn("👥 مدیریت کاربران", callback_data=AdminCB(section="users").pack()),
                styled_btn("📢 ارسال پیام همگانی / هدفمند", callback_data=AdminCB(section="broadcast").pack(), style="primary"),
            ],
            [
                styled_btn("🎁 ساخت کارت هدیه", callback_data=AdminCB(section="gift_new").pack()),
                styled_btn("🏦 مدیریت کارت‌های بانکی", callback_data=AdminCB(section="cards").pack()),
            ],
            [
                styled_btn("⚙️ تنظیمات سیستم", callback_data=AdminCB(section="settings").pack()),
                styled_btn("🧾 لاگ‌های سیستم", callback_data=AdminCB(section="logs").pack()),
            ],
            [styled_btn("🔙 منوی اصلی ربات", callback_data=MenuCB(target="main").pack())],
        ]
    )
    await edit_or_answer(event, text, reply_markup=kb)


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    await _render_admin_home(message, session)


@router.callback_query(AdminCB.filter(F.section == "home"))
async def cb_admin_home(cb: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    await safe_answer_cb(cb)
    await _render_admin_home(cb, session)


# ---------------- PAYMENTS REVIEW ----------------
@router.callback_query(AdminCB.filter(F.section == "payments"))
async def cb_admin_payments(cb: CallbackQuery, session: AsyncSession) -> None:
    await safe_answer_cb(cb)
    pending = await list_pending_card_payments(session, limit=15)
    rows = []
    if not pending:
        text = "✅ هیچ فیش کارت‌به‌کارتی در صف انتظار نیست."
    else:
        text = f"💳 <b>فیش‌های کارت‌به‌کارت در انتظار تایید ({to_persian_digits(len(pending))})</b>\n━━━━━━━━━━━━━━━━━━\n"
        for p in pending:
            text += f"• فیش <b>#{p.id}</b> | کاربر <code>{p.user_id}</code> | مبلغ <b>{format_toman(int(p.amount))}</b>\n"
            rows.append(
                [
                    styled_btn(f"✅ تایید #{p.id}", callback_data=AdminCB(section="pay_ok", target_id=p.id).pack(), style="success"),
                    styled_btn(f"❌ رد #{p.id}", callback_data=AdminCB(section="pay_no", target_id=p.id).pack(), style="danger"),
                ]
            )
    rows.append([styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())])
    await edit_or_answer(cb, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(AdminCB.filter(F.section == "pay_ok"))
async def cb_admin_pay_approve(
    cb: CallbackQuery,
    callback_data: AdminCB,
    session: AsyncSession,
    db_user: User,
) -> None:
    try:
        res = await approve_card_payment(session, callback_data.target_id, admin_id=db_user.id)
    except ValueError as exc:
        await safe_answer_cb(cb, str(exc), show_alert=True)
        return

    if res.already_processed:
        await safe_answer_cb(cb, "این فیش قبلاً تایید شده است.", show_alert=True)
        return

    await safe_answer_cb(cb, f"فیش #{res.payment.id} تایید و سفارش اجرا شد ✅", show_alert=True)
    # Notify the customer immediately
    try:
        if res.subscription:
            user_kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [styled_btn("📋 کپی لینک اشتراک", copy_text=res.subscription.sub_link, style="success")],
                    [styled_btn("🛰️ مدیریت اشتراک", callback_data=SubCB(action="detail", sub_id=res.subscription.id).pack(), style="primary")],
                ]
            )
            await cb.bot.send_message(
                chat_id=res.order.user_id,
                text=(
                    f"{em('ic_success')} <b>پرداخت شما تایید و اشتراک فعال شد!</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"• <b>سفارش:</b> #{to_persian_digits(res.order.id)}\n"
                    f"• <b>اشتراک:</b> {safe_html(res.subscription.name)}\n"
                    f"• <b>لینک اشتراک:</b>\n<code>{res.subscription.sub_link}</code>"
                ),
                parse_mode="HTML",
                reply_markup=user_kb,
                message_effect_id=EFFECT_CELEBRATION,
            )
        else:
            await cb.bot.send_message(
                chat_id=res.order.user_id,
                text=f"{em('ic_success')} فیش #{to_persian_digits(res.payment.id)} تایید شد و <b>{format_toman(int(res.order.amount))}</b> به کیف پول شما واریز گردید!",
                parse_mode="HTML",
            )
    except Exception:
        pass
    await cb_admin_payments(cb, session)


@router.callback_query(AdminCB.filter(F.section == "pay_no"))
async def cb_admin_pay_reject_prompt(cb: CallbackQuery, callback_data: AdminCB, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(AdminStates.waiting_reject_reason)
    await state.update_data(reject_payment_id=callback_data.target_id)
    await edit_or_answer(
        cb,
        f"❌ دلیل رد فیش #{callback_data.target_id} را بنویسید (به کاربر نمایش داده می‌شود):",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 انصراف", callback_data=AdminCB(section="payments").pack())]]
        ),
    )


@router.message(AdminStates.waiting_reject_reason)
async def msg_admin_pay_reject(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    data = await state.get_data()
    pid = int(data.get("reject_payment_id") or 0)
    reason = (message.text or "فیش تایید نشد.").strip()
    await state.clear()
    try:
        p = await reject_card_payment(session, pid, admin_id=db_user.id, reason=reason)
    except ValueError as exc:
        await message.answer(str(exc))
        return
    try:
        await message.bot.send_message(
            chat_id=p.user_id,
            text=f"{em('ic_error')} <b>فیش #{to_persian_digits(p.id)} تایید نشد.</b>\n• دلیل: {safe_html(reason)}",
            parse_mode="HTML",
        )
    except Exception:
        pass
    await message.answer(f"❌ فیش #{p.id} رد شد و به کاربر اطلاع داده شد.")


# ---------------- PLANS MANAGEMENT ----------------
@router.callback_query(AdminCB.filter(F.section == "plans"))
async def cb_admin_plans(cb: CallbackQuery, session: AsyncSession) -> None:
    await safe_answer_cb(cb)
    plans = await list_plans(session, active_only=False)
    rows = [
        [styled_btn("➕ افزودن پلن جدید", callback_data=AdminCB(section="plan_new").pack(), style="success")]
    ]
    for p in plans:
        st = "🟢" if p.is_active else "🔴"
        rows.append(
            [
                styled_btn(
                    f"{st} {p.title} ({format_toman(int(p.price))})",
                    callback_data=AdminCB(section="plan_price", target_id=p.id).pack(),
                ),
                styled_btn(
                    "تغییر وضعیت",
                    callback_data=AdminCB(section="plan_toggle", target_id=p.id).pack(),
                ),
            ]
        )
    rows.append([styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())])
    await edit_or_answer(
        cb,
        "📦 <b>مدیریت پلن‌ها و قیمت‌ها</b>\nبرای ویرایش قیمت روی نام پلن کلیک کنید:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(AdminCB.filter(F.section == "plan_toggle"))
async def cb_admin_plan_toggle(cb: CallbackQuery, callback_data: AdminCB, session: AsyncSession, db_user: User) -> None:
    plan = await session.get(Plan, callback_data.target_id)
    if plan:
        await update_plan(session, plan.id, is_active=not plan.is_active)
        await record_audit(session, "plan_toggled", db_user.id, "admin", "plan", plan.id, {"is_active": plan.is_active})
    await safe_answer_cb(cb, "وضعیت پلن تغییر کرد ✅")
    await cb_admin_plans(cb, session)


@router.callback_query(AdminCB.filter(F.section == "plan_price"))
async def cb_admin_plan_price_prompt(cb: CallbackQuery, callback_data: AdminCB, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(AdminStates.waiting_plan_price)
    await state.update_data(edit_plan_id=callback_data.target_id)
    await edit_or_answer(
        cb,
        f"💰 قیمت جدید پلن #{callback_data.target_id} را به <b>تومان</b> ارسال کنید (مثلاً <code>229000</code>):",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 انصراف", callback_data=AdminCB(section="plans").pack())]]
        ),
    )


@router.message(AdminStates.waiting_plan_price)
async def msg_admin_plan_price(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    raw = to_english_digits((message.text or "").replace(",", "").strip())
    data = await state.get_data()
    pid = int(data.get("edit_plan_id") or 0)
    await state.clear()
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("عدد معتبر وارد کنید.")
        return
    plan = await update_plan(session, pid, price=int(raw))
    if plan:
        await record_audit(session, "plan_price_updated", db_user.id, "admin", "plan", plan.id, {"price": int(raw)})
        await message.answer(f"✅ قیمت پلن «{safe_html(plan.title)}» به {format_toman(int(raw))} تغییر یافت.", parse_mode="HTML")


@router.callback_query(AdminCB.filter(F.section == "plan_new"))
async def cb_admin_plan_new(cb: CallbackQuery, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(AdminStates.waiting_plan_create)
    await edit_or_answer(
        cb,
        (
            "➕ <b>ساخت پلن جدید</b>\n"
            "اطلاعات پلن را در یک خط با جداکننده <code>|</code> ارسال کنید:\n"
            "<code>عنوان | حجم(GB، صفر=نامحدود) | روز | قیمت(تومان) | تعداد دستگاه</code>\n\n"
            "مثال:\n<code>پکیج گیمینگ | 80 | 30 | 259000 | 3</code>"
        ),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 انصراف", callback_data=AdminCB(section="plans").pack())]]
        ),
    )


@router.message(AdminStates.waiting_plan_create)
async def msg_admin_plan_create(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    parts = [p.strip() for p in (message.text or "").split("|")]
    await state.clear()
    if len(parts) < 4:
        await message.answer("فرمت اشتباه است. حداقل ۴ بخش با | وارد کنید.")
        return
    try:
        title = parts[0]
        gb = int(to_english_digits(parts[1]))
        days = int(to_english_digits(parts[2]))
        price = int(to_english_digits(parts[3].replace(",", "")))
        devices = int(to_english_digits(parts[4])) if len(parts) >= 5 else 2
        plan = await create_plan(session, title=title, traffic_gb=gb, days=days, price=price, max_devices=devices)
        await record_audit(session, "plan_created", db_user.id, "admin", "plan", plan.id, {"title": title, "price": price})
        await message.answer(f"✅ پلن «{safe_html(plan.title)}» با موفقیت ساخته شد!", parse_mode="HTML")
    except Exception as exc:
        await message.answer(f"خطا: {exc}")


# ---------------- DISCOUNTS & OFFERS ----------------
@router.callback_query(AdminCB.filter(F.section == "discounts"))
async def cb_admin_discounts(cb: CallbackQuery, session: AsyncSession) -> None:
    await safe_answer_cb(cb)
    dcs = await list_discounts(session)
    rows = [[styled_btn("➕ ساخت کد تخفیف جدید", callback_data=AdminCB(section="disc_new").pack(), style="success")]]
    lines = []
    for d in dcs[:12]:
        st = "🟢 فعال" if d.is_active else "🔴 پایان‌یافته"
        val_txt = f"{d.value}٪" if d.kind == "percent" else format_toman(d.value)
        lim_txt = f"{d.used_count}/{d.max_uses}" if d.max_uses else f"{d.used_count}/∞"
        lines.append(f"• <code>{d.code}</code> ({val_txt}) | مصرف: {lim_txt} | {st}")
        if d.is_active:
            rows.append(
                [
                    styled_btn(
                        f"🛑 پایان فوری {d.code}",
                        callback_data=AdminCB(section="disc_end", target_id=d.id).pack(),
                        style="danger",
                    )
                ]
            )
    rows.append([styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())])
    body = "\n".join(lines) if lines else "هنوز کد تخفیفی ساخته نشده است."
    await edit_or_answer(
        cb,
        f"🏷️ <b>کدهای تخفیف و کمپین‌ها</b>\n━━━━━━━━━━━━━━━━━━\n{body}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(AdminCB.filter(F.section == "disc_end"))
async def cb_admin_disc_end(cb: CallbackQuery, callback_data: AdminCB, session: AsyncSession, db_user: User) -> None:
    dc = await end_discount_manually(session, callback_data.target_id)
    if dc:
        await record_audit(session, "discount_ended_manually", db_user.id, "admin", "discount", dc.id, {"code": dc.code})
    await safe_answer_cb(cb, "کد تخفیف فوراً متوقف شد 🛑", show_alert=True)
    await cb_admin_discounts(cb, session)


@router.callback_query(AdminCB.filter(F.section == "disc_new"))
async def cb_admin_disc_new(cb: CallbackQuery, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(AdminStates.waiting_discount_create)
    await edit_or_answer(
        cb,
        (
            "➕ <b>ساخت کد تخفیف جدید</b>\n"
            "با فرمت زیر ارسال کنید:\n"
            "<code>کد | percent یا fixed | مقدار | سقف کل(0=نامحدود) | مدت به ساعت(0=نامحدود)</code>\n\n"
            "مثال (۲۰٪ تخفیف برای ۲۰ کاربر تا ۴۸ ساعت):\n"
            "<code>QUANTUM20 | percent | 20 | 20 | 48</code>"
        ),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 انصراف", callback_data=AdminCB(section="discounts").pack())]]
        ),
    )


@router.message(AdminStates.waiting_discount_create)
async def msg_admin_disc_create(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    parts = [p.strip() for p in (message.text or "").split("|")]
    await state.clear()
    if len(parts) < 3:
        await message.answer("فرمت اشتباه است.")
        return
    try:
        code = parts[0].upper()
        kind = parts[1].lower()
        val = int(to_english_digits(parts[2]))
        max_uses = int(to_english_digits(parts[3])) if len(parts) >= 4 else 0
        hours = int(to_english_digits(parts[4])) if len(parts) >= 5 else 0
        ends_at = datetime.now(timezone.utc) + timedelta(hours=hours) if hours > 0 else None
        dc = await create_discount(
            session,
            code=code,
            kind=kind,
            value=val,
            max_uses=max_uses if max_uses > 0 else None,
            ends_at=ends_at,
            created_by=db_user.id,
        )
        await record_audit(session, "discount_created", db_user.id, "admin", "discount", dc.id, {"code": dc.code})
        await message.answer(f"✅ کد تخفیف <code>{dc.code}</code> ساخته شد!", parse_mode="HTML")
    except Exception as exc:
        await message.answer(f"خطا: {exc}")


# ---------------- GIFT CARDS ----------------
@router.callback_query(AdminCB.filter(F.section == "gift_new"))
async def cb_admin_gift_prompt(cb: CallbackQuery, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(AdminStates.waiting_gift_create)
    await edit_or_answer(
        cb,
        "🎁 مبلغ کارت هدیه را به <b>تومان</b> ارسال کنید (مثلاً <code>100000</code>):",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 انصراف", callback_data=AdminCB(section="home").pack())]]
        ),
    )


@router.message(AdminStates.waiting_gift_create)
async def msg_admin_gift_create(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    raw = to_english_digits((message.text or "").replace(",", "").strip())
    await state.clear()
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("مبلغ معتبر نیست.")
        return
    gc = await create_gift_card(session, amount=int(raw), created_by=db_user.id)
    await record_audit(session, "gift_card_created", db_user.id, "admin", "gift_card", gc.id, {"amount": int(raw)})
    await message.answer(
        f"🎁 <b>کارت هدیه جدید ساخته شد!</b>\n• کد: <code>{gc.code}</code>\n• مبلغ: <b>{format_toman(int(gc.amount))}</b>",
        parse_mode="HTML",
    )


# ---------------- USERS MANAGEMENT ----------------
@router.callback_query(AdminCB.filter(F.section == "users"))
async def cb_admin_users_prompt(cb: CallbackQuery, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(AdminStates.waiting_user_search)
    await edit_or_answer(
        cb,
        "👥 آیدی عددی، یوزرنیم یا نام کاربر را برای جستجو ارسال کنید:",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())]]
        ),
    )


@router.message(AdminStates.waiting_user_search)
async def msg_admin_user_search(message: Message, state: FSMContext, session: AsyncSession) -> None:
    q = (message.text or "").strip()
    await state.clear()
    users = await search_users(session, q, limit=10)
    if not users:
        await message.answer("کاربری یافت نشد.")
        return
    rows = [
        [
            styled_btn(
                f"{'⛔ ' if u.is_banned else '👤 '}{u.first_name} ({u.id}) | {format_toman(int(u.balance))}",
                callback_data=AdminCB(section="user_view", target_id=u.id).pack(),
            )
        ]
        for u in users
    ]
    rows.append([styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())])
    await message.answer("نتایج جستجو:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(AdminCB.filter(F.section == "user_view"))
async def cb_admin_user_view(cb: CallbackQuery, callback_data: AdminCB, session: AsyncSession) -> None:
    u = await get_user(session, callback_data.target_id)
    if u is None:
        await safe_answer_cb(cb, "کاربر یافت نشد.", show_alert=True)
        return
    await safe_answer_cb(cb)
    text = (
        f"👤 <b>پروفایل کاربر <code>{u.id}</code></b>\n"
        f"• نام: {safe_html(u.first_name)} (@{safe_html(u.username or '-')})\n"
        f"• موجودی: <b>{format_toman(int(u.balance))}</b>\n"
        f"• کل خرید: {format_toman(int(u.total_spent))} | سطح: {u.loyalty_tier}\n"
        f"• وضعیت: {'⛔ مسدود' if u.is_banned else '🟢 فعال'} | تست: {'مصرف‌شده' if u.test_used else 'نداده'}"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("💰 تغییر موجودی", callback_data=AdminCB(section="user_bal", target_id=u.id).pack(), style="primary"),
                styled_btn(
                    "🔓 رفع مسدودیت" if u.is_banned else "⛔ مسدودسازی",
                    callback_data=AdminCB(section="user_ban", target_id=u.id).pack(),
                    style="success" if u.is_banned else "danger",
                ),
            ],
            [styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())],
        ]
    )
    await edit_or_answer(cb, text, reply_markup=kb)


@router.callback_query(AdminCB.filter(F.section == "user_ban"))
async def cb_admin_user_ban(cb: CallbackQuery, callback_data: AdminCB, session: AsyncSession, db_user: User) -> None:
    u = await get_user(session, callback_data.target_id)
    if u is None:
        return
    await set_ban_status(session, u.id, banned=not u.is_banned, reason="توسط ادمین")
    await record_audit(session, "user_ban_toggled", db_user.id, "admin", "user", u.id, {"banned": u.is_banned})
    await safe_answer_cb(cb, "وضعیت کاربر تغییر یافت ✅")
    await cb_admin_user_view(cb, callback_data, session)


@router.callback_query(AdminCB.filter(F.section == "user_bal"))
async def cb_admin_user_bal_prompt(cb: CallbackQuery, callback_data: AdminCB, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(AdminStates.waiting_user_balance)
    await state.update_data(bal_user_id=callback_data.target_id)
    await edit_or_answer(
        cb,
        f"💰 مبلغ تغییر موجودی کاربر <code>{callback_data.target_id}</code> را به تومان ارسال کنید:\n(عدد مثبت برای افزایش مثل <code>50000</code> و منفی برای کسر مثل <code>-20000</code>)",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 انصراف", callback_data=AdminCB(section="home").pack())]]
        ),
    )


@router.message(AdminStates.waiting_user_balance)
async def msg_admin_user_bal(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    raw = to_english_digits((message.text or "").replace(",", "").strip())
    data = await state.get_data()
    uid = int(data.get("bal_user_id") or 0)
    await state.clear()
    try:
        delta = int(raw)
        tx = await adjust_balance(session, uid, delta, f"تنظیم دستی توسط ادمین {db_user.id}", db_user.id)
        await record_audit(session, "user_balance_adjusted", db_user.id, "admin", "user", uid, {"delta": delta})
        await message.answer(f"✅ موجودی جدید کاربر <code>{uid}</code>: <b>{format_toman(int(tx.balance_after))}</b>", parse_mode="HTML")
    except Exception as exc:
        await message.answer(f"خطا: {exc}")


# ---------------- TARGETED BROADCAST ----------------
@router.callback_query(AdminCB.filter(F.section == "broadcast"))
async def cb_admin_broadcast_segments(cb: CallbackQuery, session: AsyncSession) -> None:
    await safe_answer_cb(cb)
    rows = []
    for seg_key, seg_label in SEGMENTS.items():
        if seg_key == "specific_ids":
            cnt_txt = "دستی"
        else:
            ids = await resolve_segment_user_ids(session, seg_key)
            cnt_txt = f"{to_persian_digits(len(ids))} نفر"
        rows.append(
            [
                styled_btn(
                    f"🎯 {seg_label} ({cnt_txt})",
                    callback_data=AdminCB(section="bc_seg", extra=seg_key).pack(),
                )
            ]
        )
    rows.append([styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())])
    await edit_or_answer(
        cb,
        "📢 <b>ارسال پیام هدفمند به کاربران</b>\nابتدا گروه هدف (سگمنت) را انتخاب کنید:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(AdminCB.filter(F.section == "bc_seg"))
async def cb_admin_bc_seg_chosen(cb: CallbackQuery, callback_data: AdminCB, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    seg = callback_data.extra
    await state.update_data(bc_segment=seg)
    if seg == "specific_ids":
        await state.set_state(AdminStates.waiting_broadcast_ids)
        await edit_or_answer(
            cb,
            "🔢 آیدی عددی کاربران هدف را با کاما یا فاصله جدا کرده و ارسال کنید (مثلاً <code>12345, 67890</code>):",
        )
        return
    await state.set_state(AdminStates.waiting_broadcast_text)
    await edit_or_answer(
        cb,
        f"✍️ متن (یا عکس با کپشن) پیام برای گروه <b>{SEGMENTS.get(seg, seg)}</b> را ارسال کنید:",
    )


@router.message(AdminStates.waiting_broadcast_ids)
async def msg_admin_bc_ids(message: Message, state: FSMContext) -> None:
    raw = to_english_digits((message.text or "").replace(",", " "))
    ids = [int(p) for p in raw.split() if p.isdigit()]
    if not ids:
        await message.answer("هیچ آیدی معتبری یافت نشد. دوباره ارسال کنید.")
        return
    await state.update_data(bc_user_ids=ids)
    await state.set_state(AdminStates.waiting_broadcast_text)
    await message.answer(f"✅ {to_persian_digits(len(ids))} کاربر انتخاب شدند. حالا متن پیام را ارسال کنید:")


@router.message(AdminStates.waiting_broadcast_text)
async def msg_admin_bc_send(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    data = await state.get_data()
    seg = data.get("bc_segment", "all")
    params = {"user_ids": data.get("bc_user_ids", [])} if seg == "specific_ids" else {}
    text = (message.text or message.caption or "").strip()
    photo_id = message.photo[-1].file_id if message.photo else None
    await state.clear()
    if not text and not photo_id:
        await message.answer("پیام خالی است.")
        return

    bc = await create_broadcast(
        session,
        created_by=db_user.id,
        segment=seg,
        text=text,
        photo_file_id=photo_id,
        segment_params=params,
    )
    recipients = await resolve_segment_user_ids(session, seg, params)
    bc.status = "running"
    sent, failed = 0, 0
    for uid in recipients:
        try:
            if photo_id:
                await message.bot.send_photo(chat_id=uid, photo=photo_id, caption=text, parse_mode="HTML")
            else:
                await message.bot.send_message(chat_id=uid, text=text, parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.04)

    bc.sent_count = sent
    bc.failed_count = failed
    bc.status = "completed"
    bc.finished_at = datetime.now(timezone.utc)
    await record_audit(
        session,
        "broadcast_completed",
        db_user.id,
        "admin",
        "broadcast",
        bc.id,
        {"segment": seg, "sent": sent, "failed": failed},
        notify_channel=True,
    )
    await message.answer(
        f"📢 <b>ارسال پیام #{bc.id} تکمیل شد!</b>\n"
        f"• موفق: <b>{to_persian_digits(sent)}</b> | ناموفق: <b>{to_persian_digits(failed)}</b>",
        parse_mode="HTML",
    )


# ---------------- TICKETS ----------------
@router.callback_query(AdminCB.filter(F.section == "tickets"))
async def cb_admin_tickets(cb: CallbackQuery, session: AsyncSession) -> None:
    await safe_answer_cb(cb)
    tkts = await list_open_tickets(session, limit=15)
    rows = []
    if not tkts:
        text = "✅ هیچ تیکت بازی وجود ندارد."
    else:
        text = f"🎧 <b>تیکت‌های باز ({to_persian_digits(len(tkts))})</b>\nبرای پاسخ روی تیکت کلیک کنید:"
        for t in tkts:
            rows.append(
                [
                    styled_btn(
                        f"#{t.id} • {t.subject[:30]} (کاربر {t.user_id})",
                        callback_data=AdminCB(section="tkt_reply", target_id=t.id).pack(),
                    )
                ]
            )
    rows.append([styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())])
    await edit_or_answer(cb, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(AdminCB.filter(F.section == "tkt_reply"))
async def cb_admin_tkt_reply_prompt(cb: CallbackQuery, callback_data: AdminCB, state: FSMContext, session: AsyncSession) -> None:
    tkt = await session.get(Ticket, callback_data.target_id)
    if tkt is None:
        await safe_answer_cb(cb, "تیکت یافت نشد.", show_alert=True)
        return
    await safe_answer_cb(cb)
    await state.set_state(AdminStates.waiting_ticket_reply)
    await state.update_data(admin_reply_ticket_id=tkt.id)
    last_msg = tkt.messages[-1].text if tkt.messages else ""
    await edit_or_answer(
        cb,
        f"🎧 <b>تیکت #{tkt.id}: {safe_html(tkt.subject)}</b>\n"
        f"آخرین پیام کاربر:\n<blockquote>{safe_html(last_msg)}</blockquote>\n\n"
        f"✍️ پاسخ خود را ارسال کنید:",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 انصراف", callback_data=AdminCB(section="tickets").pack())]]
        ),
    )


@router.message(AdminStates.waiting_ticket_reply)
async def msg_admin_tkt_reply(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    data = await state.get_data()
    tkt_id = int(data.get("admin_reply_ticket_id") or 0)
    reply_text = (message.text or "").strip()
    await state.clear()
    try:
        tkt = await reply_ticket(session, tkt_id, db_user.id, "admin", reply_text)
    except ValueError as exc:
        await message.answer(str(exc))
        return
    try:
        await message.bot.send_message(
            chat_id=tkt.user_id,
            text=(
                f"🎧 <b>پاسخ جدید پشتیبانی برای تیکت #{to_persian_digits(tkt.id)}</b>\n"
                f"• موضوع: {safe_html(tkt.subject)}\n\n"
                f"{safe_html(reply_text)}"
            ),
            parse_mode="HTML",
        )
    except Exception:
        pass
    await message.answer(f"✅ پاسخ به تیکت #{tkt.id} ارسال و به کاربر اطلاع داده شد.")


# ---------------- SETTINGS, BANK CARDS, LOGS ----------------
@router.callback_query(AdminCB.filter(F.section == "settings"))
async def cb_admin_settings(cb: CallbackQuery, session: AsyncSession) -> None:
    await safe_answer_cb(cb)
    s = await get_all_settings(session)
    toggles = [
        ("sales_enabled", "فروش اشتراک"),
        ("test_enabled", "اکانت تست رایگان"),
        ("maintenance_mode", "حالت تعمیرات"),
        ("card_payment_enabled", "پرداخت کارت‌به‌کارت"),
        ("gateway_payment_enabled", "درگاه پرداخت آنلاین"),
    ]
    rows = []
    for key, label in toggles:
        on = bool(s.get(key))
        rows.append(
            [
                styled_btn(
                    f"{'🟢' if on else '🔴'} {label}: {'روشن' if on else 'خاموش'}",
                    callback_data=AdminCB(section="set_toggle", extra=key).pack(),
                    style="success" if on else "danger",
                )
            ]
        )
    rows.append([styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())])
    await edit_or_answer(cb, "⚙️ <b>تنظیمات سیستم</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(AdminCB.filter(F.section == "set_toggle"))
async def cb_admin_set_toggle(cb: CallbackQuery, callback_data: AdminCB, session: AsyncSession, db_user: User) -> None:
    key = callback_data.extra
    s = await get_all_settings(session)
    new_val = not bool(s.get(key))
    await set_setting(session, key, new_val)
    await record_audit(session, "setting_toggled", db_user.id, "admin", "setting", key, {"value": new_val})
    await safe_answer_cb(cb, "تنظیم ذخیره شد ✅")
    await cb_admin_settings(cb, session)


@router.callback_query(AdminCB.filter(F.section == "cards"))
async def cb_admin_cards(cb: CallbackQuery, session: AsyncSession) -> None:
    await safe_answer_cb(cb)
    cards = await list_bank_cards(session, active_only=False)
    rows = [[styled_btn("➕ افزودن کارت بانکی جدید", callback_data=AdminCB(section="card_new").pack(), style="success")]]
    for c in cards:
        st = "🟢" if c.is_active else "🔴"
        rows.append(
            [
                styled_btn(
                    f"{st} {mask_card(c.card_number)} ({c.holder_name})",
                    callback_data=AdminCB(section="card_toggle", target_id=c.id).pack(),
                )
            ]
        )
    rows.append([styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())])
    await edit_or_answer(cb, "🏦 <b>مدیریت کارت‌های بانکی</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(AdminCB.filter(F.section == "card_toggle"))
async def cb_admin_card_toggle(cb: CallbackQuery, callback_data: AdminCB, session: AsyncSession) -> None:
    await toggle_bank_card(session, callback_data.target_id)
    await safe_answer_cb(cb, "وضعیت کارت تغییر کرد ✅")
    await cb_admin_cards(cb, session)


@router.callback_query(AdminCB.filter(F.section == "card_new"))
async def cb_admin_card_new(cb: CallbackQuery, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(AdminStates.waiting_card_create)
    await edit_or_answer(
        cb,
        "🏦 اطلاعات کارت جدید را با فرمت زیر ارسال کنید:\n<code>شماره کارت | نام صاحب حساب | نام بانک</code>",
    )


@router.message(AdminStates.waiting_card_create)
async def msg_admin_card_create(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    parts = [p.strip() for p in (message.text or "").split("|")]
    await state.clear()
    if len(parts) < 2:
        await message.answer("فرمت اشتباه است.")
        return
    card = await add_bank_card(session, parts[0], parts[1], parts[2] if len(parts) >= 3 else "")
    await record_audit(session, "bank_card_added", db_user.id, "admin", "bank_card", card.id)
    await message.answer(f"✅ کارت <code>{mask_card(card.card_number)}</code> اضافه شد.", parse_mode="HTML")


@router.callback_query(AdminCB.filter(F.section == "logs"))
async def cb_admin_logs(cb: CallbackQuery, session: AsyncSession) -> None:
    await safe_answer_cb(cb)
    logs = await list_audit_logs(session, limit=15)
    if not logs:
        body = "لاگی ثبت نشده است."
    else:
        body = "\n".join(
            f"• <code>{l.action}</code> | {l.actor_role}:{l.actor_id} | {format_jalali(l.created_at)}"
            for l in logs
        )
    await edit_or_answer(
        cb,
        f"🧾 <b>۱۵ لاگ اخیر سیستم</b>\n━━━━━━━━━━━━━━━━━━\n{body}",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 پنل مدیریت", callback_data=AdminCB(section="home").pack())]]
        ),
    )
