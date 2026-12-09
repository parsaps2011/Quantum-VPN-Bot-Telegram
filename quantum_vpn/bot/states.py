"""FSM states for multi-step user and admin conversations."""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class BuyStates(StatesGroup):
    waiting_discount_code = State()
    waiting_card_receipt = State()


class SubStates(StatesGroup):
    waiting_new_name = State()


class WalletStates(StatesGroup):
    waiting_custom_topup = State()
    waiting_gift_code = State()


class TicketStates(StatesGroup):
    waiting_subject = State()
    waiting_body = State()
    waiting_reply = State()


class AdminStates(StatesGroup):
    waiting_reject_reason = State()
    waiting_plan_create = State()
    waiting_plan_price = State()
    waiting_discount_create = State()
    waiting_user_search = State()
    waiting_user_balance = State()
    waiting_user_dm = State()
    waiting_broadcast_text = State()
    waiting_broadcast_ids = State()
    waiting_ticket_reply = State()
    waiting_card_create = State()
    waiting_gift_create = State()
