"""Plans, servers, and Iranian operator-aware recommendation service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.core.network_mode import get_current_mode
from quantum_vpn.db.models import OperatorReport, Plan, Server

OPERATORS: dict[str, dict[str, str]] = {
    "irancell": {"label": "ایرانسل (MTN Irancell)", "emoji_key": "op_irancell", "tip": "پروتکل VLESS-Reality و WS+TLS با کمترین پینگ"},
    "mci": {"label": "همراه اول (MCI)", "emoji_key": "op_mci", "tip": "پروتکل VLESS-WS+TLS و سرور هلند با پایداری عالی"},
    "rightel": {"label": "رایتل (Rightel)", "emoji_key": "op_rightel", "tip": "پروتکل Trojan-gRPC و سرور آلمان"},
    "adsl": {"label": "مخابرات / شاتل / فیبر نوری", "emoji_key": "op_adsl", "tip": "هر دو سرور آلمان و هلند با حداکثر سرعت"},
}


async def list_plans(
    session: AsyncSession,
    active_only: bool = True,
    mode: str | None = None,
    operator: str | None = None,
) -> list[Plan]:
    target_mode = mode or get_current_mode().value
    stmt = select(Plan).where(Plan.is_test.is_(False), Plan.mode == target_mode).order_by(Plan.sort_order, Plan.price)
    if active_only:
        stmt = stmt.where(Plan.is_active.is_(True))
    res = await session.execute(stmt)
    plans = list(res.scalars().all())
    if operator:
        filtered = [p for p in plans if not p.operator_tags or operator in p.operator_tags]
        if filtered:
            return filtered
    return plans


async def get_plan(session: AsyncSession, plan_id: int) -> Plan | None:
    return await session.get(Plan, plan_id)


async def create_plan(
    session: AsyncSession,
    title: str,
    traffic_gb: int,
    days: int,
    price: int,
    max_devices: int = 2,
    description: str = "",
    server_id: int | None = None,
    operator_tags: list[str] | None = None,
    is_featured: bool = False,
    mode: str = "normal",
) -> Plan:
    plan = Plan(
        title=title.strip(),
        description=description.strip(),
        traffic_gb=traffic_gb,
        days=days,
        max_devices=max_devices,
        price=price,
        server_id=server_id,
        operator_tags=operator_tags or ["irancell", "mci", "rightel", "adsl"],
        is_active=True,
        is_featured=is_featured,
        mode=mode,
    )
    session.add(plan)
    await session.flush()
    return plan


async def update_plan(session: AsyncSession, plan_id: int, **fields: Any) -> Plan | None:
    plan = await session.get(Plan, plan_id)
    if plan is None:
        return None
    allowed = {"title", "description", "traffic_gb", "days", "max_devices", "price", "is_active", "is_featured", "sort_order", "server_id", "operator_tags"}
    for k, v in fields.items():
        if k in allowed and v is not None:
            setattr(plan, k, v)
    await session.flush()
    return plan


async def list_servers(session: AsyncSession, active_only: bool = True) -> list[Server]:
    stmt = select(Server).order_by(Server.id)
    if active_only:
        stmt = stmt.where(Server.is_active.is_(True))
    res = await session.execute(stmt)
    return list(res.scalars().all())


async def record_operator_report(
    session: AsyncSession,
    user_id: int,
    operator: str,
    status: str,
    server_id: int | None = None,
) -> OperatorReport:
    if status not in ("good", "slow", "down"):
        raise ValueError("Invalid status")
    report = OperatorReport(
        user_id=user_id,
        operator=operator,
        server_id=server_id,
        status=status,
    )
    session.add(report)
    await session.flush()
    return report


async def get_operator_health_summary(session: AsyncSession) -> list[dict[str, Any]]:
    """Aggregate last 24h user reports + baseline server scores per Iranian operator."""
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    res = await session.execute(
        select(OperatorReport.operator, OperatorReport.status, func.count(OperatorReport.id))
        .where(OperatorReport.created_at >= since)
        .group_by(OperatorReport.operator, OperatorReport.status)
    )
    counts: dict[str, dict[str, int]] = {}
    for op, st, cnt in res.all():
        counts.setdefault(op, {"good": 0, "slow": 0, "down": 0})[st] = int(cnt)

    summary = []
    for op_key, meta in OPERATORS.items():
        c = counts.get(op_key, {"good": 0, "slow": 0, "down": 0})
        total = c["good"] + c["slow"] + c["down"]
        if total == 0:
            score = 97
            status_label = "عالی"
        else:
            score = int(((c["good"] * 100) + (c["slow"] * 55)) / total)
            status_label = "عالی" if score >= 80 else ("متوسط" if score >= 50 else "ناپایدار")
        summary.append(
            {
                "operator": op_key,
                "label": meta["label"],
                "emoji_key": meta["emoji_key"],
                "tip": meta["tip"],
                "score": score,
                "status_label": status_label,
                "reports_24h": total,
            }
        )
    return summary
