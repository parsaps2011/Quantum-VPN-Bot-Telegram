"""Strongly typed CallbackData factories for all user and admin bot actions."""

from __future__ import annotations

from aiogram.filters.callback_data import CallbackData


class MenuCB(CallbackData, prefix="menu"):
    target: str  # main, buy, subs, test, wallet, referral, guides, rules, support, status, admin, accept_rules, check_join


class OperatorCB(CallbackData, prefix="op"):
    action: str  # advisor, select, report
    operator: str  # irancell, mci, rightel, adsl, all
    status: str = ""  # good, slow, down (for report)


class PlanCB(CallbackData, prefix="plan"):
    action: str  # view, buy, apply_discount, pay_wallet, pay_card, pay_gateway, mock_complete
    plan_id: int = 0
    order_id: int = 0
    sub_id: int = 0
    use_wallet: int = 0


class SubCB(CallbackData, prefix="sub"):
    action: str  # list, detail, qr, renew, renew_plan, extra_vol, extra_vol_buy, regen, rename, autorenew
    sub_id: int = 0
    extra: str = ""  # filter (active/expired) or plan_id or gb


class WalletCB(CallbackData, prefix="wal"):
    action: str  # home, topup, topup_amt, history, orders, gift_redeem
    amount: int = 0


class GuideCB(CallbackData, prefix="guide"):
    os_name: str  # android, ios, windows, macos, linux


class TicketCB(CallbackData, prefix="tkt"):
    action: str  # list, new, cat, view, reply, close, rate
    ticket_id: int = 0
    extra: str = ""


class AdminCB(CallbackData, prefix="adm"):
    section: str  # home, payments, pay_ok, pay_no, plans, plan_toggle, plan_new, plan_price, discounts, disc_new, disc_end, users, user_view, user_ban, user_bal, broadcast, bc_seg, tickets, tkt_view, tkt_reply, settings, set_toggle, cards, card_new, card_toggle, logs, gift_new
    target_id: int = 0
    extra: str = ""
