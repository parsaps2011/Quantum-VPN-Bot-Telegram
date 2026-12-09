"""Targeted broadcast messaging & user segmentation service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.db.models import Broadcast, Order, Subscription, User

SEGMENTS: dict[str, str] = {
    "all": "همه کاربران (غیرمسدود)",
    "active_subs": "کاربران دارای اشتراک فعال",
    "expired_subs": "کاربران دارای اشتراک منقضی‌شده",
    "never_bought": "کاربرانی که هرگز خرید نکرده‌اند",
    "test_only": "فقط تست گرفته‌اند اما خرید نکرده‌اند",
    "high_spenders": "مشتریان ویژه (خرید بالای ۴۰۰ هزار تومان)",
    "specific_ids": "کاربران مشخص (لیست آیدی)",
}


async def resolve_segment_user_ids(
    session: AsyncSession,
    segment: str,
    params: dict[str, Any] | None = None,
) -> list[int]:
    params = params or {}
    base_non_banned = select(User.id).where(User.is_banned.is_(False))

    if segment == "all":
        res = await session.execute(base_non_banned)
        return [int(r[0]) for r in res.all()]

    if segment == "active_subs":
        subq = select(Subscription.user_id).where(Subscription.status == "active").distinct()
        res = await session.execute(base_non_banned.where(User.id.in_(subq)))
        return [int(r[0]) for r in res.all()]

    if segment == "expired_subs":
        exp_subq = select(Subscription.user_id).where(Subscription.status == "expired").distinct()
        act_subq = select(Subscription.user_id).where(Subscription.status == "active").distinct()
        res = await session.execute(
            base_non_banned.where(User.id.in_(exp_subq), ~User.id.in_(act_subq))
        )
        return [int(r[0]) for r in res.all()]

    if segment == "never_bought":
        paid_subq = select(Order.user_id).where(Order.status == "paid").distinct()
        res = await session.execute(base_non_banned.where(~User.id.in_(paid_subq)))
        return [int(r[0]) for r in res.all()]

    if segment == "test_only":
        paid_subq = select(Order.user_id).where(Order.status == "paid").distinct()
        res = await session.execute(
            base_non_banned.where(User.test_used.is_(True), ~User.id.in_(paid_subq))
        )
        return [int(r[0]) for r in res.all()]

    if segment == "high_spenders":
        threshold = int(params.get("min_spent", 400_000))
        res = await session.execute(base_non_banned.where(User.total_spent >= threshold))
        return [int(r[0]) for r in res.all()]

    if segment == "specific_ids":
        raw_ids = params.get("user_ids") or []
        clean_ids = [int(x) for x in raw_ids if str(x).strip().isdigit()]
        if not clean_ids:
            return []
        res = await session.execute(base_non_banned.where(User.id.in_(clean_ids)))
        return [int(r[0]) for r in res.all()]

    raise ValueError(f"سگمنت نامعتبر: {segment}")


async def create_broadcast(
    session: AsyncSession,
    created_by: int,
    segment: str,
    text: str,
    photo_file_id: str | None = None,
    segment_params: dict[str, Any] | None = None,
    scheduled_at: datetime | None = None,
) -> Broadcast:
    if segment not in SEGMENTS:
        raise ValueError("سگمنت انتخاب‌شده معتبر نیست.")
    recipients = await resolve_segment_user_ids(session, segment, segment_params)
    bc = Broadcast(
        created_by=created_by,
        segment=segment,
        segment_params=segment_params or {},
        text=text.strip(),
        photo_file_id=photo_file_id,
        status="scheduled" if scheduled_at else "pending",
        scheduled_at=scheduled_at,
        total_count=len(recipients),
    )
    session.add(bc)
    await session.flush()
    return bc


async def cancel_broadcast(session: AsyncSession, broadcast_id: int) -> Broadcast | None:
    bc = await session.get(Broadcast, broadcast_id)
    if bc is None:
        return None
    if bc.status in ("pending", "scheduled", "running", "paused"):
        bc.status = "cancelled"
        bc.finished_at = datetime.now(timezone.utc)
        await session.flush()
    return bc


async def list_broadcasts(session: AsyncSession, limit: int = 20) -> list[Broadcast]:
    stmt = select(Broadcast).order_by(desc(Broadcast.id)).limit(limit)
    res = await session.execute(stmt)
    return list(res.scalars().all())
