"""Background scheduler jobs: expiry/volume reminders, auto-expiry, scheduled broadcasts, payment cleanup."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from quantum_vpn.db.models import Broadcast, Payment, Subscription
from quantum_vpn.db.session import get_session_factory
from quantum_vpn.services.broadcast import resolve_segment_user_ids

logger = logging.getLogger("quantum_vpn.scheduler")


async def check_subscriptions_and_reminders(bot: Any | None = None) -> dict[str, int]:
    """Mark expired subs and send 3-day / 1-day / 80%-volume reminders."""
    now = datetime.now(timezone.utc)
    expired_marked = 0
    reminders_sent = 0
    factory = get_session_factory()

    async with factory() as session:
        res = await session.execute(select(Subscription).where(Subscription.status == "active"))
        subs = list(res.scalars().all())
        for sub in subs:
            exp = sub.expire_at if sub.expire_at.tzinfo else sub.expire_at.replace(tzinfo=timezone.utc)
            flags = dict(sub.reminded_flags or {})

            if exp <= now:
                sub.status = "expired"
                expired_marked += 1
                if bot and not flags.get("expired"):
                    try:
                        await bot.send_message(
                            chat_id=sub.user_id,
                            text=(
                                f"🔴 <b>اشتراک «{sub.name}» منقضی شد!</b>\n"
                                f"برای تمدید سریع و بدون قطعی از بخش «اشتراک‌های من» اقدام کنید."
                            ),
                            parse_mode="HTML",
                        )
                        flags["expired"] = True
                        reminders_sent += 1
                    except Exception:
                        pass
                sub.reminded_flags = flags
                continue

            hours_left = (exp - now).total_seconds() / 3600.0
            if bot and 0 < hours_left <= 24 and not flags.get("1d"):
                try:
                    await bot.send_message(
                        chat_id=sub.user_id,
                        text=f"⏳ کمتر از <b>۲۴ ساعت</b> تا پایان اشتراک «{sub.name}» باقی مانده است!",
                        parse_mode="HTML",
                    )
                    flags["1d"] = True
                    reminders_sent += 1
                except Exception:
                    pass
            elif bot and 24 < hours_left <= 72 and not flags.get("3d"):
                try:
                    await bot.send_message(
                        chat_id=sub.user_id,
                        text=f"🔔 کمتر از <b>۳ روز</b> تا پایان اشتراک «{sub.name}» باقی مانده است.",
                        parse_mode="HTML",
                    )
                    flags["3d"] = True
                    reminders_sent += 1
                except Exception:
                    pass

            if bot and sub.traffic_bytes > 0:
                pct = (sub.used_bytes / sub.traffic_bytes) * 100
                if pct >= 80 and not flags.get("vol_80"):
                    try:
                        await bot.send_message(
                            chat_id=sub.user_id,
                            text=f"⚠️ بیش از <b>۸۰٪</b> حجم اشتراک «{sub.name}» مصرف شده است.",
                            parse_mode="HTML",
                        )
                        flags["vol_80"] = True
                        reminders_sent += 1
                    except Exception:
                        pass

            sub.reminded_flags = flags
        await session.commit()

    return {"expired_marked": expired_marked, "reminders_sent": reminders_sent}


async def cleanup_stale_gateway_payments(max_age_minutes: int = 45) -> int:
    """Expire abandoned pending online gateway payments."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)
    factory = get_session_factory()
    count = 0
    async with factory() as session:
        res = await session.execute(
            select(Payment).where(
                Payment.method == "gateway",
                Payment.status == "pending",
                Payment.created_at < cutoff,
            )
        )
        for p in res.scalars().all():
            p.status = "expired"
            count += 1
        await session.commit()
    return count


async def process_scheduled_broadcasts(bot: Any | None = None) -> int:
    """Send any scheduled broadcasts whose scheduled_at has passed."""
    if bot is None:
        return 0
    now = datetime.now(timezone.utc)
    factory = get_session_factory()
    processed = 0
    async with factory() as session:
        res = await session.execute(
            select(Broadcast).where(
                Broadcast.status == "scheduled",
                Broadcast.scheduled_at <= now,
            )
        )
        for bc in res.scalars().all():
            bc.status = "running"
            recipients = await resolve_segment_user_ids(session, bc.segment, bc.segment_params)
            sent, failed = 0, 0
            for uid in recipients:
                try:
                    if bc.photo_file_id:
                        await bot.send_photo(chat_id=uid, photo=bc.photo_file_id, caption=bc.text, parse_mode="HTML")
                    else:
                        await bot.send_message(chat_id=uid, text=bc.text, parse_mode="HTML")
                    sent += 1
                except Exception:
                    failed += 1
            bc.sent_count = sent
            bc.failed_count = failed
            bc.status = "completed"
            bc.finished_at = datetime.now(timezone.utc)
            processed += 1
        await session.commit()
    return processed


def create_scheduler(bot: Any | None = None) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(check_subscriptions_and_reminders, "interval", minutes=10, kwargs={"bot": bot}, id="sub_reminders")
    scheduler.add_job(cleanup_stale_gateway_payments, "interval", minutes=15, id="cleanup_payments")
    scheduler.add_job(process_scheduled_broadcasts, "interval", minutes=2, kwargs={"bot": bot}, id="scheduled_broadcasts")
    return scheduler
