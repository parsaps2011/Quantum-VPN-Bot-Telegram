"""User-facing REST API endpoints for the Quantum VPN 3D Telegram Mini App."""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.bot.handlers.user.guides_and_rules import GUIDES
from quantum_vpn.config import get_settings
from quantum_vpn.core.formatting import format_jalali, mask_card
from quantum_vpn.core.network_mode import get_mode_profile
from quantum_vpn.db.models import User
from quantum_vpn.services.discounts import validate_discount
from quantum_vpn.services.gift_cards import redeem_gift_card
from quantum_vpn.services.orders import (
    create_order,
    initiate_gateway_payment,
    list_user_orders,
    pay_order_with_wallet,
    submit_card_receipt,
)
from quantum_vpn.services.plans import (
    OPERATORS,
    get_operator_health_summary,
    list_plans,
    list_servers,
    record_operator_report,
)
from quantum_vpn.services.referral import get_referral_leaderboard, get_referral_stats
from quantum_vpn.services.settings import get_all_settings, list_bank_cards
from quantum_vpn.services.subscriptions import (
    build_app_deep_links,
    create_test_subscription,
    generate_qr_png,
    get_user_subscription,
    list_user_subscriptions,
    predict_depletion,
    regenerate_subscription_link,
    toggle_auto_renew,
)
from quantum_vpn.services.tickets import create_ticket, list_user_tickets, reply_ticket
from quantum_vpn.services.users import get_loyalty_info
from quantum_vpn.services.wallet import list_wallet_transactions
from quantum_vpn.web.auth import get_current_user, get_db

router = APIRouter(prefix="/api", tags=["user"])


class OperatorReportIn(BaseModel):
    operator: str
    status: str


class DiscountValidateIn(BaseModel):
    code: str
    amount: int
    plan_id: int | None = None


class OrderCreateIn(BaseModel):
    order_type: str = "new"  # new | renew | extra_volume | topup
    plan_id: int | None = None
    subscription_id: int | None = None
    topup_amount: int | None = None
    extra_gb: int = 0
    discount_code: str | None = None
    use_wallet: bool = False


class GiftRedeemIn(BaseModel):
    code: str


class TicketCreateIn(BaseModel):
    category: str = "general"
    subject: str = Field(min_length=2, max_length=180)
    text: str = Field(min_length=2, max_length=2000)


class TicketReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.get("/me")
async def api_me(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    subs = await list_user_subscriptions(session, user.id)
    active_subs = [s for s in subs if s.status == "active"]
    tier_label, tier_disc = get_loyalty_info(user.loyalty_tier)
    mode = get_mode_profile()
    settings_map = await get_all_settings(session)
    cfg = get_settings()
    return {
        "id": user.id,
        "username": user.username,
        "first_name": user.first_name,
        "balance": int(user.balance),
        "total_spent": int(user.total_spent),
        "loyalty_tier": user.loyalty_tier,
        "loyalty_label": tier_label,
        "loyalty_discount_percent": tier_disc,
        "test_used": user.test_used,
        "is_admin": user.is_admin,
        "ref_code": user.ref_code,
        "invite_link": f"https://t.me/{cfg.bot_username.lstrip('@')}?start=ref_{user.ref_code}",
        "active_subs_count": len(active_subs),
        "total_subs_count": len(subs),
        "network_mode": mode.mode.value,
        "network_badge": mode.badge_fa,
        "network_banner": mode.banner_fa,
        "sales_enabled": bool(settings_map.get("sales_enabled", True)),
        "test_enabled": bool(settings_map.get("test_enabled", True)),
        "card_payment_enabled": bool(settings_map.get("card_payment_enabled", True)),
        "gateway_payment_enabled": bool(settings_map.get("gateway_payment_enabled", True)),
    }


@router.get("/plans")
async def api_plans(
    operator: str | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    plans = await list_plans(session, active_only=True, operator=operator)
    return {
        "operators": OPERATORS,
        "plans": [
            {
                "id": p.id,
                "title": p.title,
                "description": p.description,
                "traffic_gb": p.traffic_gb,
                "days": p.days,
                "max_devices": p.max_devices,
                "price": int(p.price),
                "is_featured": p.is_featured,
                "operator_tags": p.operator_tags,
            }
            for p in plans
        ],
    }


@router.get("/status")
async def api_status(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    servers = await list_servers(session, active_only=True)
    ops = await get_operator_health_summary(session)
    return {
        "servers": [
            {
                "id": s.id,
                "name": s.name,
                "location": s.location,
                "flag": s.flag,
                "latency_ms": s.latency_ms,
                "mode": s.mode,
            }
            for s in servers
        ],
        "operators": ops,
    }


@router.post("/operator-report")
async def api_operator_report(
    payload: OperatorReportIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        await record_operator_report(session, user.id, payload.operator, payload.status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/test-account")
async def api_claim_test(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sub, err = await create_test_subscription(session, user.id)
    if err or sub is None:
        raise HTTPException(status_code=400, detail=err or "امکان ایجاد اکانت تست وجود ندارد.")
    return {
        "ok": True,
        "subscription": {
            "id": sub.id,
            "name": sub.name,
            "sub_link": sub.sub_link,
            "expire_jalali": format_jalali(sub.expire_at),
            "deep_links": build_app_deep_links(sub.sub_link, sub.name),
        },
    }


@router.get("/subscriptions")
async def api_subscriptions(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    subs = await list_user_subscriptions(session, user.id)
    items = []
    for s in subs:
        pred = predict_depletion(s)
        items.append(
            {
                "id": s.id,
                "name": s.name,
                "status": s.status,
                "is_test": s.is_test,
                "auto_renew": s.auto_renew,
                "sub_link": s.sub_link,
                "traffic_bytes": int(s.traffic_bytes),
                "used_bytes": int(s.used_bytes),
                "usage_percent": pred["usage_percent"],
                "days_left": pred["days_left"],
                "warning": pred["warning"],
                "expire_jalali": format_jalali(s.expire_at),
                "deep_links": build_app_deep_links(s.sub_link, s.name),
            }
        )
    return {"subscriptions": items}


@router.get("/subscriptions/{sub_id}/qr")
async def api_subscription_qr(
    sub_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> Response:
    sub = await get_user_subscription(session, sub_id, user_id=user.id)
    if sub is None:
        raise HTTPException(status_code=404, detail="اشتراک یافت نشد.")
    png = generate_qr_png(sub.sub_link)
    return Response(content=png, media_type="image/png")


@router.post("/subscriptions/{sub_id}/regenerate")
async def api_subscription_regen(
    sub_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sub = await get_user_subscription(session, sub_id, user_id=user.id)
    if sub is None:
        raise HTTPException(status_code=404, detail="اشتراک یافت نشد.")
    await regenerate_subscription_link(session, sub, actor_id=user.id)
    return {"ok": True, "sub_link": sub.sub_link}


@router.post("/subscriptions/{sub_id}/autorenew")
async def api_subscription_autorenew(
    sub_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sub = await get_user_subscription(session, sub_id, user_id=user.id)
    if sub is None:
        raise HTTPException(status_code=404, detail="اشتراک یافت نشد.")
    await toggle_auto_renew(session, sub)
    return {"ok": True, "auto_renew": sub.auto_renew}


@router.post("/discounts/validate")
async def api_validate_discount(
    payload: DiscountValidateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await validate_discount(session, payload.code, user.id, payload.amount, payload.plan_id)
    return {
        "valid": res.valid,
        "discount_amount": res.discount_amount,
        "error": res.error,
    }


@router.get("/cards")
async def api_bank_cards(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    cards = await list_bank_cards(session, active_only=True)
    return {
        "cards": [
            {
                "id": c.id,
                "card_number": mask_card(c.card_number),
                "raw_number": "".join(ch for ch in c.card_number if ch.isdigit()),
                "holder_name": c.holder_name,
                "bank_name": c.bank_name,
            }
            for c in cards
        ]
    }


@router.post("/orders")
async def api_create_order(
    payload: OrderCreateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        order = await create_order(
            session,
            user_id=user.id,
            order_type=payload.order_type,
            plan_id=payload.plan_id,
            subscription_id=payload.subscription_id,
            topup_amount=payload.topup_amount,
            extra_gb=payload.extra_gb,
            discount_code=payload.discount_code,
            use_wallet=payload.use_wallet,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": order.id,
        "order_type": order.order_type,
        "amount": int(order.amount),
        "discount_amount": int(order.discount_amount),
        "loyalty_discount_amount": int(order.loyalty_discount_amount),
        "wallet_used": int(order.wallet_used),
        "final_amount": int(order.final_amount),
        "status": order.status,
    }


@router.post("/orders/{order_id}/pay-wallet")
async def api_pay_wallet(
    order_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        res = await pay_order_with_wallet(session, order_id, user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "order_id": res.order.id,
        "subscription_id": res.subscription.id if res.subscription else None,
        "sub_link": res.subscription.sub_link if res.subscription else None,
    }


@router.post("/orders/{order_id}/pay-gateway")
async def api_pay_gateway(
    order_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        payment, pay_url = await initiate_gateway_payment(session, order_id, user.id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "payment_id": payment.id,
        "authority": payment.authority,
        "pay_url": pay_url,
        "gateway": payment.gateway_name,
    }


@router.post("/orders/{order_id}/submit-card")
async def api_submit_card(
    order_id: int,
    receipt: UploadFile = File(...),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    content = await receipt.read()
    if not content or len(content) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="حجم تصویر فیش نامعتبر است (حداکثر ۸ مگابایت).")
    file_ref = f"webapp_upload:{hashlib.sha256(content).hexdigest()[:24]}"
    try:
        payment, is_dup = await submit_card_receipt(
            session,
            order_id=order_id,
            user_id=user.id,
            receipt_file_id=file_ref,
            receipt_bytes=content,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "payment_id": payment.id, "duplicate_warning": is_dup}


@router.get("/wallet/transactions")
async def api_wallet_txs(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    txs = await list_wallet_transactions(session, user.id, limit=25)
    orders = await list_user_orders(session, user.id, limit=15)
    return {
        "transactions": [
            {
                "id": tx.id,
                "amount": int(tx.amount),
                "kind": tx.kind,
                "description": tx.description,
                "balance_after": int(tx.balance_after),
                "created_jalali": format_jalali(tx.created_at),
            }
            for tx in txs
        ],
        "orders": [
            {
                "id": o.id,
                "order_type": o.order_type,
                "amount": int(o.amount),
                "final_amount": int(o.final_amount),
                "status": o.status,
                "created_jalali": format_jalali(o.created_at),
            }
            for o in orders
        ],
    }


@router.post("/gift-cards/redeem")
async def api_redeem_gift(
    payload: GiftRedeemIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ok, msg, amount = await redeem_gift_card(session, payload.code, user.id)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg, "amount": amount}


@router.get("/referral")
async def api_referral(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    stats = await get_referral_stats(session, user.id)
    board = await get_referral_leaderboard(session, limit=8)
    cfg = get_settings()
    return {
        "ref_code": user.ref_code,
        "invite_link": f"https://t.me/{cfg.bot_username.lstrip('@')}?start=ref_{user.ref_code}",
        "stats": stats,
        "leaderboard": board,
    }


@router.get("/tickets")
async def api_tickets(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    tkts = await list_user_tickets(session, user.id)
    return {
        "tickets": [
            {
                "id": t.id,
                "category": t.category,
                "subject": t.subject,
                "status": t.status,
                "created_jalali": format_jalali(t.created_at),
                "messages": [
                    {
                        "sender_role": m.sender_role,
                        "text": m.text,
                        "created_jalali": format_jalali(m.created_at),
                    }
                    for m in t.messages
                ],
            }
            for t in tkts
        ]
    }


@router.post("/tickets")
async def api_create_ticket(
    payload: TicketCreateIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tkt = await create_ticket(session, user.id, payload.subject, payload.text, payload.category)
    return {"ok": True, "ticket_id": tkt.id}


@router.post("/tickets/{ticket_id}/reply")
async def api_reply_ticket(
    ticket_id: int,
    payload: TicketReplyIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        await reply_ticket(session, ticket_id, user.id, "user", payload.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@router.get("/guides")
async def api_guides(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    s = await get_all_settings(session)
    return {"guides": GUIDES, "rules": s.get("rules_text", "")}
