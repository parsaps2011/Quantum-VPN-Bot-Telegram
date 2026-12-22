"""Unit & concurrency tests for Quantum VPN core utilities and services."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from quantum_vpn.core.emoji import EmojiManager
from quantum_vpn.core.formatting import (
    format_bytes,
    format_jalali,
    format_toman,
    gregorian_to_jalali,
    progress_bar,
    to_persian_digits,
)
from quantum_vpn.services.broadcast import create_broadcast, resolve_segment_user_ids
from quantum_vpn.services.discounts import (
    create_discount,
    end_discount_manually,
    validate_discount,
)
from quantum_vpn.services.gift_cards import create_gift_card, redeem_gift_card
from quantum_vpn.services.orders import (
    approve_card_payment,
    create_order,
    initiate_gateway_payment,
    pay_order_with_wallet,
    reject_card_payment,
    submit_card_receipt,
    verify_gateway_callback,
)
from quantum_vpn.services.plans import (
    get_operator_health_summary,
    list_plans,
    record_operator_report,
)
from quantum_vpn.services.referral import get_referral_stats
from quantum_vpn.services.stats import get_admin_stats
from quantum_vpn.services.subscriptions import (
    create_test_subscription,
    generate_qr_png,
    list_user_subscriptions,
    predict_depletion,
    regenerate_subscription_link,
)
from quantum_vpn.services.tickets import close_ticket, create_ticket, reply_ticket
from quantum_vpn.services.users import get_user, upsert_user
from quantum_vpn.services.wallet import (
    InsufficientBalanceError,
    debit_wallet,
)


def test_persian_formatting():
    assert to_persian_digits("12345") == "۱۲۳۴۵"
    assert format_toman(199000) == "۱۹۹,۰۰۰ تومان"
    assert "گیگابایت" in format_bytes(5 * 1024**3)
    assert gregorian_to_jalali(2025, 3, 21) == (1404, 1, 1)
    assert "فروردین" in format_jalali(datetime(2025, 3, 21, 10, 0, tzinfo=timezone.utc))
    assert progress_bar(50, 100, 10) == "▰▰▰▰▰▱▱▱▱▱"


def test_emoji_manager_fallback():
    mgr = EmojiManager(config_path="config/emoji.yaml", enabled=False)
    assert mgr.html("op_irancell") == "🟡"
    assert mgr.icon_id("ic_buy") is None


@pytest.mark.asyncio
async def test_test_account_one_per_user_atomic(db_session):
    user, is_new = await upsert_user(db_session, tg_id=1001, username="ali", first_name="Ali")
    assert is_new is True
    await db_session.commit()

    sub1, err1 = await create_test_subscription(db_session, 1001)
    assert err1 is None and sub1 is not None
    assert sub1.is_test is True
    assert sub1.sub_link.startswith("https://")
    await db_session.commit()

    # Second attempt must fail cleanly
    sub2, err2 = await create_test_subscription(db_session, 1001)
    assert sub2 is None and err2 is not None

    # QR code generation returns valid PNG bytes
    png = generate_qr_png(sub1.sub_link)
    assert png.startswith(b"\x89PNG")


@pytest.mark.asyncio
async def test_card_payment_double_approve_idempotency_and_referral(db_session):
    referrer, _ = await upsert_user(db_session, tg_id=2001, first_name="Referrer")
    buyer, _ = await upsert_user(db_session, tg_id=2002, first_name="Buyer", ref_code_used=referrer.ref_code)
    plans = await list_plans(db_session)
    assert len(plans) == 1
    plan = plans[0]
    assert plan.days == 30
    assert plan.traffic_gb == 0
    assert plan.price == 400_000

    # Create discount code with max_uses=1
    await create_discount(
        db_session,
        code="WELCOME20",
        kind="percent",
        value=20,
        max_uses=1,
        per_user_limit=1,
        ends_at=datetime.now(timezone.utc) + timedelta(days=2),
    )

    order = await create_order(
        db_session,
        user_id=buyer.id,
        order_type="new",
        plan_id=plan.id,
        discount_code="WELCOME20",
    )
    assert order.discount_amount == (plan.price * 20) // 100
    assert order.final_amount == plan.price - order.discount_amount

    payment, is_dup = await submit_card_receipt(
        db_session,
        order_id=order.id,
        user_id=buyer.id,
        receipt_file_id="file_abc_123",
    )
    assert is_dup is False

    # First approve succeeds and provisions subscription + referral commission + cashback
    res1 = await approve_card_payment(db_session, payment.id, admin_id=900001)
    assert res1.already_processed is False
    assert res1.subscription is not None
    await db_session.commit()

    # Second approve (double-click!) must be idempotent and NOT double-provision or double-credit
    res2 = await approve_card_payment(db_session, payment.id, admin_id=900001)
    assert res2.already_processed is True

    subs = await list_user_subscriptions(db_session, buyer.id)
    assert len(subs) == 1

    ref_stats = await get_referral_stats(db_session, referrer.id)
    assert ref_stats["invited_count"] == 1
    assert ref_stats["orders_count"] == 1
    assert ref_stats["total_earned"] > 0

    # Discount max_uses=1 should now be exhausted
    val = await validate_discount(db_session, "WELCOME20", buyer.id, plan.price, plan.id)
    assert val.valid is False

    # Manual end of another discount
    dc2 = await create_discount(db_session, code="FLASH50", kind="fixed", value=25000)
    await end_discount_manually(db_session, dc2.id)
    val2 = await validate_discount(db_session, "FLASH50", buyer.id, plan.price, plan.id)
    assert val2.valid is False


@pytest.mark.asyncio
async def test_gateway_payment_and_renew_expired_subscription(db_session):
    user, _ = await upsert_user(db_session, tg_id=3001, first_name="Sara")
    plans = await list_plans(db_session)
    plan = plans[0]

    # Top up wallet via gateway
    topup_order = await create_order(db_session, user_id=user.id, order_type="topup", topup_amount=900_000)
    payment, pay_url = await initiate_gateway_payment(db_session, topup_order.id, user.id)
    assert "mock-pay" in pay_url

    # Verify gateway callback twice — second call must be idempotent!
    v1 = await verify_gateway_callback(db_session, payment.authority)
    assert v1.already_processed is False
    v2 = await verify_gateway_callback(db_session, payment.authority)
    assert v2.already_processed is True

    u = await get_user(db_session, user.id)
    assert u is not None and u.balance == 900_000

    # Buy subscription with wallet
    buy_order = await create_order(db_session, user_id=user.id, order_type="new", plan_id=plan.id)
    buy_res = await pay_order_with_wallet(db_session, buy_order.id, user.id)
    sub = buy_res.subscription
    assert sub is not None

    # Simulate subscription expiring
    sub.status = "expired"
    sub.expire_at = datetime.now(timezone.utc) - timedelta(days=2)
    await db_session.flush()

    # Renew expired subscription
    renew_order = await create_order(
        db_session,
        user_id=user.id,
        order_type="renew",
        plan_id=plan.id,
        subscription_id=sub.id,
    )
    renew_res = await pay_order_with_wallet(db_session, renew_order.id, user.id)
    assert renew_res.subscription is not None
    assert renew_res.subscription.status == "active"
    assert renew_res.subscription.expire_at > datetime.now(timezone.utc)

    # Regenerate link
    old_link = sub.sub_link
    await regenerate_subscription_link(db_session, sub, actor_id=user.id)
    assert sub.sub_link != old_link

    # Smart depletion: unlimited plan returns 0% with no warning
    pred_unlim = predict_depletion(sub)
    assert pred_unlim["usage_percent"] == 0
    assert pred_unlim["warning"] is None

    # Smart depletion on a metered subscription triggers warning at 90%
    sub.traffic_bytes = 10 * 1024**3
    sub.used_bytes = int(sub.traffic_bytes * 0.9)
    pred = predict_depletion(sub)
    assert pred["usage_percent"] == 90
    assert pred["warning"] is not None


@pytest.mark.asyncio
async def test_gift_cards_tickets_segments_and_stats(db_session):
    u1, _ = await upsert_user(db_session, tg_id=4001, first_name="U1")
    u2, _ = await upsert_user(db_session, tg_id=4002, first_name="U2")

    # Gift card redeem is single-use
    gc = await create_gift_card(db_session, amount=50_000, created_by=900001)
    ok1, _, amt1 = await redeem_gift_card(db_session, gc.code, u1.id)
    assert ok1 is True and amt1 == 50_000
    ok2, _, _ = await redeem_gift_card(db_session, gc.code, u2.id)
    assert ok2 is False

    # Insufficient balance guard
    with pytest.raises(InsufficientBalanceError):
        await debit_wallet(db_session, u2.id, 10_000)

    # Duplicate card receipt warning + reject flow
    plans = await list_plans(db_session)
    o1 = await create_order(db_session, user_id=u1.id, order_type="new", plan_id=plans[0].id)
    p1, dup1 = await submit_card_receipt(db_session, o1.id, u1.id, "same_receipt_file")
    assert dup1 is False
    o2 = await create_order(db_session, user_id=u2.id, order_type="new", plan_id=plans[0].id)
    p2, dup2 = await submit_card_receipt(db_session, o2.id, u2.id, "same_receipt_file")
    assert dup2 is True
    rejected = await reject_card_payment(db_session, p2.id, admin_id=900001, reason="فیش تکراری")
    assert rejected.status == "rejected"

    # Tickets
    t = await create_ticket(db_session, u1.id, "مشکل اتصال", "روی ایرانسل وصل نمیشه", category="connection")
    await reply_ticket(db_session, t.id, 900001, "admin", "لطفاً لینک اشتراک را آپدیت کنید.")
    closed = await close_ticket(db_session, t.id, rating=5)
    assert closed is not None and closed.status == "closed" and closed.rating == 5

    # Operator report + health
    await record_operator_report(db_session, u1.id, "irancell", "good")
    health = await get_operator_health_summary(db_session)
    assert any(h["operator"] == "irancell" and h["reports_24h"] == 1 for h in health)

    # Broadcast segments
    ids_all = await resolve_segment_user_ids(db_session, "all")
    assert set(ids_all) == {4001, 4002}
    bc = await create_broadcast(db_session, 900001, "never_bought", "تخفیف ویژه!")
    assert bc.total_count == 2

    # Stats
    stats = await get_admin_stats(db_session)
    assert stats["total_users"] == 2
    assert stats["pending_payments"] == 1
