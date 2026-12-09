"""Referral commission attribution, stats, and leaderboard service."""

from __future__ import annotations

from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.db.models import Order, ReferralEarning, User
from quantum_vpn.services.settings import get_setting
from quantum_vpn.services.wallet import credit_wallet


async def award_referral_commission(
    session: AsyncSession,
    buyer: User,
    order: Order,
) -> ReferralEarning | None:
    """Credit referrer wallet with configured commission % for a paid order (idempotent per order)."""
    if not buyer.referrer_id or buyer.referrer_id == buyer.id:
        return None
    if order.order_type == "topup":
        # Avoid double commission on wallet top-up + later spend; commission applies on actual subscription purchase
        return None

    existing = (
        await session.execute(select(ReferralEarning).where(ReferralEarning.order_id == order.id))
    ).scalars().first()
    if existing is not None:
        return existing

    rate = int(await get_setting(session, "referral_percent", 15))
    if rate <= 0:
        return None

    paid_base = int(order.wallet_used) + int(order.final_amount)
    commission = (paid_base * rate) // 100
    if commission <= 0:
        return None

    earning = ReferralEarning(
        referrer_id=buyer.referrer_id,
        referred_id=buyer.id,
        order_id=order.id,
        amount=commission,
        rate_percent=rate,
    )
    session.add(earning)
    await session.flush()

    await credit_wallet(
        session,
        user_id=buyer.referrer_id,
        amount=commission,
        kind="referral",
        description=f"پورسانت معرفی ({rate}٪) از سفارش #{order.id}",
        ref_id=f"order:{order.id}",
    )
    return earning


async def get_referral_stats(session: AsyncSession, user_id: int) -> dict[str, Any]:
    invited_count = int(
        (await session.execute(select(func.count(User.id)).where(User.referrer_id == user_id))).scalar() or 0
    )
    total_earned = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(ReferralEarning.amount), 0)).where(
                    ReferralEarning.referrer_id == user_id
                )
            )
        ).scalar()
        or 0
    )
    orders_count = int(
        (
            await session.execute(
                select(func.count(ReferralEarning.id)).where(ReferralEarning.referrer_id == user_id)
            )
        ).scalar()
        or 0
    )
    rate = int(await get_setting(session, "referral_percent", 15))
    return {
        "invited_count": invited_count,
        "orders_count": orders_count,
        "total_earned": total_earned,
        "rate_percent": rate,
    }


async def get_referral_leaderboard(session: AsyncSession, limit: int = 10) -> list[dict[str, Any]]:
    stmt = (
        select(
            ReferralEarning.referrer_id,
            func.sum(ReferralEarning.amount).label("earned"),
            func.count(ReferralEarning.id).label("conversions"),
        )
        .group_by(ReferralEarning.referrer_id)
        .order_by(desc("earned"))
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    board = []
    for uid, earned, conv in rows:
        u = await session.get(User, uid)
        name = (u.first_name if u else f"User {uid}") or f"User {uid}"
        board.append({"user_id": uid, "name": name, "earned": int(earned or 0), "conversions": int(conv or 0)})
    return board
