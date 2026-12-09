"""Orders and Payments service: card-to-card, Iranian online gateway, atomic CAS approvals, fulfillment."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.config import get_settings
from quantum_vpn.core.formatting import format_toman
from quantum_vpn.db.models import Order, Payment, Plan, Subscription, User
from quantum_vpn.payments.registry import get_payment_gateway
from quantum_vpn.services.audit import record_audit
from quantum_vpn.services.discounts import consume_discount_atomic, validate_discount
from quantum_vpn.services.referral import award_referral_commission
from quantum_vpn.services.settings import get_setting
from quantum_vpn.services.subscriptions import (
    add_extra_volume_to_subscription,
    provision_new_subscription,
    renew_subscription,
)
from quantum_vpn.services.users import get_loyalty_info, refresh_loyalty_tier
from quantum_vpn.services.wallet import credit_wallet, debit_wallet


@dataclass
class FulfillmentResult:
    order: Order
    payment: Payment
    subscription: Subscription | None = None
    already_processed: bool = False


async def create_order(
    session: AsyncSession,
    user_id: int,
    order_type: str,
    plan_id: int | None = None,
    subscription_id: int | None = None,
    topup_amount: int | None = None,
    extra_gb: int = 0,
    discount_code: str | None = None,
    use_wallet: bool = False,
) -> Order:
    """Create a pending order with loyalty discount, promo code validation, and optional partial/full wallet use."""
    user = await session.get(User, user_id)
    if user is None:
        raise ValueError("کاربر یافت نشد.")

    if order_type in ("new", "renew"):
        if not await get_setting(session, "sales_enabled", True):
            raise ValueError("فروش اشتراک موقتاً توسط مدیریت متوقف شده است.")
        plan = await session.get(Plan, plan_id) if plan_id else None
        if plan is None or not plan.is_active:
            raise ValueError("پلن انتخاب‌شده معتبر یا فعال نیست.")
        base_amount = int(plan.price)
        if order_type == "renew":
            sub = await session.get(Subscription, subscription_id) if subscription_id else None
            if sub is None or sub.user_id != user_id:
                raise ValueError("اشتراک موردنظر برای تمدید یافت نشد.")
    elif order_type == "extra_volume":
        if extra_gb <= 0 or extra_gb > 500:
            raise ValueError("مقدار حجم اضافه باید بین ۱ تا ۵۰۰ گیگابایت باشد.")
        sub = await session.get(Subscription, subscription_id) if subscription_id else None
        if sub is None or sub.user_id != user_id:
            raise ValueError("اشتراک موردنظر یافت نشد.")
        price_per_gb = int(await get_setting(session, "extra_gb_price", 4500))
        base_amount = extra_gb * price_per_gb
    elif order_type == "topup":
        if not topup_amount or topup_amount < 10_000:
            raise ValueError("حداقل مبلغ شارژ کیف پول ۱۰,۰۰۰ تومان است.")
        base_amount = int(topup_amount)
    else:
        raise ValueError("نوع سفارش نامعتبر است.")

    # Loyalty tier automatic discount (does not apply to wallet top-ups)
    loyalty_disc = 0
    if order_type != "topup":
        _label, loyalty_pct = get_loyalty_info(user.loyalty_tier)
        if loyalty_pct > 0:
            loyalty_disc = (base_amount * loyalty_pct) // 100

    # Promo discount code
    discount_id: int | None = None
    promo_disc = 0
    if discount_code and order_type != "topup":
        check = await validate_discount(
            session,
            code=discount_code,
            user_id=user_id,
            amount=base_amount - loyalty_disc,
            plan_id=plan_id,
        )
        if not check.valid:
            raise ValueError(check.error or "کد تخفیف نامعتبر است.")
        discount_id = check.discount.id if check.discount else None
        promo_disc = check.discount_amount

    net_amount = max(0, base_amount - loyalty_disc - promo_disc)

    wallet_used = 0
    if use_wallet and order_type != "topup" and user.balance > 0 and net_amount > 0:
        wallet_used = min(int(user.balance), net_amount)

    final_amount = max(0, net_amount - wallet_used)

    order = Order(
        user_id=user_id,
        plan_id=plan_id,
        subscription_id=subscription_id,
        order_type=order_type,
        amount=base_amount,
        discount_id=discount_id,
        discount_amount=promo_disc,
        loyalty_discount_amount=loyalty_disc,
        wallet_used=wallet_used,
        final_amount=final_amount,
        extra_gb=extra_gb,
        status="pending",
    )
    session.add(order)
    await session.flush()
    return order


async def pay_order_with_wallet(session: AsyncSession, order_id: int, user_id: int) -> FulfillmentResult:
    """Pay an order completely from user wallet balance (atomic debit + fulfillment)."""
    order = await session.get(Order, order_id)
    if order is None or order.user_id != user_id:
        raise ValueError("سفارش یافت نشد.")
    if order.status == "paid":
        raise ValueError("این سفارش قبلاً پرداخت شده است.")
    if order.order_type == "topup":
        raise ValueError("شارژ کیف پول با کیف پول امکان‌پذیر نیست.")

    total_needed = int(order.wallet_used) + int(order.final_amount)
    if total_needed > 0:
        await debit_wallet(
            session,
            user_id=user_id,
            amount=total_needed,
            kind="purchase",
            description=f"پرداخت سفارش #{order.id}",
            ref_id=f"order:{order.id}",
        )
        order.wallet_used = total_needed
        order.final_amount = 0

    payment = Payment(
        user_id=user_id,
        order_id=order.id,
        method="wallet",
        amount=total_needed,
        status="pending",
    )
    session.add(payment)
    await session.flush()
    return await _complete_payment_and_fulfill(session, payment, actor_id=user_id, actor_role="user")


async def submit_card_receipt(
    session: AsyncSession,
    order_id: int,
    user_id: int,
    receipt_file_id: str,
    card_id: int | None = None,
    receipt_bytes: bytes | None = None,
) -> tuple[Payment, bool]:
    """Create a card-to-card payment awaiting admin review. Returns (payment, is_duplicate_receipt)."""
    order = await session.get(Order, order_id)
    if order is None or order.user_id != user_id:
        raise ValueError("سفارش یافت نشد.")
    if order.status != "pending":
        raise ValueError("این سفارش دیگر در انتظار پرداخت نیست.")

    # Compute hash for duplicate-receipt detection
    hash_source = receipt_bytes if receipt_bytes else receipt_file_id.encode("utf-8")
    receipt_hash = hashlib.sha256(hash_source).hexdigest()

    dup = (
        await session.execute(
            select(Payment).where(
                Payment.receipt_hash == receipt_hash,
                Payment.status.in_(("awaiting_review", "paid")),
            )
        )
    ).scalars().first()
    is_duplicate = dup is not None

    payment = Payment(
        user_id=user_id,
        order_id=order.id,
        method="card",
        amount=int(order.final_amount),
        status="awaiting_review",
        card_id=card_id,
        receipt_file_id=receipt_file_id,
        receipt_hash=receipt_hash,
    )
    session.add(payment)
    await session.flush()

    await record_audit(
        session,
        action="card_receipt_submitted",
        actor_id=user_id,
        actor_role="user",
        target_type="payment",
        target_id=payment.id,
        details={"order_id": order.id, "amount": int(order.final_amount), "duplicate_warning": is_duplicate},
        notify_channel=True,
        channel_text=(
            f"💳 <b>فیش کارت‌به‌کارت جدید (#{payment.id})</b>\n"
            f"• کاربر: <code>{user_id}</code>\n"
            f"• سفارش: #{order.id} • مبلغ: <b>{format_toman(int(order.final_amount))}</b>\n"
            + ("⚠️ <b>هشدار: احتمال تکراری بودن تصویر فیش!</b>" if is_duplicate else "")
        ),
    )
    return payment, is_duplicate


async def approve_card_payment(
    session: AsyncSession,
    payment_id: int,
    admin_id: int,
) -> FulfillmentResult:
    """Atomically approve a card-to-card payment (CAS protected against double-click/concurrency)."""
    payment = await session.get(Payment, payment_id)
    if payment is None:
        raise ValueError("پرداخت یافت نشد.")
    if payment.status == "paid":
        order = await session.get(Order, payment.order_id)
        assert order is not None
        return FulfillmentResult(order=order, payment=payment, already_processed=True)
    if payment.status != "awaiting_review":
        raise ValueError(f"وضعیت پرداخت قابل تایید نیست ({payment.status}).")

    # If order used partial wallet, debit wallet now
    order = await session.get(Order, payment.order_id)
    if order is None:
        raise ValueError("سفارش مرتبط یافت نشد.")
    if order.wallet_used > 0 and order.order_type != "topup":
        await debit_wallet(
            session,
            user_id=order.user_id,
            amount=int(order.wallet_used),
            kind="purchase",
            description=f"کسر سهم کیف پول برای سفارش #{order.id}",
            ref_id=f"order:{order.id}",
        )

    return await _complete_payment_and_fulfill(
        session,
        payment,
        actor_id=admin_id,
        actor_role="admin",
        expected_status="awaiting_review",
    )


async def reject_card_payment(
    session: AsyncSession,
    payment_id: int,
    admin_id: int,
    reason: str = "اطلاعات فیش تایید نشد.",
) -> Payment:
    """Atomically reject a pending card-to-card payment."""
    now = datetime.now(timezone.utc)
    res = await session.execute(
        update(Payment)
        .where(Payment.id == payment_id, Payment.status == "awaiting_review")
        .values(
            status="rejected",
            reject_reason=reason[:250],
            reviewed_by=admin_id,
            reviewed_at=now,
        )
    )
    payment = await session.get(Payment, payment_id)
    if payment is None:
        raise ValueError("پرداخت یافت نشد.")
    if (res.rowcount or 0) == 0:
        raise ValueError("این پرداخت قبلاً بررسی شده است.")
    await session.refresh(payment)

    await record_audit(
        session,
        action="card_payment_rejected",
        actor_id=admin_id,
        actor_role="admin",
        target_type="payment",
        target_id=payment.id,
        details={"reason": reason},
        notify_channel=True,
        channel_text=(
            f"❌ <b>فیش #{payment.id} رد شد</b>\n"
            f"• ادمین: <code>{admin_id}</code>\n"
            f"• دلیل: {reason}"
        ),
    )
    return payment


async def initiate_gateway_payment(
    session: AsyncSession,
    order_id: int,
    user_id: int,
    gateway_name: str | None = None,
) -> tuple[Payment, str]:
    """Create an online gateway payment session and return (payment, pay_url)."""
    order = await session.get(Order, order_id)
    if order is None or order.user_id != user_id:
        raise ValueError("سفارش یافت نشد.")
    if order.status != "pending":
        raise ValueError("این سفارش در انتظار پرداخت نیست.")
    if order.final_amount <= 0:
        raise ValueError("مبلغ قابل پرداخت درگاه باید بیشتر از صفر باشد.")

    gw = get_payment_gateway(gateway_name)
    cfg = get_settings()
    callback_url = f"{cfg.callback_base_url}/payments/callback/{gw.name}"

    init_res = await gw.create_payment(
        amount_toman=int(order.final_amount),
        order_ref=str(order.id),
        callback_url=callback_url,
        description=f"Quantum VPN سفارش #{order.id}",
    )

    payment = Payment(
        user_id=user_id,
        order_id=order.id,
        method="gateway",
        gateway_name=gw.name,
        amount=int(order.final_amount),
        status="pending",
        authority=init_res.authority,
    )
    session.add(payment)
    await session.flush()
    return payment, init_res.pay_url


async def verify_gateway_callback(
    session: AsyncSession,
    authority: str,
    gateway_name: str | None = None,
) -> FulfillmentResult:
    """Idempotently verify an online gateway callback and fulfill the order."""
    payment = (
        await session.execute(select(Payment).where(Payment.authority == authority))
    ).scalars().first()
    if payment is None:
        raise ValueError("تراکنش درگاه یافت نشد.")

    order = await session.get(Order, payment.order_id)
    if order is None:
        raise ValueError("سفارش مرتبط یافت نشد.")

    if payment.status == "paid":
        return FulfillmentResult(order=order, payment=payment, already_processed=True)
    if payment.status != "pending":
        raise ValueError(f"وضعیت تراکنش نامعتبر است ({payment.status}).")

    gw = get_payment_gateway(gateway_name or payment.gateway_name)
    verify = await gw.verify_payment(
        authority=authority,
        amount_toman=int(payment.amount),
        order_ref=str(order.id),
    )
    if not verify.ok:
        payment.status = "rejected"
        payment.reject_reason = verify.error_message or "تایید درگاه ناموفق بود."
        await session.flush()
        raise ValueError(payment.reject_reason)

    if order.wallet_used > 0 and order.order_type != "topup":
        await debit_wallet(
            session,
            user_id=order.user_id,
            amount=int(order.wallet_used),
            kind="purchase",
            description=f"کسر سهم کیف پول برای سفارش #{order.id}",
            ref_id=f"order:{order.id}",
        )

    return await _complete_payment_and_fulfill(
        session,
        payment,
        actor_id=payment.user_id,
        actor_role="gateway",
        expected_status="pending",
        ref_id=verify.ref_id,
        card_pan=verify.card_pan,
    )


async def _complete_payment_and_fulfill(
    session: AsyncSession,
    payment: Payment,
    actor_id: int,
    actor_role: str,
    expected_status: str = "pending",
    ref_id: str | None = None,
    card_pan: str | None = None,
) -> FulfillmentResult:
    """Atomic CAS transition to paid + order fulfillment (never double-grants balance or subscriptions)."""
    now = datetime.now(timezone.utc)
    values: dict = {
        "status": "paid",
        "reviewed_by": actor_id if actor_role == "admin" else None,
        "reviewed_at": now,
    }
    if ref_id:
        values["ref_id"] = ref_id
    if card_pan:
        values["card_pan"] = card_pan

    res = await session.execute(
        update(Payment)
        .where(Payment.id == payment.id, Payment.status == expected_status)
        .values(**values)
    )
    if (res.rowcount or 0) == 0:
        await session.refresh(payment)
        order = await session.get(Order, payment.order_id)
        assert order is not None
        return FulfillmentResult(order=order, payment=payment, already_processed=True)

    await session.refresh(payment)

    # Atomic CAS on Order so even two distinct payments for the same order cannot double-fulfill
    ord_res = await session.execute(
        update(Order)
        .where(Order.id == payment.order_id, Order.status == "pending")
        .values(status="paid", paid_at=now)
    )
    order = await session.get(Order, payment.order_id)
    assert order is not None
    if (ord_res.rowcount or 0) == 0:
        await session.refresh(order)
        return FulfillmentResult(order=order, payment=payment, already_processed=True)
    await session.refresh(order)

    # Consume discount code atomically if attached
    if order.discount_id:
        await consume_discount_atomic(session, order.discount_id, order.user_id, order.id)

    user = await session.get(User, order.user_id)
    assert user is not None

    sub: Subscription | None = None
    if order.order_type == "topup":
        await credit_wallet(
            session,
            user_id=order.user_id,
            amount=int(order.amount),
            kind="topup",
            description=f"شارژ کیف پول (سفارش #{order.id})",
            ref_id=ref_id or f"payment:{payment.id}",
        )
    elif order.order_type == "new":
        plan = await session.get(Plan, order.plan_id)
        assert plan is not None
        sub = await provision_new_subscription(session, user_id=order.user_id, plan=plan)
        order.subscription_id = sub.id
    elif order.order_type == "renew":
        plan = await session.get(Plan, order.plan_id)
        target_sub = await session.get(Subscription, order.subscription_id)
        assert plan is not None and target_sub is not None
        sub = await renew_subscription(session, target_sub, plan)
    elif order.order_type == "extra_volume":
        target_sub = await session.get(Subscription, order.subscription_id)
        assert target_sub is not None
        sub = await add_extra_volume_to_subscription(session, target_sub, order.extra_gb)

    # Update total spent, loyalty tier, cashback & referral commission for non-topup orders
    if order.order_type != "topup":
        paid_total = int(order.wallet_used) + int(order.final_amount)
        user.total_spent = int(user.total_spent) + paid_total
        await refresh_loyalty_tier(session, user)

        cashback_pct = int(await get_setting(session, "cashback_percent", 3))
        cashback = (paid_total * cashback_pct) // 100
        if cashback > 0:
            await credit_wallet(
                session,
                user_id=user.id,
                amount=cashback,
                kind="cashback",
                description=f"کش‌بک {cashback_pct}٪ سفارش #{order.id}",
                ref_id=f"order:{order.id}",
            )

        await award_referral_commission(session, user, order)

    await session.flush()

    await record_audit(
        session,
        action="order_paid",
        actor_id=actor_id,
        actor_role=actor_role,
        target_type="order",
        target_id=order.id,
        details={
            "payment_id": payment.id,
            "method": payment.method,
            "order_type": order.order_type,
            "amount": int(order.amount),
            "final_amount": int(order.final_amount),
            "wallet_used": int(order.wallet_used),
        },
        notify_channel=True,
        channel_text=(
            f"💰 <b>پرداخت موفق سفارش #{order.id}</b>\n"
            f"• کاربر: <code>{order.user_id}</code>\n"
            f"• نوع: <code>{order.order_type}</code> • روش: <code>{payment.method}</code>\n"
            f"• مبلغ: <b>{format_toman(int(order.wallet_used) + int(order.final_amount))}</b>"
        ),
    )

    return FulfillmentResult(order=order, payment=payment, subscription=sub, already_processed=False)


async def list_pending_card_payments(session: AsyncSession, limit: int = 30) -> list[Payment]:
    stmt = (
        select(Payment)
        .where(Payment.method == "card", Payment.status == "awaiting_review")
        .order_by(Payment.id.asc())
        .limit(limit)
    )
    res = await session.execute(stmt)
    return list(res.scalars().all())


async def list_user_orders(session: AsyncSession, user_id: int, limit: int = 20) -> list[Order]:
    stmt = select(Order).where(Order.user_id == user_id).order_by(desc(Order.id)).limit(limit)
    res = await session.execute(stmt)
    return list(res.scalars().all())
