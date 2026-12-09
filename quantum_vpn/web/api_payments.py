"""Online payment gateway callback routes (Zarinpal, IDPay, and Mock Sandbox page)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from quantum_vpn.config import get_settings
from quantum_vpn.core.formatting import format_toman, safe_html
from quantum_vpn.services.orders import verify_gateway_callback
from quantum_vpn.web.auth import get_db

router = APIRouter(prefix="/payments", tags=["payments"])


def _receipt_html(title: str, subtitle: str, success: bool, details: str = "") -> str:
    bot_user = get_settings().bot_username.lstrip("@")
    accent = "#10b981" if success else "#ef4444"
    icon = "✅" if success else "❌"
    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{safe_html(title)} | Quantum VPN</title>
<style>
  body {{
    margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
    background: radial-gradient(circle at top, #111b36, #060913);
    color:#f8fafc; font-family: system-ui, -apple-system, Tahoma, sans-serif; padding: 20px;
  }}
  .card {{
    max-width:420px; width:100%; background: rgba(255,255,255,0.06);
    border: 1px solid rgba(255,255,255,0.14); border-radius: 24px;
    padding: 32px 24px; text-align:center; backdrop-filter: blur(18px);
    box-shadow: 0 24px 60px rgba(0,0,0,0.45);
  }}
  .icon {{ font-size: 52px; margin-bottom: 12px; }}
  h1 {{ margin: 0 0 8px; font-size: 22px; color: {accent}; }}
  p {{ margin: 0 0 18px; color: #cbd5e1; line-height: 1.7; font-size: 14px; }}
  .details {{
    background: rgba(0,0,0,0.28); border-radius: 14px; padding: 14px;
    margin-bottom: 22px; font-size: 13px; color: #e2e8f0;
  }}
  a.btn {{
    display:inline-block; padding: 12px 26px; border-radius: 14px;
    background: linear-gradient(135deg, #38bdf8, #8b5cf6);
    color:#fff; text-decoration:none; font-weight:700;
  }}
</style>
</head>
<body>
  <div class="card">
    <div class="icon">{icon}</div>
    <h1>{safe_html(title)}</h1>
    <p>{safe_html(subtitle)}</p>
    {f'<div class="details">{details}</div>' if details else ''}
    <a class="btn" href="https://t.me/{safe_html(bot_user)}">بازگشت به ربات کوانتوم</a>
  </div>
</body>
</html>"""


@router.get("/mock-pay/{authority}", response_class=HTMLResponse)
async def mock_pay_page(authority: str) -> HTMLResponse:
    """Interactive sandbox payment page when PAYMENT_GATEWAY=mock."""
    html = f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>درگاه آزمایشی کوانتوم وی‌پی‌ان</title>
<style>
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
    background:#070b16; color:#f8fafc; font-family:system-ui,Tahoma,sans-serif; padding:20px; }}
  .box {{ max-width:400px; width:100%; background:rgba(255,255,255,0.06); border:1px solid rgba(255,255,255,0.15);
    border-radius:22px; padding:28px; text-align:center; }}
  .btn {{ display:block; width:100%; box-sizing:border-box; padding:13px; border-radius:14px; text-decoration:none;
    color:#fff; font-weight:700; margin-top:12px; }}
  .ok {{ background:linear-gradient(135deg,#10b981,#059669); }}
  .no {{ background:linear-gradient(135deg,#ef4444,#b91c1c); }}
</style>
</head>
<body>
  <div class="box">
    <h2>🧪 درگاه پرداخت آزمایشی (Sandbox)</h2>
    <p>کد پیگیری: <code>{safe_html(authority)}</code></p>
    <a class="btn ok" href="/payments/callback/mock?Authority={safe_html(authority)}&Status=OK">✅ شبیه‌سازی پرداخت موفق</a>
    <a class="btn no" href="/payments/callback/mock?Authority={safe_html(authority)}&Status=NOK">❌ شبیه‌سازی لغو پرداخت</a>
  </div>
</body>
</html>"""
    return HTMLResponse(html)


@router.get("/callback/{gateway}", response_class=HTMLResponse)
async def payment_callback(
    gateway: str,
    Authority: str = Query(default=""),
    Status: str = Query(default="NOK"),
    id: str = Query(default=""),  # IDPay sends `id`
    session: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    auth_token = Authority or id
    if Status.upper() != "OK" or not auth_token:
        return HTMLResponse(
            _receipt_html(
                "پرداخت لغو شد",
                "تراکنش توسط کاربر لغو شد یا ناموفق بود. در صورت کسر وجه، ظرف ۷۲ ساعت به حساب شما برمی‌گردد.",
                success=False,
            )
        )
    try:
        res = await verify_gateway_callback(session, auth_token, gateway_name=gateway)
    except ValueError as exc:
        return HTMLResponse(
            _receipt_html("خطا در تایید پرداخت", str(exc), success=False),
            status_code=400,
        )

    details = (
        f"شماره سفارش: <b>#{res.order.id}</b><br/>"
        f"مبلغ: <b>{format_toman(int(res.payment.amount))}</b><br/>"
        f"کد رهگیری: <code>{safe_html(res.payment.ref_id or auth_token)}</code>"
    )
    return HTMLResponse(
        _receipt_html(
            "پرداخت با موفقیت انجام شد!",
            "سفارش شما با موفقیت فعال شد. به ربات تلگرام برگردید تا لینک اشتراک خود را مشاهده کنید.",
            success=True,
            details=details,
        )
    )
