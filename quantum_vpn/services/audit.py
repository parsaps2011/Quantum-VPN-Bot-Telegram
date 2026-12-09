"""Audit logging service (DB + file + optional Telegram admin log channel)."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.core.formatting import safe_html
from quantum_vpn.core.logging_setup import send_log_channel
from quantum_vpn.db.models import AuditLog

logger = logging.getLogger("quantum_vpn.audit")


async def record_audit(
    session: AsyncSession,
    action: str,
    actor_id: int | None = None,
    actor_role: str = "system",
    target_type: str | None = None,
    target_id: str | int | None = None,
    details: dict[str, Any] | None = None,
    notify_channel: bool = False,
    channel_text: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor_id=actor_id,
        actor_role=actor_role,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        details=details or {},
    )
    session.add(entry)
    await session.flush()

    logger.info(
        "AUDIT action=%s actor=%s(%s) target=%s:%s details=%s",
        action,
        actor_id,
        actor_role,
        target_type,
        target_id,
        details or {},
    )

    if notify_channel:
        msg = channel_text or (
            f"🧾 <b>لاگ سیستم</b>\n"
            f"• عملیات: <code>{safe_html(action)}</code>\n"
            f"• عامل: <code>{actor_id}</code> ({safe_html(actor_role)})\n"
            f"• هدف: <code>{safe_html(str(target_type))}:{safe_html(str(target_id))}</code>"
        )
        await send_log_channel(msg)
    return entry


async def list_audit_logs(
    session: AsyncSession,
    limit: int = 30,
    action: str | None = None,
) -> list[AuditLog]:
    stmt = select(AuditLog).order_by(desc(AuditLog.id)).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    res = await session.execute(stmt)
    return list(res.scalars().all())
