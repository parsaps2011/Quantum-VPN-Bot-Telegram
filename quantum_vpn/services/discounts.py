"""Discount codes & promotional campaigns service with full constraints and atomic usage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.db.models import DiscountCode, DiscountUsage, Order


@dataclass
class DiscountValidationResult:
    valid: bool
    discount: DiscountCode | None = None
    discount_amount: int = 0
    error: str | None = None


async def create_discount(
    session: AsyncSession,
    code: str,
    kind: str,
    value: int,
    max_uses: int | None = None,
    per_user_limit: int = 1,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    plan_ids: list[int] | None = None,
    min_amount: int = 0,
    first_purchase_only: bool = False,
    created_by: int | None = None,
) -> DiscountCode:
    code_norm = code.strip().upper()
    if not code_norm:
        raise ValueError("کد تخفیف نمی‌تواند خالی باشد.")
    if kind not in ("percent", "fixed"):
        raise ValueError("نوع تخفیف نامعتبر است.")
    if kind == "percent" and not (1 <= value <= 100):
        raise ValueError("درصد تخفیف باید بین ۱ تا ۱۰۰ باشد.")
    if kind == "fixed" and value <= 0:
        raise ValueError("مبلغ تخفیف باید مثبت باشد.")

    existing = (await session.execute(select(DiscountCode).where(DiscountCode.code == code_norm))).scalars().first()
    if existing is not None:
        raise ValueError("این کد تخفیف قبلاً ثبت شده است.")

    dc = DiscountCode(
        code=code_norm,
        kind=kind,
        value=value,
        max_uses=max_uses,
        per_user_limit=per_user_limit,
        starts_at=starts_at,
        ends_at=ends_at,
        plan_ids=plan_ids,
        min_amount=min_amount,
        first_purchase_only=first_purchase_only,
        is_active=True,
        created_by=created_by,
    )
    session.add(dc)
    await session.flush()
    return dc


async def validate_discount(
    session: AsyncSession,
    code: str,
    user_id: int,
    amount: int,
    plan_id: int | None = None,
) -> DiscountValidationResult:
    code_norm = code.strip().upper()
    dc = (await session.execute(select(DiscountCode).where(DiscountCode.code == code_norm))).scalars().first()
    if dc is None:
        return DiscountValidationResult(valid=False, error="کد تخفیف یافت نشد.")
    if not dc.is_active:
        return DiscountValidationResult(valid=False, error="این کد تخفیف غیرفعال یا پایان‌یافته است.")

    now = datetime.now(timezone.utc)
    if dc.starts_at:
        starts = dc.starts_at if dc.starts_at.tzinfo else dc.starts_at.replace(tzinfo=timezone.utc)
        if now < starts:
            return DiscountValidationResult(valid=False, error="زمان شروع این کد تخفیف هنوز فرا نرسیده است.")
    if dc.ends_at:
        ends = dc.ends_at if dc.ends_at.tzinfo else dc.ends_at.replace(tzinfo=timezone.utc)
        if now > ends:
            return DiscountValidationResult(valid=False, error="مهلت استفاده از این کد تخفیف به پایان رسیده است.")

    if dc.max_uses is not None and dc.used_count >= dc.max_uses:
        return DiscountValidationResult(valid=False, error="ظرفیت استفاده از این کد تخفیف تکمیل شده است.")

    if dc.min_amount and amount < dc.min_amount:
        return DiscountValidationResult(
            valid=False,
            error=f"حداقل مبلغ سفارش برای این کد {dc.min_amount:,} تومان است.",
        )

    if dc.plan_ids and plan_id is not None and plan_id not in dc.plan_ids:
        return DiscountValidationResult(valid=False, error="این کد تخفیف برای پلن انتخاب‌شده قابل استفاده نیست.")

    # Check per-user usage limit
    used_by_user = int(
        (
            await session.execute(
                select(func.count(DiscountUsage.id)).where(
                    DiscountUsage.discount_id == dc.id,
                    DiscountUsage.user_id == user_id,
                )
            )
        ).scalar()
        or 0
    )
    if used_by_user >= dc.per_user_limit:
        return DiscountValidationResult(valid=False, error="شما قبلاً به سقف مجاز از این کد تخفیف استفاده کرده‌اید.")

    if dc.first_purchase_only:
        paid_orders = int(
            (
                await session.execute(
                    select(func.count(Order.id)).where(
                        Order.user_id == user_id,
                        Order.status == "paid",
                    )
                )
            ).scalar()
            or 0
        )
        if paid_orders > 0:
            return DiscountValidationResult(valid=False, error="این کد تخفیف فقط مخصوص خرید اول است.")

    if dc.kind == "percent":
        disc_amount = (amount * dc.value) // 100
    else:
        disc_amount = min(amount, dc.value)

    return DiscountValidationResult(valid=True, discount=dc, discount_amount=disc_amount)


async def consume_discount_atomic(
    session: AsyncSession,
    discount_id: int,
    user_id: int,
    order_id: int,
) -> bool:
    """Atomically increment used_count respecting max_uses, and record DiscountUsage."""
    dc = await session.get(DiscountCode, discount_id)
    if dc is None or not dc.is_active:
        return False

    stmt = update(DiscountCode).where(DiscountCode.id == discount_id, DiscountCode.is_active.is_(True))
    if dc.max_uses is not None:
        stmt = stmt.where(DiscountCode.used_count < dc.max_uses)
    stmt = stmt.values(used_count=DiscountCode.used_count + 1)
    res = await session.execute(stmt)
    if (res.rowcount or 0) == 0:
        return False

    session.add(DiscountUsage(discount_id=discount_id, user_id=user_id, order_id=order_id))
    await session.flush()
    return True


async def end_discount_manually(session: AsyncSession, discount_id: int) -> DiscountCode | None:
    dc = await session.get(DiscountCode, discount_id)
    if dc is None:
        return None
    dc.is_active = False
    await session.flush()
    return dc


async def list_discounts(session: AsyncSession, active_only: bool = False) -> list[DiscountCode]:
    stmt = select(DiscountCode).order_by(desc(DiscountCode.id))
    if active_only:
        stmt = stmt.where(DiscountCode.is_active.is_(True))
    res = await session.execute(stmt)
    return list(res.scalars().all())
