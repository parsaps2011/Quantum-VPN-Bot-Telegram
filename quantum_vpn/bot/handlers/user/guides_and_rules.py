"""Platform usage guides (Android/iOS/Windows/macOS/Linux), rules, and live Iranian operator status."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.bot.callbacks import GuideCB, MenuCB, OperatorCB
from quantum_vpn.bot.ui import edit_or_answer, safe_answer_cb, styled_btn
from quantum_vpn.core.emoji import em
from quantum_vpn.core.formatting import safe_html, to_persian_digits
from quantum_vpn.db.models import User
from quantum_vpn.services.plans import (
    get_operator_health_summary,
    list_servers,
    record_operator_report,
)
from quantum_vpn.services.settings import get_setting

router = Router(name="user_guides_rules")

GUIDES: dict[str, dict[str, str]] = {
    "android": {
        "title": "🤖 راهنمای اتصال اندروید (Android)",
        "apps": "Hiddify (پیشنهادی) • v2rayNG • NekoBox",
        "steps": (
            "۱. اپلیکیشن <b>Hiddify</b> یا <b>v2rayNG</b> را از Google Play یا GitHub نصب کنید.\n"
            "۲. از بخش «اشتراک‌های من» روی دکمه <b>کپی لینک اشتراک</b> بزنید.\n"
            "۳. در برنامه Hiddify روی علامت <code>+</code> زده و گزینه <b>افزودن از کلیپ‌بورد</b> را انتخاب کنید.\n"
            "۴. دکمه بزرگ اتصال را لمس کنید؛ در کمتر از ۲ ثانیه متصل می‌شوید!\n\n"
            "💡 نکته: هر زمان سرور جدید اضافه شد، فقط دکمه آپدیت اشتراک (🔄) را داخل برنامه بزنید."
        ),
    },
    "ios": {
        "title": "🍎 راهنمای اتصال آیفون و آیپد (iOS)",
        "apps": "Streisand (پیشنهادی) • V2Box • FoXray • Shadowrocket",
        "steps": (
            "۱. برنامه رایگان <b>Streisand</b> یا <b>V2Box</b> را از App Store دانلود کنید.\n"
            "۲. لینک اشتراک خود را از ربات یا مینی‌اپ کپی کنید.\n"
            "۳. در Streisand علامت <code>+</code> بالا را بزنید و <b>Import from Clipboard</b> را انتخاب کنید.\n"
            "۴. روی نام اشتراک کوانتوم زده و دکمه اتصال را روشن کنید (اجازه VPN را Allow بزنید)."
        ),
    },
    "windows": {
        "title": "🪟 راهنمای اتصال ویندوز (Windows)",
        "apps": "Hiddify Desktop (پیشنهادی) • v2rayN",
        "steps": (
            "۱. نسخه ویندوز <b>Hiddify</b> یا <b>v2rayN</b> را دانلود و اجرا کنید.\n"
            "۲. لینک اشتراک خود را کپی کرده و در برنامه گزینه <b>Add Profile → From Clipboard</b> را بزنید.\n"
            "۳. حالت <b>System Proxy</b> یا <b>TUN Mode</b> (برای بازی و تلگرام دسکتاپ) را فعال کنید و Connect بزنید."
        ),
    },
    "macos": {
        "title": "💻 راهنمای اتصال مک (macOS)",
        "apps": "Hiddify • V2Box • Sing-box",
        "steps": (
            "۱. برنامه <b>Hiddify</b> یا <b>V2Box</b> را نصب کنید.\n"
            "۲. لینک اشتراک را از کلیپ‌بورد وارد کرده و دکمه اتصال را بزنید."
        ),
    },
    "linux": {
        "title": "🐧 راهنمای اتصال لینوکس (Linux)",
        "apps": "Hiddify AppImage • Nekoray • sing-box CLI",
        "steps": (
            "۱. فایل AppImage برنامه <b>Hiddify</b> را اجرا کنید یا از <b>Nekoray</b> استفاده نمایید.\n"
            "۲. لینک اشتراک را در بخش Subscription وارد کرده و آپدیت بگیرید."
        ),
    },
}


@router.callback_query(MenuCB.filter(F.target == "guides"))
async def cb_guides_menu(cb: CallbackQuery) -> None:
    await safe_answer_cb(cb)
    text = (
        f"{em('ic_guide')} <b>راهنمای جامع اتصال کوانتوم وی‌پی‌ان</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"سیستم‌عامل دستگاه خود را انتخاب کنید تا آموزش گام‌به‌گام و اپلیکیشن‌های پیشنهادی نمایش داده شود:"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("🤖 اندروید", callback_data=GuideCB(os_name="android").pack(), style="success", emoji_key="os_android"),
                styled_btn("🍎 آیفون (iOS)", callback_data=GuideCB(os_name="ios").pack(), style="primary", emoji_key="os_ios"),
            ],
            [
                styled_btn("🪟 ویندوز", callback_data=GuideCB(os_name="windows").pack(), emoji_key="os_windows"),
                styled_btn("💻 مک (macOS)", callback_data=GuideCB(os_name="macos").pack(), emoji_key="os_macos"),
            ],
            [
                styled_btn("🐧 لینوکس", callback_data=GuideCB(os_name="linux").pack(), emoji_key="os_linux"),
            ],
            [styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack(), emoji_key="ic_back")],
        ]
    )
    await edit_or_answer(cb, text, reply_markup=kb)


@router.callback_query(GuideCB.filter())
async def cb_guide_detail(cb: CallbackQuery, callback_data: GuideCB) -> None:
    await safe_answer_cb(cb)
    g = GUIDES.get(callback_data.os_name, GUIDES["android"])
    text = (
        f"<b>{g['title']}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📱 <b>برنامه‌های پیشنهادی:</b> {g['apps']}\n\n"
        f"<blockquote expandable>{g['steps']}</blockquote>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("🔙 انتخاب سیستم‌عامل دیگر", callback_data=MenuCB(target="guides").pack())],
            [styled_btn("🏠 منوی اصلی", callback_data=MenuCB(target="main").pack())],
        ]
    )
    await edit_or_answer(cb, text, reply_markup=kb)


@router.callback_query(MenuCB.filter(F.target == "rules"))
async def cb_rules_view(cb: CallbackQuery, session: AsyncSession) -> None:
    await safe_answer_cb(cb)
    rules_text = await get_setting(session, "rules_text", "")
    text = (
        f"{em('ic_rules')} <b>قوانین، حریم خصوصی و سیاست‌های کوانتوم وی‌پی‌ان</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"<blockquote expandable>{safe_html(rules_text)}</blockquote>\n\n"
        f"🔒 <b>تعهد حریم خصوصی:</b> ما هیچ‌گونه لاگ از ترافیک یا وب‌سایت‌های بازدیدشده کاربران ذخیره نمی‌کنیم."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("📡 مشاهده وضعیت زنده سرورها و اپراتورها", callback_data=MenuCB(target="status").pack(), style="primary")],
            [styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack(), emoji_key="ic_back")],
        ]
    )
    await edit_or_answer(cb, text, reply_markup=kb)


@router.callback_query(MenuCB.filter(F.target == "status"))
async def cb_status_page(cb: CallbackQuery, session: AsyncSession) -> None:
    await safe_answer_cb(cb)
    servers = await list_servers(session, active_only=True)
    ops = await get_operator_health_summary(session)

    srv_lines = [
        f"• {s.flag} <b>{safe_html(s.name)}</b> — پینگ <code>{to_persian_digits(s.latency_ms)}ms</code> 🟢"
        for s in servers
    ]
    op_lines = [
        f"• {em(o['emoji_key'])} <b>{o['label']}</b>: {o['status_label']} ({to_persian_digits(o['score'])}٪)"
        for o in ops
    ]
    text = (
        "📡 <b>وضعیت زنده سرورها و اپراتورهای ایران</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>سرورهای فعال:</b>\n" + "\n".join(srv_lines) + "\n\n"
        "<b>کیفیت اتصال روی اپراتورها (۲۴ ساعت اخیر):</b>\n" + "\n".join(op_lines) + "\n\n"
        "👇 با گزارش کیفیت فعلی اینترنتتان به هوشمندتر شدن سیستم کمک کنید:"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("🟡 ایرانسل عالیه", callback_data=OperatorCB(action="report", operator="irancell", status="good").pack(), style="success"),
                styled_btn("🔵 همراه اول عالیه", callback_data=OperatorCB(action="report", operator="mci", status="good").pack(), style="success"),
            ],
            [
                styled_btn("🟡 کندی ایرانسل", callback_data=OperatorCB(action="report", operator="irancell", status="slow").pack(), style="danger"),
                styled_btn("🔵 کندی همراه اول", callback_data=OperatorCB(action="report", operator="mci", status="slow").pack(), style="danger"),
            ],
            [styled_btn("🔙 منوی اصلی", callback_data=MenuCB(target="main").pack(), emoji_key="ic_back")],
        ]
    )
    await edit_or_answer(cb, text, reply_markup=kb)


@router.callback_query(OperatorCB.filter(F.action == "report"))
async def cb_report_operator(
    cb: CallbackQuery,
    callback_data: OperatorCB,
    session: AsyncSession,
    db_user: User,
) -> None:
    await record_operator_report(session, db_user.id, callback_data.operator, callback_data.status)
    await safe_answer_cb(cb, "ممنون! گزارش کیفیت شما ثبت شد و وضعیت زنده به‌روزرسانی گردید ✅", show_alert=True)
    await cb_status_page(cb, session)
