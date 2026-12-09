"""Gift cards creation and atomic redemption service."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.db.models import GiftCard
from quantum_vpn.services.wallet import credit_wallet


async def create_gift_card(
    session: AsyncSession,
    amount: int,
    created_by: int | None = None,
    code: str | None = None,
) -> GiftCard:
    if amount <= 0:
        raise ValueError("مبلغ کارت هدیه باید مثبت باشد.")
    code_norm = (code or f"QV-{secrets.token_hex(4).upper()}").strip().upper()
    gc = GiftCard(
        code=code_norm,
        amount=amount,
        created_by=created_by,
        is_active=True,
    )
    session.add(gc)
    await session.flush()
    return gc


async def redeem_gift_card(
    session: AsyncSession,
    code: str,
    user_id: int,
) -> tuple[bool, str, int]:
    code_norm = code.strip().upper()
    gc = (await session.execute(select(GiftCard).where(GiftCard.code == code_norm))).scalars().first()
    if gc is None:
        return False, "کد هدیه نامعتبر است.", 0
    if not gc.is_active or gc.redeemed_by is not None:
        return False, "این کد هدیه قبلاً استفاده یا غیرفعال شده است.", 0

    now = datetime.now(timezone.utc)
    res = await session.execute(
        update(GiftCard)
        .where(GiftCard.id == gc.id, GiftCard.is_active.is_(True), GiftCard.redeemed_by.is_(None))
        .values(is_active=False, redeemed_by=user_id, redeemed_at=now)
    )
    if (res.rowcount or 0) == 0:
        return False, "این کد هدیه هم‌اکنون استفاده شده است.", 0

    await credit_wallet(
        session,
        user_id=user_id,
        amount=int(gc.amount),
        kind="gift",
        description=f"شارژ با کارت هدیه {gc.code}",
        ref_id=gc.code,
    )
    return True, f"کارت هدیه با موفقیت اعمال شد و {gc.amount:,} تومان به کیف پول شما اضافه گردید.", int(gc.amount)
