"""Subscriptions lifecycle service: test accounts, creation, renewal, extra volume, QR, smart depletion."""

from __future__ import annotations

import io
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import qrcode
from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.db.models import Plan, Server, Subscription, User
from quantum_vpn.panels.registry import get_panel_adapter
from quantum_vpn.services.audit import record_audit
from quantum_vpn.services.settings import get_setting

GB_BYTES = 1024**3


def generate_qr_png(data: str) -> bytes:
    """Generate a crisp PNG QR code in memory for subscription links."""
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0b1220", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def build_app_deep_links(sub_link: str, name: str = "QuantumVPN") -> dict[str, str]:
    """Build one-tap import deep links for major VPN clients."""
    from urllib.parse import quote

    enc_url = quote(sub_link, safe="")
    enc_name = quote(name, safe="")
    return {
        "v2rayng": f"v2rayng://install-sub?url={enc_url}&name={enc_name}",
        "hiddify": f"hiddify://import/{sub_link}#{enc_name}",
        "streisand": f"streisand://import/{sub_link}#{enc_name}",
        "v2box": f"v2box://install-sub?url={enc_url}&name={enc_name}",
    }


def predict_depletion(sub: Subscription) -> dict[str, Any]:
    """Smart renew predictor: estimate days until volume depletion based on usage velocity."""
    now = datetime.now(timezone.utc)
    exp = sub.expire_at if sub.expire_at.tzinfo else sub.expire_at.replace(tzinfo=timezone.utc)
    created = sub.created_at if sub.created_at.tzinfo else sub.created_at.replace(tzinfo=timezone.utc)

    days_left = max(0, (exp - now).days)
    hours_left = max(0, int((exp - now).total_seconds() // 3600))
    elapsed_days = max(0.25, (now - created).total_seconds() / 86400.0)

    if sub.traffic_bytes <= 0:
        return {
            "days_left": days_left,
            "hours_left": hours_left,
            "usage_percent": 0,
            "predicted_depletion_days": None,
            "warning": None,
        }

    usage_pct = min(100, int((sub.used_bytes / sub.traffic_bytes) * 100))
    remaining_bytes = max(0, sub.traffic_bytes - sub.used_bytes)
    daily_rate = sub.used_bytes / elapsed_days

    predicted_days: int | None = None
    warning: str | None = None
    if daily_rate > 10 * 1024 * 1024 and remaining_bytes > 0:
        predicted_days = max(1, int(remaining_bytes / daily_rate))
        if predicted_days < days_left and predicted_days <= 5:
            warning = f"با الگوی مصرف فعلی، حجم شما حدود {predicted_days} روز دیگر تمام می‌شود."
    elif usage_pct >= 85:
        warning = "بیش از ۸۵٪ حجم اشتراک مصرف شده است؛ پیشنهاد می‌کنیم حجم اضافه یا تمدید کنید."

    return {
        "days_left": days_left,
        "hours_left": hours_left,
        "usage_percent": usage_pct,
        "predicted_depletion_days": predicted_days,
        "warning": warning,
    }


async def create_test_subscription(
    session: AsyncSession,
    user_id: int,
) -> tuple[Subscription | None, str | None]:
    """Atomically claim a one-time free test account for the user."""
    enabled = await get_setting(session, "test_enabled", True)
    if not enabled:
        return None, "دریافت اکانت تست موقتاً غیرفعال است."

    # Atomic CAS so concurrent clicks cannot create two test accounts
    res = await session.execute(
        update(User)
        .where(User.id == user_id, User.test_used.is_(False))
        .values(test_used=True)
    )
    if (res.rowcount or 0) == 0:
        return None, "شما قبلاً اکانت تست رایگان خود را دریافت کرده‌اید."

    test_gb = int(await get_setting(session, "test_traffic_gb", 1))
    test_hours = int(await get_setting(session, "test_hours", 24))
    traffic_bytes = max(1, test_gb) * GB_BYTES

    panel = get_panel_adapter()
    username = f"qtest_{user_id}_{secrets.token_hex(2)}"
    panel_user = await panel.create_test(
        username=username,
        traffic_bytes=traffic_bytes,
        hours=test_hours,
        server_key="cf_panel_1",
    )

    expire_at = panel_user.expire_at or (datetime.now(timezone.utc) + timedelta(hours=test_hours))
    sub = Subscription(
        user_id=user_id,
        plan_id=None,
        server_id=None,
        name=f"اکانت تست کوانتوم ({test_gb}GB)",
        panel_user_id=panel_user.panel_user_id,
        sub_link=panel_user.sub_link,
        configs=panel_user.configs,
        traffic_bytes=traffic_bytes,
        used_bytes=0,
        expire_at=expire_at,
        status="active",
        is_test=True,
    )
    session.add(sub)
    await session.flush()

    await record_audit(
        session,
        action="test_account_created",
        actor_id=user_id,
        actor_role="user",
        target_type="subscription",
        target_id=sub.id,
        details={"traffic_gb": test_gb, "hours": test_hours},
        notify_channel=True,
        channel_text=(
            f"🧪 <b>اکانت تست جدید ایجاد شد</b>\n"
            f"• کاربر: <code>{user_id}</code>\n"
            f"• حجم: {test_gb} گیگابایت • مدت: {test_hours} ساعت"
        ),
    )
    return sub, None


async def provision_new_subscription(
    session: AsyncSession,
    user_id: int,
    plan: Plan,
    custom_name: str | None = None,
) -> Subscription:
    panel = get_panel_adapter()
    server_key = "cf_panel_1"
    if plan.server_id:
        srv = await session.get(Server, plan.server_id)
        if srv:
            server_key = srv.panel_key

    traffic_bytes = int(plan.traffic_gb) * GB_BYTES if plan.traffic_gb > 0 else 0
    expire_at = datetime.now(timezone.utc) + timedelta(days=int(plan.days))
    username = f"qv_{user_id}_{secrets.token_hex(3)}"

    panel_user = await panel.create_user(
        username=username,
        traffic_bytes=traffic_bytes,
        expire_at=expire_at,
        server_key=server_key,
    )

    sub = Subscription(
        user_id=user_id,
        plan_id=plan.id,
        server_id=plan.server_id,
        name=custom_name or f"{plan.title}",
        panel_user_id=panel_user.panel_user_id,
        sub_link=panel_user.sub_link,
        configs=panel_user.configs,
        traffic_bytes=traffic_bytes,
        used_bytes=0,
        expire_at=expire_at,
        status="active",
        is_test=False,
    )
    session.add(sub)
    await session.flush()
    return sub


async def renew_subscription(
    session: AsyncSession,
    sub: Subscription,
    plan: Plan,
) -> Subscription:
    """Renew an active OR expired subscription cleanly."""
    now = datetime.now(timezone.utc)
    current_exp = sub.expire_at if sub.expire_at.tzinfo else sub.expire_at.replace(tzinfo=timezone.utc)
    base_time = current_exp if current_exp > now and sub.status == "active" else now
    new_expire = base_time + timedelta(days=int(plan.days))
    new_bytes = int(plan.traffic_gb) * GB_BYTES if plan.traffic_gb > 0 else 0

    panel = get_panel_adapter()
    panel_user = await panel.renew(
        panel_user_id=sub.panel_user_id,
        add_bytes=new_bytes,
        new_expire_at=new_expire,
        reset_usage=True,
    )

    sub.plan_id = plan.id
    sub.traffic_bytes = new_bytes
    sub.used_bytes = 0
    sub.expire_at = new_expire
    sub.status = "active"
    sub.is_test = False
    sub.sub_link = panel_user.sub_link
    if panel_user.configs:
        sub.configs = panel_user.configs
    sub.reminded_flags = {}
    await session.flush()
    return sub


async def add_extra_volume_to_subscription(
    session: AsyncSession,
    sub: Subscription,
    extra_gb: int,
) -> Subscription:
    add_bytes = int(extra_gb) * GB_BYTES
    panel = get_panel_adapter()
    await panel.add_traffic(sub.panel_user_id, add_bytes=add_bytes)
    if sub.traffic_bytes > 0:
        sub.traffic_bytes += add_bytes
    sub.reminded_flags = {k: v for k, v in (sub.reminded_flags or {}).items() if not k.startswith("vol_")}
    await session.flush()
    return sub


async def regenerate_subscription_link(
    session: AsyncSession,
    sub: Subscription,
    actor_id: int,
) -> Subscription:
    panel = get_panel_adapter()
    panel_user = await panel.regenerate_link(sub.panel_user_id)
    sub.sub_link = panel_user.sub_link
    if panel_user.configs:
        sub.configs = panel_user.configs
    await session.flush()
    await record_audit(
        session,
        action="subscription_link_regenerated",
        actor_id=actor_id,
        actor_role="user",
        target_type="subscription",
        target_id=sub.id,
    )
    return sub


async def rename_subscription(session: AsyncSession, sub: Subscription, new_name: str) -> Subscription:
    clean = new_name.strip()[:80]
    if not clean:
        raise ValueError("نام اشتراک نمی‌تواند خالی باشد.")
    sub.name = clean
    await session.flush()
    return sub


async def toggle_auto_renew(session: AsyncSession, sub: Subscription) -> Subscription:
    sub.auto_renew = not sub.auto_renew
    await session.flush()
    return sub


async def list_user_subscriptions(
    session: AsyncSession,
    user_id: int,
    status: str | None = None,
) -> list[Subscription]:
    stmt = select(Subscription).where(Subscription.user_id == user_id).order_by(desc(Subscription.id))
    if status:
        stmt = stmt.where(Subscription.status == status)
    res = await session.execute(stmt)
    return list(res.scalars().all())


async def get_user_subscription(session: AsyncSession, sub_id: int, user_id: int | None = None) -> Subscription | None:
    sub = await session.get(Subscription, sub_id)
    if sub is None:
        return None
    if user_id is not None and sub.user_id != user_id:
        return None
    return sub
