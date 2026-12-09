"""Atomic wallet balance and transaction ledger service."""

from __future__ import annotations

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.db.models import User, WalletTransaction


class InsufficientBalanceError(ValueError):
    pass


async def credit_wallet(
    session: AsyncSession,
    user_id: int,
    amount: int,
    kind: str,
    description: str = "",
    ref_id: str | None = None,
) -> WalletTransaction:
    if amount <= 0:
        raise ValueError("Credit amount must be positive.")
    await session.execute(
        update(User)
        .where(User.id == user_id)
        .values(balance=User.balance + amount)
    )
    user = await session.get(User, user_id)
    if user is None:
        raise ValueError("User not found.")
    await session.refresh(user)

    tx = WalletTransaction(
        user_id=user_id,
        amount=amount,
        kind=kind,
        ref_id=ref_id,
        description=description,
        balance_after=int(user.balance),
    )
    session.add(tx)
    await session.flush()
    return tx


async def debit_wallet(
    session: AsyncSession,
    user_id: int,
    amount: int,
    kind: str = "purchase",
    description: str = "",
    ref_id: str | None = None,
) -> WalletTransaction:
    if amount <= 0:
        raise ValueError("Debit amount must be positive.")
    res = await session.execute(
        update(User)
        .where(User.id == user_id, User.balance >= amount)
        .values(balance=User.balance - amount)
    )
    if (res.rowcount or 0) == 0:
        raise InsufficientBalanceError("موجودی کیف پول کافی نیست.")

    user = await session.get(User, user_id)
    assert user is not None
    await session.refresh(user)

    tx = WalletTransaction(
        user_id=user_id,
        amount=-amount,
        kind=kind,
        ref_id=ref_id,
        description=description,
        balance_after=int(user.balance),
    )
    session.add(tx)
    await session.flush()
    return tx


async def adjust_balance(
    session: AsyncSession,
    user_id: int,
    delta: int,
    description: str,
    admin_id: int,
) -> WalletTransaction:
    if delta == 0:
        raise ValueError("Delta cannot be zero.")
    if delta > 0:
        return await credit_wallet(
            session,
            user_id=user_id,
            amount=delta,
            kind="admin_adjust",
            description=description,
            ref_id=f"admin:{admin_id}",
        )
    return await debit_wallet(
        session,
        user_id=user_id,
        amount=abs(delta),
        kind="admin_adjust",
        description=description,
        ref_id=f"admin:{admin_id}",
    )


async def list_wallet_transactions(
    session: AsyncSession,
    user_id: int,
    limit: int = 20,
) -> list[WalletTransaction]:
    stmt = (
        select(WalletTransaction)
        .where(WalletTransaction.user_id == user_id)
        .order_by(desc(WalletTransaction.id))
        .limit(limit)
    )
    res = await session.execute(stmt)
    return list(res.scalars().all())
