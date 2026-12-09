"""Admin-only REST API endpoints for the Mini App Admin Dashboard."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.core.formatting import format_jalali
from quantum_vpn.db.models import User
from quantum_vpn.services.audit import list_audit_logs, record_audit
from quantum_vpn.services.discounts import (
    create_discount,
    end_discount_manually,
    list_discounts,
)
from quantum_vpn.services.orders import (
    approve_card_payment,
    list_pending_card_payments,
    reject_card_payment,
)
from quantum_vpn.services.plans import create_plan, list_plans, update_plan
from quantum_vpn.services.settings import get_all_settings, set_setting
from quantum_vpn.services.stats import get_admin_stats
from quantum_vpn.services.tickets import list_open_tickets, reply_ticket
from quantum_vpn.services.users import search_users, set_ban_status
from quantum_vpn.services.wallet import adjust_balance
from quantum_vpn.web.auth import get_db, require_admin

router = APIRouter(prefix="/api/admin", tags=["admin"])


class RejectIn(BaseModel):
    reason: str = "اطلاعات فیش تایید نشد."


class PlanCreateIn(BaseModel):
    title: str
    description: str = ""
    traffic_gb: int
    days: int
    price: int
    max_devices: int = 2
    is_featured: bool = False


class PlanPatchIn(BaseModel):
    title: str | None = None
    price: int | None = None
    traffic_gb: int | None = None
    days: int | None = None
    is_active: bool | None = None
    is_featured: bool | None = None


class DiscountCreateIn(BaseModel):
    code: str
    kind: str = "percent"
    value: int
    max_uses: int | None = None
    per_user_limit: int = 1
    duration_hours: int | None = None
    min_amount: int = 0
    first_purchase_only: bool = False


class BalanceAdjustIn(BaseModel):
    delta: int
    description: str = "تنظیم از پنل وب ادمین"


class BanIn(BaseModel):
    banned: bool
    reason: str | None = None


class AdminReplyIn(BaseModel):
    text: str


class SettingsPatchIn(BaseModel):
    updates: dict[str, Any]


@router.get("/stats")
async def admin_stats(admin: User = Depends(require_admin), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await get_admin_stats(session)


@router.get("/payments/pending")
async def admin_pending_payments(admin: User = Depends(require_admin), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    rows = await list_pending_card_payments(session)
    return {
        "payments": [
            {
                "id": p.id,
                "user_id": p.user_id,
                "order_id": p.order_id,
                "amount": int(p.amount),
                "receipt_file_id": p.receipt_file_id,
                "created_jalali": format_jalali(p.created_at),
            }
            for p in rows
        ]
    }


@router.post("/payments/{payment_id}/approve")
async def admin_approve_payment(
    payment_id: int,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        res = await approve_card_payment(session, payment_id, admin_id=admin.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "already_processed": res.already_processed, "order_id": res.order.id}


@router.post("/payments/{payment_id}/reject")
async def admin_reject_payment(
    payment_id: int,
    payload: RejectIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        await reject_card_payment(session, payment_id, admin_id=admin.id, reason=payload.reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@router.get("/plans")
async def admin_list_plans(admin: User = Depends(require_admin), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    plans = await list_plans(session, active_only=False)
    return {
        "plans": [
            {
                "id": p.id,
                "title": p.title,
                "traffic_gb": p.traffic_gb,
                "days": p.days,
                "price": int(p.price),
                "is_active": p.is_active,
                "is_featured": p.is_featured,
            }
            for p in plans
        ]
    }


@router.post("/plans")
async def admin_create_plan(
    payload: PlanCreateIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    plan = await create_plan(
        session,
        title=payload.title,
        description=payload.description,
        traffic_gb=payload.traffic_gb,
        days=payload.days,
        price=payload.price,
        max_devices=payload.max_devices,
        is_featured=payload.is_featured,
    )
    await record_audit(session, "plan_created_web", admin.id, "admin", "plan", plan.id)
    return {"ok": True, "id": plan.id}


@router.patch("/plans/{plan_id}")
async def admin_patch_plan(
    plan_id: int,
    payload: PlanPatchIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    plan = await update_plan(session, plan_id, **payload.model_dump(exclude_none=True))
    if plan is None:
        raise HTTPException(status_code=404, detail="پلن یافت نشد.")
    await record_audit(session, "plan_updated_web", admin.id, "admin", "plan", plan.id)
    return {"ok": True}


@router.get("/discounts")
async def admin_list_discounts(admin: User = Depends(require_admin), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    dcs = await list_discounts(session)
    return {
        "discounts": [
            {
                "id": d.id,
                "code": d.code,
                "kind": d.kind,
                "value": d.value,
                "used_count": d.used_count,
                "max_uses": d.max_uses,
                "is_active": d.is_active,
                "ends_jalali": format_jalali(d.ends_at) if d.ends_at else "نامحدود",
            }
            for d in dcs
        ]
    }


@router.post("/discounts")
async def admin_create_discount(
    payload: DiscountCreateIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ends_at = (
        datetime.now(timezone.utc) + timedelta(hours=payload.duration_hours)
        if payload.duration_hours and payload.duration_hours > 0
        else None
    )
    try:
        dc = await create_discount(
            session,
            code=payload.code,
            kind=payload.kind,
            value=payload.value,
            max_uses=payload.max_uses,
            per_user_limit=payload.per_user_limit,
            ends_at=ends_at,
            min_amount=payload.min_amount,
            first_purchase_only=payload.first_purchase_only,
            created_by=admin.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "id": dc.id, "code": dc.code}


@router.post("/discounts/{discount_id}/end")
async def admin_end_discount(
    discount_id: int,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dc = await end_discount_manually(session, discount_id)
    if dc is None:
        raise HTTPException(status_code=404, detail="کد تخفیف یافت نشد.")
    return {"ok": True}


@router.get("/users")
async def admin_search_users(
    q: str = "",
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    users = await search_users(session, q, limit=30)
    return {
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "first_name": u.first_name,
                "balance": int(u.balance),
                "total_spent": int(u.total_spent),
                "loyalty_tier": u.loyalty_tier,
                "is_banned": u.is_banned,
                "test_used": u.test_used,
            }
            for u in users
        ]
    }


@router.post("/users/{user_id}/balance")
async def admin_adjust_balance(
    user_id: int,
    payload: BalanceAdjustIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        tx = await adjust_balance(session, user_id, payload.delta, payload.description, admin.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "balance_after": int(tx.balance_after)}


@router.post("/users/{user_id}/ban")
async def admin_ban_user(
    user_id: int,
    payload: BanIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    u = await set_ban_status(session, user_id, payload.banned, payload.reason)
    if u is None:
        raise HTTPException(status_code=404, detail="کاربر یافت نشد.")
    return {"ok": True, "is_banned": u.is_banned}


@router.get("/tickets")
async def admin_open_tickets(admin: User = Depends(require_admin), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    tkts = await list_open_tickets(session)
    return {
        "tickets": [
            {
                "id": t.id,
                "user_id": t.user_id,
                "subject": t.subject,
                "status": t.status,
                "last_message": t.messages[-1].text if t.messages else "",
            }
            for t in tkts
        ]
    }


@router.post("/tickets/{ticket_id}/reply")
async def admin_reply_ticket(
    ticket_id: int,
    payload: AdminReplyIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        await reply_ticket(session, ticket_id, admin.id, "admin", payload.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@router.get("/settings")
async def admin_get_settings(admin: User = Depends(require_admin), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await get_all_settings(session)


@router.patch("/settings")
async def admin_patch_settings(
    payload: SettingsPatchIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    for k, v in payload.updates.items():
        await set_setting(session, k, v)
    await record_audit(session, "settings_updated_web", admin.id, "admin", "settings", "bulk", payload.updates)
    return {"ok": True}


@router.get("/audit-logs")
async def admin_audit_logs(admin: User = Depends(require_admin), session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    logs = await list_audit_logs(session, limit=40)
    return {
        "logs": [
            {
                "id": l.id,
                "actor_id": l.actor_id,
                "actor_role": l.actor_role,
                "action": l.action,
                "target_type": l.target_type,
                "target_id": l.target_id,
                "details": l.details,
                "created_jalali": format_jalali(l.created_at),
            }
            for l in logs
        ]
    }
