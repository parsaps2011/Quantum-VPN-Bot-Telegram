"""Simulated Telegram Bot flow & adversarial edge-case tests using aiogram 3.34 Dispatcher."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage, SendPhoto
from aiogram.types import CallbackQuery, Chat, Message, Update
from aiogram.types import User as TgUser

from quantum_vpn.bot.callbacks import AdminCB, MenuCB
from quantum_vpn.bot.main import build_dispatcher
from quantum_vpn.scheduler.jobs import (
    check_subscriptions_and_reminders,
    cleanup_stale_gateway_payments,
)
from quantum_vpn.services.subscriptions import (
    create_test_subscription,
    list_user_subscriptions,
)
from quantum_vpn.services.users import set_ban_status, upsert_user


class MockTelegramSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list = []

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, (SendMessage, SendPhoto, EditMessageText)):
            return Message(
                message_id=len(self.calls),
                date=datetime.now(timezone.utc),
                chat=Chat(id=getattr(method, "chat_id", 1), type="private"),
                text=getattr(method, "text", None) or getattr(method, "caption", None) or "",
            )
        return True

    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        yield b""

    async def close(self) -> None:
        return None


def _make_mock_bot() -> Bot:
    session = MockTelegramSession()
    bot = Bot(token="123456789:TEST_BOT_TOKEN_FOR_UNIT_TESTS", session=session)
    bot._recorded_calls = session.calls  # type: ignore[attr-defined]
    return bot


def _msg_update(user_id: int, text: str, update_id: int = 1, first_name: str = "Ali") -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=update_id,
            date=datetime.now(timezone.utc),
            chat=Chat(id=user_id, type="private"),
            from_user=TgUser(id=user_id, is_bot=False, first_name=first_name),
            text=text,
        ),
    )


def _cb_update(user_id: int, data: str, update_id: int = 2, first_name: str = "Ali") -> Update:
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=f"cb_{update_id}",
            from_user=TgUser(id=user_id, is_bot=False, first_name=first_name),
            chat_instance="inst",
            data=data,
            message=Message(
                message_id=10,
                date=datetime.now(timezone.utc),
                chat=Chat(id=user_id, type="private"),
                text="prev",
            ),
        ),
    )


@pytest.mark.asyncio
async def test_bot_start_rules_test_account_and_stale_callback(db_session):
    dp = build_dispatcher(throttle_interval=0.0)
    bot = _make_mock_bot()

    # 1. /start triggers rules gate for new user
    await dp.feed_update(bot, _msg_update(7001, "/start", update_id=1))
    assert any(isinstance(c, SendMessage) and "قوانین" in (c.text or "") for c in bot._recorded_calls)

    # 2. Accept rules -> shows main menu
    bot._recorded_calls.clear()
    await dp.feed_update(bot, _cb_update(7001, MenuCB(target="accept_rules").pack(), update_id=2))
    assert any(isinstance(c, (EditMessageText, SendMessage)) and "کوانتوم" in (c.text or "") for c in bot._recorded_calls)

    # 3. Claim free test account -> sends message + QR photo
    bot._recorded_calls.clear()
    await dp.feed_update(bot, _cb_update(7001, MenuCB(target="test").pack(), update_id=3))
    assert any(isinstance(c, SendMessage) and "تست" in (c.text or "") for c in bot._recorded_calls)
    assert any(isinstance(c, SendPhoto) for c in bot._recorded_calls)

    # 4. Stale/unknown callback handled gracefully without crashing
    bot._recorded_calls.clear()
    await dp.feed_update(bot, _cb_update(7001, "unknown:legacy:button", update_id=4))
    assert any(isinstance(c, AnswerCallbackQuery) and c.show_alert for c in bot._recorded_calls)

    # 5. Non-admin forging admin callback gets stale/blocked response (never sees admin panel)
    bot._recorded_calls.clear()
    await dp.feed_update(bot, _cb_update(7001, AdminCB(section="home").pack(), update_id=5))
    assert not any(isinstance(c, (EditMessageText, SendMessage)) and "پنل مدیریت" in (c.text or "") for c in bot._recorded_calls)


@pytest.mark.asyncio
async def test_bot_banned_user_and_admin_panel(db_session):
    dp = build_dispatcher(throttle_interval=0.0)
    bot = _make_mock_bot()

    # Admin opens /admin
    await dp.feed_update(bot, _msg_update(900001, "/admin", update_id=10, first_name="Owner"))
    assert any(isinstance(c, SendMessage) and "پنل مدیریت" in (c.text or "") for c in bot._recorded_calls)

    # Banned user is blocked on /start
    await upsert_user(db_session, tg_id=7002, first_name="Banned")
    await set_ban_status(db_session, 7002, banned=True, reason="spam")
    await db_session.commit()

    bot._recorded_calls.clear()
    await dp.feed_update(bot, _msg_update(7002, "/start", update_id=11, first_name="Banned"))
    assert any(isinstance(c, SendMessage) and "محدود" in (c.text or "") for c in bot._recorded_calls)


@pytest.mark.asyncio
async def test_scheduler_marks_expired_subscriptions(db_session):
    await upsert_user(db_session, tg_id=8001, first_name="ExpUser")
    sub, _ = await create_test_subscription(db_session, 8001)
    assert sub is not None
    sub.expire_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db_session.commit()

    bot = _make_mock_bot()
    res = await check_subscriptions_and_reminders(bot=bot)
    assert res["expired_marked"] == 1
    assert res["reminders_sent"] == 1

    # Verify DB status updated
    db_session.expire_all()
    subs = await list_user_subscriptions(db_session, 8001, status="expired")
    assert len(subs) == 1

    # Cleanup stale gateway payments runs cleanly
    cleaned = await cleanup_stale_gateway_payments()
    assert cleaned >= 0
