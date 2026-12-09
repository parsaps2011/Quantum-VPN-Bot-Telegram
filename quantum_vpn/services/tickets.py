"""Support ticket system service."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.db.models import Ticket, TicketMessage


async def create_ticket(
    session: AsyncSession,
    user_id: int,
    subject: str,
    text: str,
    category: str = "general",
    file_id: str | None = None,
) -> Ticket:
    subj = subject.strip()[:180]
    body = text.strip()
    if not subj or not body:
        raise ValueError("موضوع و متن تیکت نمی‌توانند خالی باشند.")
    ticket = Ticket(
        user_id=user_id,
        category=category,
        subject=subj,
        status="open",
    )
    session.add(ticket)
    await session.flush()

    msg = TicketMessage(
        ticket_id=ticket.id,
        sender_id=user_id,
        sender_role="user",
        text=body,
        file_id=file_id,
    )
    session.add(msg)
    await session.flush()
    await session.refresh(ticket)
    return ticket


async def reply_ticket(
    session: AsyncSession,
    ticket_id: int,
    sender_id: int,
    sender_role: str,
    text: str,
    file_id: str | None = None,
) -> Ticket:
    ticket = await session.get(Ticket, ticket_id)
    if ticket is None:
        raise ValueError("تیکت یافت نشد.")
    body = text.strip()
    if not body:
        raise ValueError("متن پاسخ نمی‌تواند خالی باشد.")

    msg = TicketMessage(
        ticket_id=ticket.id,
        sender_id=sender_id,
        sender_role=sender_role,
        text=body,
        file_id=file_id,
    )
    session.add(msg)
    ticket.status = "answered" if sender_role == "admin" else "open"
    ticket.updated_at = datetime.now(timezone.utc)
    await session.flush()
    await session.refresh(ticket)
    return ticket


async def close_ticket(session: AsyncSession, ticket_id: int, rating: int | None = None) -> Ticket | None:
    ticket = await session.get(Ticket, ticket_id)
    if ticket is None:
        return None
    ticket.status = "closed"
    if rating is not None and 1 <= rating <= 5:
        ticket.rating = rating
    ticket.updated_at = datetime.now(timezone.utc)
    await session.flush()
    return ticket


async def list_user_tickets(session: AsyncSession, user_id: int, limit: int = 20) -> list[Ticket]:
    stmt = select(Ticket).where(Ticket.user_id == user_id).order_by(desc(Ticket.updated_at)).limit(limit)
    res = await session.execute(stmt)
    return list(res.scalars().all())


async def list_open_tickets(session: AsyncSession, limit: int = 30) -> list[Ticket]:
    stmt = (
        select(Ticket)
        .where(Ticket.status.in_(("open", "answered")))
        .order_by(desc(Ticket.updated_at))
        .limit(limit)
    )
    res = await session.execute(stmt)
    return list(res.scalars().all())
