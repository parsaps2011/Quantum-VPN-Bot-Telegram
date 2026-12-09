"""My Subscriptions handler: active & expired tabs, usage gauge, smart depletion, QR, renew, extra volume, regenerate, rename."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.bot.callbacks import MenuCB, PlanCB, SubCB
from quantum_vpn.bot.keyboards import cancel_kb
from quantum_vpn.bot.states import SubStates
from quantum_vpn.bot.ui import edit_or_answer, safe_answer_cb, styled_btn
from quantum_vpn.core.emoji import em
from quantum_vpn.core.formatting import (
    format_bytes,
    format_jalali,
    format_toman,
    progress_bar,
    safe_html,
    to_persian_digits,
)
from quantum_vpn.db.models import User
from quantum_vpn.services.orders import create_order, pay_order_with_wallet
from quantum_vpn.services.plans import list_plans
from quantum_vpn.services.settings import get_setting
from quantum_vpn.services.subscriptions import (
    generate_qr_png,
    get_user_subscription,
    list_user_subscriptions,
    predict_depletion,
    regenerate_subscription_link,
    rename_subscription,
    toggle_auto_renew,
)

router = Router(name="user_subscriptions")


async def _render_subs_list(
    event: Message | CallbackQuery,
    session: AsyncSession,
    user_id: int,
    status_filter: str = "active",
) -> None:
    all_subs = await list_user_subscriptions(session, user_id)
    active = [s for s in all_subs if s.status == "active"]
    expired = [s for s in all_subs if s.status != "active"]
    shown = active if status_filter == "active" else expired

    tab_row = [
        styled_btn(
            f"🟢 فعال ({to_persian_digits(len(active))})",
            callback_data=SubCB(action="list", extra="active").pack(),
            style="success" if status_filter == "active" else None,
        ),
        styled_btn(
            f"🔴 منقضی‌شده ({to_persian_digits(len(expired))})",
            callback_data=SubCB(action="list", extra="expired").pack(),
            style="danger" if status_filter == "expired" else None,
        ),
    ]

    rows = [tab_row]
    if not shown:
        empty_msg = (
            "شما در حال حاضر اشتراک فعالی ندارید."
            if status_filter == "active"
            else "هیچ اشتراک منقضی‌شده‌ای ندارید."
        )
        text = f"{em('ic_services')} <b>اشتراک‌های من</b>\n━━━━━━━━━━━━━━━━━━\n{empty_msg}"
        rows.append([styled_btn("⚡ خرید اشتراک جدید", callback_data=MenuCB(target="buy").pack(), style="success")])
    else:
        header = "اشتراک‌های فعال شما" if status_filter == "active" else "اشتراک‌های منقضی‌شده (قابل تمدید)"
        text = (
            f"{em('ic_services')} <b>{header}</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"برای مشاهده لینک، QR Code، مصرف و تمدید، روی اشتراک کلیک کنید:"
        )
        for s in shown[:15]:
            badge = "🟢" if s.status == "active" else "🔴"
            test_tag = " [تست]" if s.is_test else ""
            rows.append(
                [
                    styled_btn(
                        f"{badge} {s.name}{test_tag}",
                        callback_data=SubCB(action="detail", sub_id=s.id).pack(),
                    )
                ]
            )

    rows.append([styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack(), emoji_key="ic_back")])
    await edit_or_answer(event, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(MenuCB.filter(F.target == "subs"))
async def cb_subs_entry(cb: CallbackQuery, session: AsyncSession, db_user: User) -> None:
    await safe_answer_cb(cb)
    await _render_subs_list(cb, session, db_user.id, status_filter="active")


@router.callback_query(SubCB.filter(F.action == "list"))
async def cb_subs_filter(cb: CallbackQuery, callback_data: SubCB, session: AsyncSession, db_user: User) -> None:
    await safe_answer_cb(cb)
    await _render_subs_list(cb, session, db_user.id, status_filter=callback_data.extra or "active")


async def _render_sub_detail(event: Message | CallbackQuery, session: AsyncSession, user_id: int, sub_id: int) -> None:
    sub = await get_user_subscription(session, sub_id, user_id=user_id)
    if sub is None:
        await edit_or_answer(event, f"{em('ic_error')} اشتراک موردنظر یافت نشد.")
        return

    pred = predict_depletion(sub)
    bar = progress_bar(int(sub.used_bytes), int(sub.traffic_bytes), width=10)
    vol_str = (
        "نامحدود"
        if sub.traffic_bytes == 0
        else f"{format_bytes(int(sub.used_bytes))} از {format_bytes(int(sub.traffic_bytes))} ({to_persian_digits(pred['usage_percent'])}٪)"
    )
    status_badge = "🟢 فعال" if sub.status == "active" else "🔴 منقضی‌شده"
    auto_badge = "روشن ✅" if sub.auto_renew else "خاموش"

    text = (
        f"{em('ic_services')} <b>{safe_html(sub.name)}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"• <b>وضعیت:</b> {status_badge}\n"
        f"• <b>مصرف حجم:</b> {vol_str}\n"
        f"• <code>{bar}</code>\n"
        f"• <b>انقضا:</b> {format_jalali(sub.expire_at)} ({to_persian_digits(pred['days_left'])} روز مانده)\n"
        f"• <b>تمدید خودکار از کیف پول:</b> {auto_badge}\n"
    )
    if pred["warning"]:
        text += f"\n{em('ic_warning')} <b>هشدار هوشمند:</b> {safe_html(pred['warning'])}\n"

    text += (
        f"\n{em('ic_link')} <b>لینک اشتراک:</b>\n"
        f"<code>{sub.sub_link}</code>"
    )

    rows = [
        [styled_btn("📋 کپی سریع لینک اشتراک", copy_text=sub.sub_link, style="success", emoji_key="ic_link")],
        [
            styled_btn("🔄 تمدید اشتراک", callback_data=SubCB(action="renew", sub_id=sub.id).pack(), style="primary", emoji_key="ic_refresh"),
            styled_btn("📲 QR Code", callback_data=SubCB(action="qr", sub_id=sub.id).pack(), emoji_key="ic_qr"),
        ],
        [
            styled_btn("➕ خرید حجم اضافه", callback_data=SubCB(action="extra_vol", sub_id=sub.id).pack()),
            styled_btn("🔑 تغییر لینک (Revoke)", callback_data=SubCB(action="regen", sub_id=sub.id).pack(), style="danger"),
        ],
        [
            styled_btn("✏️ تغییر نام", callback_data=SubCB(action="rename", sub_id=sub.id).pack()),
            styled_btn(
                f"🔁 تمدید خودکار: {auto_badge}",
                callback_data=SubCB(action="autorenew", sub_id=sub.id).pack(),
            ),
        ],
        [styled_btn("🔙 لیست اشتراک‌ها", callback_data=SubCB(action="list", extra="active" if sub.status == "active" else "expired").pack())],
    ]
    await edit_or_answer(event, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(SubCB.filter(F.action == "detail"))
async def cb_sub_detail(cb: CallbackQuery, callback_data: SubCB, session: AsyncSession, db_user: User) -> None:
    await safe_answer_cb(cb)
    await _render_sub_detail(cb, session, db_user.id, callback_data.sub_id)


@router.callback_query(SubCB.filter(F.action == "qr"))
async def cb_sub_qr(cb: CallbackQuery, callback_data: SubCB, session: AsyncSession, db_user: User) -> None:
    sub = await get_user_subscription(session, callback_data.sub_id, user_id=db_user.id)
    if sub is None:
        await safe_answer_cb(cb, "اشتراک یافت نشد.", show_alert=True)
        return
    await safe_answer_cb(cb, "در حال ارسال QR Code...")
    qr_bytes = generate_qr_png(sub.sub_link)
    if isinstance(cb.message, Message):
        await cb.message.answer_photo(
            photo=BufferedInputFile(qr_bytes, filename=f"quantum_sub_{sub.id}.png"),
            caption=f"{em('ic_qr')} <b>QR Code اشتراک {safe_html(sub.name)}</b>",
            parse_mode="HTML",
        )


@router.callback_query(SubCB.filter(F.action == "renew"))
async def cb_sub_renew_pick_plan(cb: CallbackQuery, callback_data: SubCB, session: AsyncSession, db_user: User) -> None:
    sub = await get_user_subscription(session, callback_data.sub_id, user_id=db_user.id)
    if sub is None:
        await safe_answer_cb(cb, "اشتراک یافت نشد.", show_alert=True)
        return
    await safe_answer_cb(cb)
    plans = await list_plans(session, active_only=True)
    rows = []
    for p in plans:
        vol = "نامحدود" if p.traffic_gb == 0 else f"{to_persian_digits(p.traffic_gb)}GB"
        rows.append(
            [
                styled_btn(
                    f"🔄 {p.title} ({vol}) • {format_toman(int(p.price))}",
                    callback_data=PlanCB(action="view", plan_id=p.id, sub_id=sub.id).pack(),
                    style="primary" if p.id == sub.plan_id else None,
                )
            ]
        )
    rows.append([styled_btn("🔙 بازگشت", callback_data=SubCB(action="detail", sub_id=sub.id).pack())])
    await edit_or_answer(
        cb,
        f"{em('ic_refresh')} <b>تمدید اشتراک «{safe_html(sub.name)}»</b>\nپلن تمدید را انتخاب کنید:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(SubCB.filter(F.action == "extra_vol"))
async def cb_sub_extra_vol(cb: CallbackQuery, callback_data: SubCB, session: AsyncSession, db_user: User) -> None:
    sub = await get_user_subscription(session, callback_data.sub_id, user_id=db_user.id)
    if sub is None:
        await safe_answer_cb(cb, "اشتراک یافت نشد.", show_alert=True)
        return
    await safe_answer_cb(cb)
    price_per_gb = int(await get_setting(session, "extra_gb_price", 4500))
    rows = []
    for gb in (10, 20, 50, 100):
        rows.append(
            [
                styled_btn(
                    f"➕ {to_persian_digits(gb)} گیگابایت • {format_toman(gb * price_per_gb)}",
                    callback_data=SubCB(action="extra_vol_buy", sub_id=sub.id, extra=str(gb)).pack(),
                    style="success",
                )
            ]
        )
    rows.append([styled_btn("🔙 بازگشت", callback_data=SubCB(action="detail", sub_id=sub.id).pack())])
    await edit_or_answer(
        cb,
        (
            f"{em('ic_buy')} <b>خرید حجم اضافه برای «{safe_html(sub.name)}»</b>\n"
            f"تعرفه هر گیگابایت: <b>{format_toman(price_per_gb)}</b>\n"
            f"<i>مبلغ از موجودی کیف پول کسر و حجم بلافاصله اضافه می‌شود.</i>"
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(SubCB.filter(F.action == "extra_vol_buy"))
async def cb_sub_extra_vol_buy(cb: CallbackQuery, callback_data: SubCB, session: AsyncSession, db_user: User) -> None:
    gb = int(callback_data.extra or 0)
    try:
        order = await create_order(
            session,
            user_id=db_user.id,
            order_type="extra_volume",
            subscription_id=callback_data.sub_id,
            extra_gb=gb,
            use_wallet=True,
        )
        await pay_order_with_wallet(session, order.id, db_user.id)
    except ValueError as exc:
        await safe_answer_cb(cb, str(exc), show_alert=True)
        return
    await safe_answer_cb(cb, f"{to_persian_digits(gb)} گیگابایت با موفقیت اضافه شد! 🎉", show_alert=True)
    await _render_sub_detail(cb, session, db_user.id, callback_data.sub_id)


@router.callback_query(SubCB.filter(F.action == "regen"))
async def cb_sub_regen(cb: CallbackQuery, callback_data: SubCB, session: AsyncSession, db_user: User) -> None:
    sub = await get_user_subscription(session, callback_data.sub_id, user_id=db_user.id)
    if sub is None:
        await safe_answer_cb(cb, "اشتراک یافت نشد.", show_alert=True)
        return
    await regenerate_subscription_link(session, sub, actor_id=db_user.id)
    await safe_answer_cb(cb, "لینک جدید ساخته شد و لینک قبلی باطل گردید 🔑", show_alert=True)
    await _render_sub_detail(cb, session, db_user.id, sub.id)


@router.callback_query(SubCB.filter(F.action == "autorenew"))
async def cb_sub_autorenew(cb: CallbackQuery, callback_data: SubCB, session: AsyncSession, db_user: User) -> None:
    sub = await get_user_subscription(session, callback_data.sub_id, user_id=db_user.id)
    if sub is None:
        await safe_answer_cb(cb, "اشتراک یافت نشد.", show_alert=True)
        return
    await toggle_auto_renew(session, sub)
    await safe_answer_cb(cb, "تنظیمات تمدید خودکار ذخیره شد ✅")
    await _render_sub_detail(cb, session, db_user.id, sub.id)


@router.callback_query(SubCB.filter(F.action == "rename"))
async def cb_sub_rename(cb: CallbackQuery, callback_data: SubCB, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(SubStates.waiting_new_name)
    await state.update_data(rename_sub_id=callback_data.sub_id)
    await edit_or_answer(
        cb,
        "✏️ نام جدید دلخواه برای این اشتراک را ارسال کنید (مثلاً <code>گوشی خودم</code>):",
        reply_markup=cancel_kb("subs"),
    )


@router.message(SubStates.waiting_new_name)
async def msg_sub_rename(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    data = await state.get_data()
    sub_id = int(data.get("rename_sub_id") or 0)
    sub = await get_user_subscription(session, sub_id, user_id=db_user.id)
    await state.clear()
    if sub is None:
        await message.answer("اشتراک یافت نشد.")
        return
    try:
        await rename_subscription(session, sub, message.text or "")
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await _render_sub_detail(message, session, db_user.id, sub.id)
