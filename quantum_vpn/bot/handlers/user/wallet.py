"""My Account, Wallet top-up (card/gateway), transaction & order history, and gift card redemption."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.bot.callbacks import MenuCB, PlanCB, WalletCB
from quantum_vpn.bot.keyboards import cancel_kb
from quantum_vpn.bot.states import BuyStates, WalletStates
from quantum_vpn.bot.ui import edit_or_answer, safe_answer_cb, styled_btn
from quantum_vpn.core.emoji import em
from quantum_vpn.core.formatting import (
    format_jalali,
    format_toman,
    mask_card,
    safe_html,
    to_english_digits,
    to_persian_digits,
)
from quantum_vpn.db.models import User
from quantum_vpn.services.gift_cards import redeem_gift_card
from quantum_vpn.services.orders import (
    create_order,
    initiate_gateway_payment,
    list_user_orders,
)
from quantum_vpn.services.settings import list_bank_cards
from quantum_vpn.services.users import get_loyalty_info
from quantum_vpn.services.wallet import list_wallet_transactions

router = Router(name="user_wallet")


async def _render_account_home(event: Message | CallbackQuery, db_user: User) -> None:
    tier_label, tier_disc = get_loyalty_info(db_user.loyalty_tier)
    text = (
        f"{em('ic_account')} <b>حساب کاربری و کیف پول شما</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"• <b>نام:</b> {safe_html(db_user.first_name)}\n"
        f"• <b>شناسه کاربری:</b> <code>{db_user.id}</code>\n"
        f"• <b>موجودی کیف پول:</b> <b>{format_toman(int(db_user.balance))}</b>\n"
        f"• <b>مجموع خرید شما:</b> {format_toman(int(db_user.total_spent))}\n"
        f"• <b>سطح وفاداری:</b> {tier_label} ({to_persian_digits(tier_disc)}٪ تخفیف خودکار)\n"
        f"• <b>تاریخ عضویت:</b> {format_jalali(db_user.created_at, include_time=False)}\n"
        f"━━━━━━━━━━━━━━━━━━"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("💳 شارژ کیف پول", callback_data=WalletCB(action="topup").pack(), style="success", emoji_key="ic_wallet"),
                styled_btn("🎁 کد هدیه", callback_data=WalletCB(action="gift_redeem").pack(), style="primary", emoji_key="ic_gift"),
            ],
            [
                styled_btn("📜 تراکنش‌های کیف پول", callback_data=WalletCB(action="history").pack()),
                styled_btn("🧾 سوابق سفارش‌ها", callback_data=WalletCB(action="orders").pack()),
            ],
            [styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack(), emoji_key="ic_back")],
        ]
    )
    await edit_or_answer(event, text, reply_markup=kb)


@router.callback_query(MenuCB.filter(F.target == "wallet"))
async def cb_wallet_home(cb: CallbackQuery, state: FSMContext, db_user: User) -> None:
    await state.clear()
    await safe_answer_cb(cb)
    await _render_account_home(cb, db_user)


@router.callback_query(WalletCB.filter(F.action == "home"))
async def cb_wallet_home_btn(cb: CallbackQuery, state: FSMContext, db_user: User) -> None:
    await state.clear()
    await safe_answer_cb(cb)
    await _render_account_home(cb, db_user)


@router.callback_query(WalletCB.filter(F.action == "topup"))
async def cb_wallet_topup(cb: CallbackQuery, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(WalletStates.waiting_custom_topup)
    rows = [
        [
            styled_btn("۱۰۰,۰۰۰ تومان", callback_data=WalletCB(action="topup_amt", amount=100_000).pack(), style="primary"),
            styled_btn("۲۰۰,۰۰۰ تومان", callback_data=WalletCB(action="topup_amt", amount=200_000).pack(), style="primary"),
        ],
        [
            styled_btn("۵۰۰,۰۰۰ تومان", callback_data=WalletCB(action="topup_amt", amount=500_000).pack(), style="success"),
            styled_btn("۱,۰۰۰,۰۰۰ تومان", callback_data=WalletCB(action="topup_amt", amount=1_000_000).pack(), style="success"),
        ],
        [styled_btn("🔙 بازگشت", callback_data=WalletCB(action="home").pack())],
    ]
    await edit_or_answer(
        cb,
        (
            f"{em('ic_wallet')} <b>شارژ کیف پول کوانتوم</b>\n"
            f"یکی از مبالغ زیر را انتخاب کنید یا مبلغ دلخواه خود را به <b>تومان</b> تایپ و ارسال کنید (حداقل ۱۰,۰۰۰ تومان):"
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


async def _start_topup_checkout(
    event: Message | CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
    amount: int,
) -> None:
    try:
        order = await create_order(session, user_id=db_user.id, order_type="topup", topup_amount=amount)
    except ValueError as exc:
        await edit_or_answer(event, f"{em('ic_error')} {safe_html(str(exc))}", reply_markup=cancel_kb("wallet"))
        return

    cards = await list_bank_cards(session, active_only=True)
    card = cards[0] if cards else None

    # Create online gateway link too
    gw_url = None
    gw_payment = None
    try:
        gw_payment, gw_url = await initiate_gateway_payment(session, order.id, db_user.id)
    except Exception:
        pass

    await state.set_state(BuyStates.waiting_card_receipt)
    await state.update_data(pending_order_id=order.id, pending_card_id=card.id if card else None)

    card_block = ""
    rows = []
    if gw_url:
        rows.append([styled_btn("🏦 پرداخت آنلاین آنی (درگاه بانکی)", url=gw_url, style="success", emoji_key="ic_bank")])
        if gw_payment and gw_payment.gateway_name == "mock":
            rows.append(
                [
                    styled_btn(
                        "🧪 شبیه‌سازی پرداخت موفق (حالت تست)",
                        callback_data=PlanCB(action="mock_complete", order_id=gw_payment.id).pack(),
                        style="primary",
                    )
                ]
            )
    if card:
        clean_digits = "".join(ch for ch in card.card_number if ch.isdigit())
        card_block = (
            f"\n💳 <b>یا پرداخت کارت‌به‌کارت:</b>\n"
            f"• شماره کارت: <code>{mask_card(card.card_number)}</code>\n"
            f"• به نام: {safe_html(card.holder_name)} ({safe_html(card.bank_name)})\n"
            f"📸 پس از واریز، عکس فیش را همین‌جا ارسال کنید."
        )
        rows.append([styled_btn("📋 کپی شماره کارت", copy_text=clean_digits or card.card_number, style="primary")])

    rows.append([styled_btn("❌ انصراف", callback_data=WalletCB(action="home").pack(), style="danger")])
    await edit_or_answer(
        event,
        (
            f"{em('ic_wallet')} <b>فاکتور شارژ کیف پول • #{to_persian_digits(order.id)}</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"💰 <b>مبلغ:</b> <b>{format_toman(amount)}</b>\n"
            f"{card_block}"
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(WalletCB.filter(F.action == "topup_amt"))
async def cb_topup_preset(
    cb: CallbackQuery,
    callback_data: WalletCB,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
) -> None:
    await safe_answer_cb(cb)
    await _start_topup_checkout(cb, state, session, db_user, callback_data.amount)


@router.message(WalletStates.waiting_custom_topup)
async def msg_topup_custom(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    db_user: User,
) -> None:
    raw = to_english_digits((message.text or "").replace(",", "").replace(" ", "").strip())
    if not raw.isdigit():
        await message.answer(
            f"{em('ic_warning')} لطفاً فقط عدد مبلغ را به تومان ارسال کنید (مثلاً <code>150000</code>).",
            parse_mode="HTML",
            reply_markup=cancel_kb("wallet"),
        )
        return
    await _start_topup_checkout(message, state, session, db_user, int(raw))


@router.callback_query(WalletCB.filter(F.action == "gift_redeem"))
async def cb_gift_prompt(cb: CallbackQuery, state: FSMContext) -> None:
    await safe_answer_cb(cb)
    await state.set_state(WalletStates.waiting_gift_code)
    await edit_or_answer(
        cb,
        f"{em('ic_gift')} <b>کد کارت هدیه خود را ارسال کنید:</b>",
        reply_markup=cancel_kb("wallet"),
    )


@router.message(WalletStates.waiting_gift_code)
async def msg_gift_redeem(message: Message, state: FSMContext, session: AsyncSession, db_user: User) -> None:
    code = (message.text or "").strip()
    ok, msg, _ = await redeem_gift_card(session, code, db_user.id)
    await state.clear()
    icon = em("ic_success") if ok else em("ic_error")
    await message.answer(
        f"{icon} {safe_html(msg)}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 بازگشت به کیف پول", callback_data=WalletCB(action="home").pack())]]
        ),
    )


@router.callback_query(WalletCB.filter(F.action == "history"))
async def cb_wallet_history(cb: CallbackQuery, session: AsyncSession, db_user: User) -> None:
    await safe_answer_cb(cb)
    txs = await list_wallet_transactions(session, db_user.id, limit=15)
    if not txs:
        body = "هنوز هیچ تراکنشی در کیف پول شما ثبت نشده است."
    else:
        lines = []
        for tx in txs:
            sign = "🟢 +" if tx.amount >= 0 else "🔴 -"
            lines.append(
                f"{sign}<b>{format_toman(abs(int(tx.amount)))}</b> • {safe_html(tx.description)}\n"
                f"   <i>{format_jalali(tx.created_at)}</i>"
            )
        body = "\n".join(lines)
    await edit_or_answer(
        cb,
        f"{em('ic_chart')} <b>تراکنش‌های اخیر کیف پول</b>\n━━━━━━━━━━━━━━━━━━\n{body}",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 بازگشت", callback_data=WalletCB(action="home").pack())]]
        ),
    )


@router.callback_query(WalletCB.filter(F.action == "orders"))
async def cb_wallet_orders(cb: CallbackQuery, session: AsyncSession, db_user: User) -> None:
    await safe_answer_cb(cb)
    orders = await list_user_orders(session, db_user.id, limit=12)
    if not orders:
        body = "هنوز سفارشی ثبت نکرده‌اید."
    else:
        status_map = {"paid": "✅ پرداخت‌شده", "pending": "⏳ در انتظار", "cancelled": "❌ لغو", "failed": "❌ ناموفق"}
        lines = []
        for o in orders:
            st = status_map.get(o.status, o.status)
            lines.append(
                f"• <b>سفارش #{to_persian_digits(o.id)}</b> ({o.order_type}) — {format_toman(int(o.amount))} | {st}\n"
                f"  <i>{format_jalali(o.created_at)}</i>"
            )
        body = "\n".join(lines)
    await edit_or_answer(
        cb,
        f"🧾 <b>سوابق سفارش‌های شما</b>\n━━━━━━━━━━━━━━━━━━\n{body}",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("🔙 بازگشت", callback_data=WalletCB(action="home").pack())]]
        ),
    )
