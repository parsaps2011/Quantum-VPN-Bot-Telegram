"""Buy subscription flow: operator-aware advisor, plan catalog, discount codes, wallet/card/gateway checkout."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.bot.callbacks import AdminCB, MenuCB, OperatorCB, PlanCB, SubCB
from quantum_vpn.bot.keyboards import cancel_kb
from quantum_vpn.bot.states import BuyStates
from quantum_vpn.bot.ui import (
    EFFECT_CELEBRATION,
    edit_or_answer,
    safe_answer_cb,
    send_with_effect,
    styled_btn,
)
from quantum_vpn.config import get_settings
from quantum_vpn.core.emoji import em
from quantum_vpn.core.formatting import (
    format_toman,
    mask_card,
    safe_html,
    to_persian_digits,
)
from quantum_vpn.db.models import User
from quantum_vpn.services.discounts import validate_discount
from quantum_vpn.services.orders import (
    create_order,
    initiate_gateway_payment,
    pay_order_with_wallet,
    submit_card_receipt,
    verify_gateway_callback,
)
from quantum_vpn.services.plans import OPERATORS, get_plan, list_plans
from quantum_vpn.services.settings import get_setting, list_bank_cards
from quantum_vpn.services.users import get_loyalty_info, set_preferred_operator

router = Router(name="user_buy")


@router.callback_query(MenuCB.filter(F.target == "buy"))
async def cb_buy_entry(cb: CallbackQuery, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    await state.clear()
    if not await get_setting(session, "sales_enabled", True):
        await safe_answer_cb(cb, "فروش اشتراک موقتاً غیرفعال است.", show_alert=True)
        return
    await safe_answer_cb(cb)

    text = (
        f"{em('ic_buy')} <b>فروشگاه هوشمند کوانتوم وی‌پی‌ان</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"برای پیشنهاد بهترین سرور و پروتکل با کمترین پینگ، <b>اپراتور اینترنت خود</b> را انتخاب کنید یا مستقیم همه پلن‌ها را ببینید:"
    )
    rows = [
        [
            styled_btn("🟡 ایرانسل", callback_data=OperatorCB(action="select", operator="irancell").pack(), emoji_key="op_irancell"),
            styled_btn("🔵 همراه اول", callback_data=OperatorCB(action="select", operator="mci").pack(), emoji_key="op_mci"),
        ],
        [
            styled_btn("🟣 رایتل", callback_data=OperatorCB(action="select", operator="rightel").pack(), emoji_key="op_rightel"),
            styled_btn("🌐 وای‌فای / مخابرات / شاتل", callback_data=OperatorCB(action="select", operator="adsl").pack(), emoji_key="op_adsl"),
        ],
        [
            styled_btn("⚡ مشاهده همه پلن‌ها", callback_data=OperatorCB(action="select", operator="all").pack(), style="primary", emoji_key="ic_buy"),
        ],
        [
            styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack(), emoji_key="ic_back"),
        ],
    ]
    await edit_or_answer(cb, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(OperatorCB.filter(F.action == "select"))
async def cb_select_operator(
    cb: CallbackQuery,
    callback_data: OperatorCB,
    session: AsyncSession,
    db_user: User,
) -> None:
    await safe_answer_cb(cb)
    op = None if callback_data.operator == "all" else callback_data.operator
    if op:
        await set_preferred_operator(session, db_user.id, op)

    plans = await list_plans(session, active_only=True, operator=op)
    if not plans:
        await edit_or_answer(
            cb,
            f"{em('ic_warning')} در حال حاضر پلن فعالی در این دسته موجود نیست.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[styled_btn("🔙 بازگشت", callback_data=MenuCB(target="buy").pack())]]
            ),
        )
        return

    op_note = ""
    if op and op in OPERATORS:
        op_note = f"\n{em(OPERATORS[op]['emoji_key'])} <b>پیشنهاد ویژه {OPERATORS[op]['label']}:</b>\n<i>{OPERATORS[op]['tip']}</i>\n"

    text = (
        f"{em('ic_buy')} <b>انتخاب پلن اشتراک</b>\n"
        f"━━━━━━━━━━━━━━━━━━{op_note}\n"
        f"پلن موردنظر خود را انتخاب کنید:"
    )
    rows = []
    for p in plans:
        star = "⭐ " if p.is_featured else ""
        vol = "نامحدود" if p.traffic_gb == 0 else f"{to_persian_digits(p.traffic_gb)}GB"
        label = f"{star}{p.title} • {vol} | {format_toman(int(p.price))}"
        rows.append(
            [
                styled_btn(
                    label,
                    callback_data=PlanCB(action="view", plan_id=p.id).pack(),
                    style="primary" if p.is_featured else None,
                )
            ]
        )
    rows.append([styled_btn("🔙 تغییر اپراتور", callback_data=MenuCB(target="buy").pack(), emoji_key="ic_back")])
    await edit_or_answer(cb, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


async def _render_checkout_view(
    event: Message | CallbackQuery,
    session: AsyncSession,
    db_user: User,
    plan_id: int,
    discount_code: str | None = None,
    sub_id: int = 0,
    use_wallet: bool = False,
) -> None:
    plan = await get_plan(session, plan_id)
    if plan is None or not plan.is_active:
        await edit_or_answer(event, f"{em('ic_error')} پلن موردنظر یافت نشد یا غیرفعال است.")
        return

    base_price = int(plan.price)
    tier_label, loyalty_pct = get_loyalty_info(db_user.loyalty_tier)
    loyalty_disc = (base_price * loyalty_pct) // 100

    promo_disc = 0
    promo_line = ""
    if discount_code:
        check = await validate_discount(
            session,
            code=discount_code,
            user_id=db_user.id,
            amount=base_price - loyalty_disc,
            plan_id=plan.id,
        )
        if check.valid:
            promo_disc = check.discount_amount
            promo_line = f"{em('ic_tag')} <b>کد تخفیف ({safe_html(discount_code.upper())}):</b> -{format_toman(promo_disc)}\n"
        else:
            promo_line = f"{em('ic_warning')} کد تخفیف نامعتبر: {safe_html(check.error)}\n"

    net = max(0, base_price - loyalty_disc - promo_disc)
    wallet_deduct = min(int(db_user.balance), net) if use_wallet else 0
    payable = max(0, net - wallet_deduct)

    vol = "نامحدود" if plan.traffic_gb == 0 else f"{to_persian_digits(plan.traffic_gb)} گیگابایت"
    action_title = "تمدید اشتراک" if sub_id else "خرید اشتراک جدید"

    text = (
        f"{em('ic_diamond')} <b>پیش‌فاکتور {action_title}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"• <b>پلن:</b> {safe_html(plan.title)}\n"
        f"• <b>حجم:</b> {vol} • <b>مدت:</b> {to_persian_digits(plan.days)} روز\n"
        f"• <b>تعداد دستگاه:</b> {to_persian_digits(plan.max_devices)} کاربره\n"
        f"• <b>لوکیشن:</b> فنلاند 🇫🇮\n"
        f"• <b>پشتیبانی از هوش مصنوعی (AI):</b> دارد ✅\n"
        f"<i>{safe_html(plan.description)}</i>\n\n"
        f"💰 <b>قیمت پایه:</b> {format_toman(base_price)}\n"
    )
    if loyalty_disc > 0:
        text += f"{em('ic_crown')} <b>تخفیف وفاداری ({tier_label}):</b> -{format_toman(loyalty_disc)}\n"
    if promo_line:
        text += promo_line
    if wallet_deduct > 0:
        text += f"{em('ic_wallet')} <b>کسر از کیف پول:</b> -{format_toman(wallet_deduct)}\n"
    text += (
        f"━━━━━━━━━━━━━━━━━━\n"
        f"✅ <b>مبلغ قابل پرداخت:</b> <b>{format_toman(payable)}</b>\n"
        f"💎 موجودی فعلی کیف پول شما: <code>{format_toman(int(db_user.balance))}</code>"
    )

    rows = []
    if int(db_user.balance) >= net and net > 0:
        rows.append(
            [
                styled_btn(
                    f"💎 پرداخت آنی با کیف پول ({format_toman(net)})",
                    callback_data=PlanCB(action="pay_wallet", plan_id=plan.id, sub_id=sub_id).pack(),
                    style="success",
                    emoji_key="ic_wallet",
                )
            ]
        )
    elif int(db_user.balance) > 0 and net > 0:
        toggle_val = 0 if use_wallet else 1
        toggle_lbl = "☑️ استفاده از موجودی کیف پول (فعال)" if use_wallet else "⬜ کسر موجودی کیف پول از فاکتور"
        rows.append(
            [
                styled_btn(
                    toggle_lbl,
                    callback_data=PlanCB(action="view", plan_id=plan.id, sub_id=sub_id, use_wallet=toggle_val).pack(),
                )
            ]
        )

    if payable > 0:
        if await get_setting(session, "card_payment_enabled", True):
            rows.append(
                [
                    styled_btn(
                        "💳 پرداخت کارت‌به‌کارت (ارسال فیش)",
                        callback_data=PlanCB(
                            action="pay_card", plan_id=plan.id, sub_id=sub_id, use_wallet=1 if use_wallet else 0
                        ).pack(),
                        style="primary",
                        emoji_key="ic_card",
                    )
                ]
            )
        if await get_setting(session, "gateway_payment_enabled", True):
            rows.append(
                [
                    styled_btn(
                        "🏦 پرداخت آنلاین (درگاه بانکی)",
                        callback_data=PlanCB(
                            action="pay_gateway", plan_id=plan.id, sub_id=sub_id, use_wallet=1 if use_wallet else 0
                        ).pack(),
                        style="success",
                        emoji_key="ic_bank",
                    )
                ]
            )
    else:
        rows.append(
            [
                styled_btn(
                    "🎉 دریافت رایگان (تخفیف ۱۰۰٪)",
                    callback_data=PlanCB(action="pay_wallet", plan_id=plan.id, sub_id=sub_id).pack(),
                    style="success",
                )
            ]
        )

    rows.append(
        [
            styled_btn(
                "🏷️ اعمال کد تخفیف",
                callback_data=PlanCB(action="apply_discount", plan_id=plan.id, sub_id=sub_id).pack(),
                emoji_key="ic_tag",
            ),
            styled_btn("🔙 بازگشت", callback_data=MenuCB(target="buy").pack(), emoji_key="ic_back"),
        ]
    )
    await edit_or_answer(event, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(PlanCB.filter(F.action == "view"))
async def cb_plan_view(
    cb: CallbackQuery,
    callback_data: PlanCB,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
) -> None:
    await safe_answer_cb(cb)
    data = await state.get_data()
    disc_code = data.get("discount_code")
    await state.update_data(plan_id=callback_data.plan_id, sub_id=callback_data.sub_id, use_wallet=bool(callback_data.use_wallet))
    await _render_checkout_view(
        cb,
        session,
        db_user,
        plan_id=callback_data.plan_id,
        discount_code=disc_code,
        sub_id=callback_data.sub_id,
        use_wallet=bool(callback_data.use_wallet),
    )


@router.callback_query(PlanCB.filter(F.action == "apply_discount"))
async def cb_prompt_discount(cb: CallbackQuery, callback_data: PlanCB, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(BuyStates.waiting_discount_code)
    await state.update_data(plan_id=callback_data.plan_id, sub_id=callback_data.sub_id)
    await edit_or_answer(
        cb,
        f"{em('ic_tag')} <b>کد تخفیف خود را ارسال کنید:</b>\n(مثلاً <code>QUANTUM20</code>)",
        reply_markup=cancel_kb("buy"),
    )


@router.message(BuyStates.waiting_discount_code)
async def msg_receive_discount(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
) -> None:
    code = (message.text or "").strip().upper()
    data = await state.get_data()
    plan_id = int(data.get("plan_id") or 0)
    sub_id = int(data.get("sub_id") or 0)
    use_wallet = bool(data.get("use_wallet", False))
    await state.set_state(None)
    await state.update_data(discount_code=code)
    await _render_checkout_view(
        message,
        session,
        db_user,
        plan_id=plan_id,
        discount_code=code,
        sub_id=sub_id,
        use_wallet=use_wallet,
    )


@router.callback_query(PlanCB.filter(F.action == "pay_wallet"))
async def cb_pay_wallet(
    cb: CallbackQuery,
    callback_data: PlanCB,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
) -> None:
    data = await state.get_data()
    disc_code = data.get("discount_code")
    order_type = "renew" if callback_data.sub_id else "new"
    try:
        order = await create_order(
            session,
            user_id=db_user.id,
            order_type=order_type,
            plan_id=callback_data.plan_id,
            subscription_id=callback_data.sub_id or None,
            discount_code=disc_code,
            use_wallet=True,
        )
        res = await pay_order_with_wallet(session, order.id, db_user.id)
    except ValueError as exc:
        await safe_answer_cb(cb, str(exc), show_alert=True)
        return

    await state.clear()
    await safe_answer_cb(cb, "پرداخت موفق! اشتراک شما فعال شد 🎉")
    sub = res.subscription
    if sub and isinstance(cb.message, Message):
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [styled_btn("📋 کپی سریع لینک اشتراک", copy_text=sub.sub_link, style="success", emoji_key="ic_link")],
                [
                    styled_btn("🛰️ مدیریت اشتراک", callback_data=SubCB(action="detail", sub_id=sub.id).pack(), style="primary"),
                    styled_btn("📲 QR Code", callback_data=SubCB(action="qr", sub_id=sub.id).pack()),
                ],
                [styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack())],
            ]
        )
        await send_with_effect(
            cb.message,
            (
                f"{em('ic_success')} <b>سفارش #{order.id} با موفقیت پرداخت و فعال شد!</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"• <b>اشتراک:</b> {safe_html(sub.name)}\n"
                f"• <b>لینک اشتراک:</b>\n<code>{sub.sub_link}</code>\n\n"
                f"✨ کش‌بک خرید به کیف پول شما واریز شد!"
            ),
            reply_markup=kb,
            effect_id=EFFECT_CELEBRATION,
        )


@router.callback_query(PlanCB.filter(F.action == "pay_card"))
async def cb_pay_card(
    cb: CallbackQuery,
    callback_data: PlanCB,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
) -> None:
    data = await state.get_data()
    disc_code = data.get("discount_code")
    order_type = "renew" if callback_data.sub_id else "new"
    try:
        order = await create_order(
            session,
            user_id=db_user.id,
            order_type=order_type,
            plan_id=callback_data.plan_id,
            subscription_id=callback_data.sub_id or None,
            discount_code=disc_code,
            use_wallet=bool(callback_data.use_wallet),
        )
    except ValueError as exc:
        await safe_answer_cb(cb, str(exc), show_alert=True)
        return

    cards = await list_bank_cards(session, active_only=True)
    if not cards:
        await safe_answer_cb(cb, "کارت بانکی فعالی ثبت نشده است.", show_alert=True)
        return
    card = cards[0]
    await safe_answer_cb(cb)
    await state.set_state(BuyStates.waiting_card_receipt)
    await state.update_data(pending_order_id=order.id, pending_card_id=card.id)

    clean_digits = "".join(ch for ch in card.card_number if ch.isdigit())
    text = (
        f"{em('ic_card')} <b>پرداخت کارت‌به‌کارت • سفارش #{to_persian_digits(order.id)}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>مبلغ دقیق واریزی:</b> <code>{format_toman(int(order.final_amount))}</code>\n"
        f"🏦 <b>شماره کارت:</b> <code>{mask_card(card.card_number)}</code>\n"
        f"👤 <b>به نام:</b> {safe_html(card.holder_name)} ({safe_html(card.bank_name)})\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📸 پس از واریز، <b>عکس فیش (رسید) واریزی</b> را همین‌جا ارسال کنید.\n"
        f"<i>تایید فیش توسط ادمین معمولاً در چند دقیقه انجام می‌شود و اشتراک به‌صورت خودکار ارسال خواهد شد.</i>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("📋 کپی شماره کارت", copy_text=clean_digits or card.card_number, style="primary", emoji_key="ic_card")],
            [styled_btn("❌ انصراف", callback_data=MenuCB(target="main").pack(), style="danger", emoji_key="ic_error")],
        ]
    )
    await edit_or_answer(cb, text, reply_markup=kb)


@router.message(BuyStates.waiting_card_receipt)
async def msg_receive_card_receipt(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
) -> None:
    file_id: str | None = None
    if message.photo:
        file_id = message.photo[-1].file_id
    elif message.document and message.document.mime_type and message.document.mime_type.startswith("image/"):
        file_id = message.document.file_id
    else:
        await message.answer(
            f"{em('ic_warning')} لطفاً <b>تصویر (عکس) فیش واریزی</b> را ارسال کنید یا دکمه انصراف را بزنید.",
            parse_mode="HTML",
            reply_markup=cancel_kb("main"),
        )
        return

    data = await state.get_data()
    order_id = int(data.get("pending_order_id") or 0)
    card_id = data.get("pending_card_id")
    if not order_id:
        await state.clear()
        await message.answer(f"{em('ic_error')} سفارش منقضی شده است. لطفاً دوباره از فروشگاه اقدام کنید.", parse_mode="HTML")
        return

    try:
        payment, is_dup = await submit_card_receipt(
            session,
            order_id=order_id,
            user_id=db_user.id,
            receipt_file_id=file_id,
            card_id=card_id,
        )
    except ValueError as exc:
        await state.clear()
        await message.answer(f"{em('ic_error')} {safe_html(str(exc))}", parse_mode="HTML")
        return

    await state.clear()
    await message.answer(
        f"{em('ic_success')} <b>فیش پرداخت شما ثبت شد!</b>\n"
        f"• کد پیگیری: <code>#{to_persian_digits(payment.id)}</code>\n"
        f"• مبلغ: <b>{format_toman(int(payment.amount))}</b>\n\n"
        f"⏳ همکاران ما در حال بررسی هستند؛ به محض تایید، اشتراک شما به‌صورت خودکار اینجا ارسال می‌شود.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack())]]
        ),
    )

    # Notify all configured admins with approve/reject styled buttons
    settings = get_settings()
    dup_warn = "\n⚠️ <b>هشدار امنیتی: این تصویر فیش قبلاً ثبت شده است!</b>" if is_dup else ""
    admin_caption = (
        f"💳 <b>فیش کارت‌به‌کارت جدید #{payment.id}</b>\n"
        f"• کاربر: {safe_html(db_user.first_name)} (<code>{db_user.id}</code>)\n"
        f"• سفارش: #{order_id}\n"
        f"• مبلغ: <b>{format_toman(int(payment.amount))}</b>{dup_warn}"
    )
    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn(
                    "✅ تایید و فعال‌سازی",
                    callback_data=AdminCB(section="pay_ok", target_id=payment.id).pack(),
                    style="success",
                ),
                styled_btn(
                    "❌ رد کردن فیش",
                    callback_data=AdminCB(section="pay_no", target_id=payment.id).pack(),
                    style="danger",
                ),
            ]
        ]
    )
    for admin_id in settings.admin_ids:
        try:
            await message.bot.send_photo(
                chat_id=admin_id,
                photo=file_id,
                caption=admin_caption,
                parse_mode="HTML",
                reply_markup=admin_kb,
            )
        except Exception:
            pass


@router.callback_query(PlanCB.filter(F.action == "pay_gateway"))
async def cb_pay_gateway(
    cb: CallbackQuery,
    callback_data: PlanCB,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
) -> None:
    data = await state.get_data()
    disc_code = data.get("discount_code")
    order_type = "renew" if callback_data.sub_id else "new"
    try:
        order = await create_order(
            session,
            user_id=db_user.id,
            order_type=order_type,
            plan_id=callback_data.plan_id,
            subscription_id=callback_data.sub_id or None,
            discount_code=disc_code,
            use_wallet=bool(callback_data.use_wallet),
        )
        payment, pay_url = await initiate_gateway_payment(session, order.id, db_user.id)
    except Exception as exc:
        await safe_answer_cb(cb, f"خطا در اتصال به درگاه: {exc}", show_alert=True)
        return

    await state.clear()
    await safe_answer_cb(cb)
    rows = [[styled_btn("🏦 ورود به صفحه پرداخت بانکی", url=pay_url, style="success", emoji_key="ic_bank")]]
    if payment.gateway_name == "mock":
        rows.append(
            [
                styled_btn(
                    "🧪 شبیه‌سازی پرداخت موفق (حالت تست)",
                    callback_data=PlanCB(action="mock_complete", order_id=payment.id).pack(),
                    style="primary",
                )
            ]
        )
    rows.append([styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack())])

    await edit_or_answer(
        cb,
        (
            f"{em('ic_bank')} <b>درگاه پرداخت آنلاین • سفارش #{to_persian_digits(order.id)}</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"💰 <b>مبلغ قابل پرداخت:</b> <b>{format_toman(int(payment.amount))}</b>\n"
            f"🔐 <b>درگاه:</b> <code>{safe_html(payment.gateway_name)}</code>\n\n"
            f"پس از تکمیل پرداخت در درگاه بانکی، اشتراک شما به‌صورت آنی فعال می‌شود."
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(PlanCB.filter(F.action == "mock_complete"))
async def cb_mock_gateway_complete(
    cb: CallbackQuery,
    callback_data: PlanCB,
    session: AsyncSession,
    db_user: User,
) -> None:
    from quantum_vpn.db.models import Payment

    payment = await session.get(Payment, callback_data.order_id)
    if payment is None or payment.user_id != db_user.id or not payment.authority:
        await safe_answer_cb(cb, "تراکنش یافت نشد.", show_alert=True)
        return
    try:
        res = await verify_gateway_callback(session, payment.authority, gateway_name="mock")
    except ValueError as exc:
        await safe_answer_cb(cb, str(exc), show_alert=True)
        return

    await safe_answer_cb(cb, "پرداخت آزمایشی تایید شد ✅")
    if res.subscription and isinstance(cb.message, Message):
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [styled_btn("📋 کپی لینک اشتراک", copy_text=res.subscription.sub_link, style="success")],
                [styled_btn("🛰️ مدیریت اشتراک", callback_data=SubCB(action="detail", sub_id=res.subscription.id).pack(), style="primary")],
                [styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack())],
            ]
        )
        await send_with_effect(
            cb.message,
            (
                f"{em('ic_success')} <b>پرداخت درگاه با موفقیت انجام شد!</b>\n"
                f"• کد رهگیری: <code>{res.payment.ref_id}</code>\n"
                f"• لینک اشتراک:\n<code>{res.subscription.sub_link}</code>"
            ),
            reply_markup=kb,
            effect_id=EFFECT_CELEBRATION,
        )
    else:
        await edit_or_answer(
            cb,
            f"{em('ic_success')} پرداخت درگاه تایید شد و موجودی کیف پول شما شارژ گردید!",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack())]]
            ),
        )
