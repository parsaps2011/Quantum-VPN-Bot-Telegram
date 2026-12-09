"""Runtime settings, bank cards CRUD, and initial database seeding."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.config import get_settings
from quantum_vpn.db.models import BankCard, Plan, Server, Setting

DEFAULT_SETTINGS: dict[str, Any] = {
    "sales_enabled": True,
    "test_enabled": True,
    "maintenance_mode": False,
    "test_traffic_gb": 1,
    "test_hours": 24,
    "referral_percent": 15,
    "referral_signup_bonus": 0,
    "cashback_percent": 3,
    "extra_gb_price": 4500,  # Toman per extra GB
    "card_payment_enabled": True,
    "gateway_payment_enabled": True,
    "forced_join_channel": "",
    "rules_text": (
        "۱. مسئولیت استفاده قانونی از سرویس بر عهده کاربر است.\n"
        "۲. اشتراک‌گذاری هم‌زمان بیش از تعداد دستگاه مجاز باعث محدودیت موقت اتصال می‌شود.\n"
        "۳. سرویس‌های تست صرفاً جهت ارزیابی کیفیت بوده و برای هر حساب تلگرام یک‌بار ارائه می‌شوند.\n"
        "۴. پس از تایید فیش کارت‌به‌کارت توسط ادمین، اشتراک به‌صورت خودکار و آنی فعال می‌گردد.\n"
        "۵. پشتیبانی فنی کوانتوم وی‌پی‌ان همه‌روزه پاسخ‌گوی تیکت‌های شماست."
    ),
    "welcome_banner": "",
}


async def get_setting(session: AsyncSession, key: str, default: Any = None) -> Any:
    row = await session.get(Setting, key)
    if row is not None:
        return row.value
    if key in DEFAULT_SETTINGS:
        return DEFAULT_SETTINGS[key]
    return default


async def set_setting(session: AsyncSession, key: str, value: Any) -> Setting:
    row = await session.get(Setting, key)
    if row is None:
        row = Setting(key=key, value=value)
        session.add(row)
    else:
        row.value = value
    await session.flush()
    return row


async def get_all_settings(session: AsyncSession) -> dict[str, Any]:
    res = await session.execute(select(Setting))
    merged = dict(DEFAULT_SETTINGS)
    for row in res.scalars().all():
        merged[row.key] = row.value
    return merged


async def list_bank_cards(session: AsyncSession, active_only: bool = True) -> list[BankCard]:
    stmt = select(BankCard).order_by(BankCard.sort_order, BankCard.id)
    if active_only:
        stmt = stmt.where(BankCard.is_active.is_(True))
    res = await session.execute(stmt)
    return list(res.scalars().all())


async def add_bank_card(
    session: AsyncSession,
    card_number: str,
    holder_name: str,
    bank_name: str = "",
) -> BankCard:
    card = BankCard(
        card_number=card_number.strip(),
        holder_name=holder_name.strip(),
        bank_name=bank_name.strip(),
        is_active=True,
    )
    session.add(card)
    await session.flush()
    return card


async def toggle_bank_card(session: AsyncSession, card_id: int) -> BankCard | None:
    card = await session.get(BankCard, card_id)
    if card is None:
        return None
    card.is_active = not card.is_active
    await session.flush()
    return card


async def seed_initial_data(session: AsyncSession) -> None:
    """Idempotently seed default servers, plans, settings, and bank cards on first boot."""
    cfg = get_settings()

    # Seed settings
    for k, v in DEFAULT_SETTINGS.items():
        if k == "forced_join_channel" and cfg.forced_join_channel:
            v = cfg.forced_join_channel
        if await session.get(Setting, k) is None:
            session.add(Setting(key=k, value=v))

    # Seed bank cards if none exist
    existing_cards = (await session.execute(select(BankCard).limit(1))).scalars().first()
    if existing_cards is None:
        for idx, c in enumerate(cfg.default_cards):
            session.add(
                BankCard(
                    card_number=c.get("card_number", "6037-9975-0000-0000"),
                    holder_name=c.get("holder_name", "کوانتوم وی‌پی‌ان"),
                    bank_name=c.get("bank_name", "بانک ملی"),
                    is_active=True,
                    sort_order=idx,
                )
            )

    # Seed servers if none exist
    existing_server = (await session.execute(select(Server).limit(1))).scalars().first()
    if existing_server is None:
        s1 = Server(
            name="آلمان • فرانکفورت (پنل ۱)",
            panel_key="cf_panel_1",
            location="Germany",
            flag="🇩🇪",
            operator_scores={"irancell": 98, "mci": 95, "rightel": 92, "adsl": 97},
            latency_ms=54,
            is_active=True,
            capacity=500,
            mode="normal",
        )
        s2 = Server(
            name="هلند • آمستردام (پنل ۲)",
            panel_key="cf_panel_2",
            location="Netherlands",
            flag="🇳🇱",
            operator_scores={"irancell": 94, "mci": 98, "rightel": 95, "adsl": 96},
            latency_ms=61,
            is_active=True,
            capacity=500,
            mode="normal",
        )
        session.add_all([s1, s2])
        await session.flush()

        # Seed default plans
        default_plans = [
            Plan(
                title="پکیج استارتر • ۳۰ گیگابایت",
                description="مناسب استفاده روزمره، وب‌گردی و شبکه‌های اجتماعی با سرعت کوانتومی",
                traffic_gb=30,
                days=30,
                max_devices=2,
                price=119_000,
                server_id=s1.id,
                operator_tags=["irancell", "mci", "rightel", "adsl"],
                is_active=True,
                is_featured=False,
                sort_order=1,
                mode="normal",
            ),
            Plan(
                title="پکیج پرو • ۶۰ گیگابایت",
                description="محبوب‌ترین انتخاب کاربران؛ ایده‌آل برای استریم، یوتیوب و کار حرفه‌ای",
                traffic_gb=60,
                days=30,
                max_devices=3,
                price=199_000,
                server_id=s1.id,
                operator_tags=["irancell", "mci", "rightel", "adsl"],
                is_active=True,
                is_featured=True,
                sort_order=2,
                mode="normal",
            ),
            Plan(
                title="پکیج کوانتوم پلاس • ۱۲۰ گیگابایت",
                description="حجم بالا با پینگ گیمینگ و پشتیبانی از ۴ دستگاه هم‌زمان",
                traffic_gb=120,
                days=30,
                max_devices=4,
                price=349_000,
                server_id=s2.id,
                operator_tags=["mci", "irancell", "adsl"],
                is_active=True,
                is_featured=True,
                sort_order=3,
                mode="normal",
            ),
            Plan(
                title="پکیج سه‌ماهه اقتصادی • ۱۵۰ گیگابایت",
                description="۹۰ روز بدون دغدغه با صرفه‌جویی ویژه برای همراه اول و ایرانسل",
                traffic_gb=150,
                days=90,
                max_devices=3,
                price=499_000,
                server_id=s2.id,
                operator_tags=["mci", "irancell", "rightel", "adsl"],
                is_active=True,
                is_featured=False,
                sort_order=4,
                mode="normal",
            ),
            Plan(
                title="پکیج نامحدود حرفه‌ای • ۱ ماهه",
                description="ترافیک بدون محدودیت منصفانه برای مصرف‌کنندگان سنگین و تیم‌ها",
                traffic_gb=0,
                days=30,
                max_devices=4,
                price=449_000,
                server_id=s1.id,
                operator_tags=["irancell", "adsl"],
                is_active=True,
                is_featured=False,
                sort_order=5,
                mode="normal",
            ),
        ]
        session.add_all(default_plans)
    await session.flush()
