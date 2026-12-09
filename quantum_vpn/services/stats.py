"""Admin dashboard KPI & analytics service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.db.models import Order, Payment, Subscription, Ticket, User


async def get_admin_stats(session: AsyncSession) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    day_ago = now - timedelta(days=1)
    week_ago = now - timedelta(days=7)
    month_ago = now - timedelta(days=30)

    total_users = int((await session.execute(select(func.count(User.id)))).scalar() or 0)
    new_users_24h = int(
        (await session.execute(select(func.count(User.id)).where(User.created_at >= day_ago))).scalar() or 0
    )
    test_users = int(
        (await session.execute(select(func.count(User.id)).where(User.test_used.is_(True)))).scalar() or 0
    )
    paid_users = int(
        (
            await session.execute(
                select(func.count(func.distinct(Order.user_id))).where(Order.status == "paid")
            )
        ).scalar()
        or 0
    )
    active_subs = int(
        (await session.execute(select(func.count(Subscription.id)).where(Subscription.status == "active"))).scalar()
        or 0
    )
    expired_subs = int(
        (await session.execute(select(func.count(Subscription.id)).where(Subscription.status == "expired"))).scalar()
        or 0
    )
    pending_payments = int(
        (
            await session.execute(
                select(func.count(Payment.id)).where(Payment.method == "card", Payment.status == "awaiting_review")
            )
        ).scalar()
        or 0
    )
    open_tickets = int(
        (await session.execute(select(func.count(Ticket.id)).where(Ticket.status == "open"))).scalar() or 0
    )

    async def _rev(since: datetime | None) -> int:
        stmt = select(func.coalesce(func.sum(Order.wallet_used + Order.final_amount), 0)).where(
            Order.status == "paid",
            Order.order_type != "topup",
        )
        if since:
            stmt = stmt.where(Order.paid_at >= since)
        return int((await session.execute(stmt)).scalar() or 0)

    rev_today = await _rev(day_ago)
    rev_week = await _rev(week_ago)
    rev_month = await _rev(month_ago)
    rev_total = await _rev(None)

    conversion_pct = round((paid_users / test_users) * 100, 1) if test_users > 0 else 0.0

    return {
        "total_users": total_users,
        "new_users_24h": new_users_24h,
        "test_users": test_users,
        "paid_users": paid_users,
        "trial_conversion_pct": conversion_pct,
        "active_subs": active_subs,
        "expired_subs": expired_subs,
        "pending_payments": pending_payments,
        "open_tickets": open_tickets,
        "revenue_today": rev_today,
        "revenue_week": rev_week,
        "revenue_month": rev_month,
        "revenue_total": rev_total,
    }
