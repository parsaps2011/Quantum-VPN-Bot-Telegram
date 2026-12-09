"""User management, loyalty tiers, referral attribution, and admin controls."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.config import get_settings
from quantum_vpn.db.models import User

LOYALTY_TIERS = (
    # (tier_key, fa_label, min_spent_toman, auto_discount_percent)
    ("quantum", "کوانتوم 💠", 3_000_000, 10),
    ("gold", "طلایی 👑", 1_200_000, 6),
    ("silver", "نقره‌ای ⭐", 400_000, 3),
    ("bronze", "برنزی 🔹", 0, 0),
)


def compute_loyalty_tier(total_spent: int) -> tuple[str, str, int]:
    for key, label, threshold, disc_pct in LOYALTY_TIERS:
        if total_spent >= threshold:
            return key, label, disc_pct
    return "bronze", "برنزی 🔹", 0


def get_loyalty_info(tier: str) -> tuple[str, int]:
    for key, label, _threshold, disc_pct in LOYALTY_TIERS:
        if key == tier:
            return label, disc_pct
    return "برنزی 🔹", 0


def _generate_ref_code(tg_id: int) -> str:
    return f"Q{tg_id % 10000:04d}{secrets.token_hex(3).upper()}"


async def upsert_user(
    session: AsyncSession,
    tg_id: int,
    username: str | None = None,
    first_name: str = "",
    last_name: str | None = None,
    ref_code_used: str | None = None,
) -> tuple[User, bool]:
    """Create or update a Telegram user. Returns (user, is_new)."""
    settings = get_settings()
    user = await session.get(User, tg_id)
    now = datetime.now(timezone.utc)

    if user is not None:
        user.username = username
        if first_name:
            user.first_name = first_name
        user.last_name = last_name
        user.last_seen = now
        if tg_id in settings.admin_ids and not user.is_admin:
            user.is_admin = True
            user.admin_role = "owner"
        await session.flush()
        return user, False

    referrer_id: int | None = None
    if ref_code_used:
        code_clean = ref_code_used.strip()
        if code_clean.startswith("ref_"):
            code_clean = code_clean[4:]
        res = await session.execute(select(User).where(User.ref_code == code_clean))
        ref_user = res.scalars().first()
        if ref_user is not None and ref_user.id != tg_id:
            referrer_id = ref_user.id

    is_admin = tg_id in settings.admin_ids
    user = User(
        id=tg_id,
        username=username,
        first_name=first_name or "کاربر",
        last_name=last_name,
        lang=settings.default_lang,
        ref_code=_generate_ref_code(tg_id),
        referrer_id=referrer_id,
        is_admin=is_admin,
        admin_role="owner" if is_admin else None,
        created_at=now,
        last_seen=now,
    )
    session.add(user)
    await session.flush()
    return user, True


async def get_user(session: AsyncSession, tg_id: int) -> User | None:
    return await session.get(User, tg_id)


async def accept_rules(session: AsyncSession, tg_id: int) -> User | None:
    user = await session.get(User, tg_id)
    if user:
        user.accepted_rules = True
        await session.flush()
    return user


async def set_preferred_operator(session: AsyncSession, tg_id: int, operator: str) -> User | None:
    user = await session.get(User, tg_id)
    if user:
        user.preferred_operator = operator
        await session.flush()
    return user


async def set_ban_status(
    session: AsyncSession,
    tg_id: int,
    banned: bool,
    reason: str | None = None,
) -> User | None:
    user = await session.get(User, tg_id)
    if user is None:
        return None
    user.is_banned = banned
    user.ban_reason = reason if banned else None
    await session.flush()
    return user


async def search_users(session: AsyncSession, query: str, limit: int = 20) -> list[User]:
    q = query.strip().lstrip("@")
    stmt = select(User)
    if q.isdigit():
        stmt = stmt.where(or_(User.id == int(q), User.username.ilike(f"%{q}%")))
    elif q:
        stmt = stmt.where(
            or_(
                User.username.ilike(f"%{q}%"),
                User.first_name.ilike(f"%{q}%"),
                User.ref_code.ilike(f"%{q}%"),
            )
        )
    stmt = stmt.order_by(User.created_at.desc()).limit(limit)
    res = await session.execute(stmt)
    return list(res.scalars().all())


async def count_users(session: AsyncSession) -> int:
    res = await session.execute(select(func.count(User.id)))
    return int(res.scalar() or 0)


async def refresh_loyalty_tier(session: AsyncSession, user: User) -> str:
    tier_key, _label, _disc = compute_loyalty_tier(int(user.total_spent))
    user.loyalty_tier = tier_key
    await session.flush()
    return tier_key
