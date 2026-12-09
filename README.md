# ⚛️ Quantum VPN — Telegram Bot & 3D Mini App

<div dir="rtl">

## معرفی (فارسی)

**کوانتوم وی‌پی‌ان (Quantum VPN)** یک ربات فروش VPN مدرن و پریمیوم به زبان فارسی (با ساختار آماده چندزبانه) همراه با **مینی‌اپ سه‌بعدی (Telegram Mini App)**، پنل مدیریت کامل (در ربات و وب) و معماری آماده برای دو حالت **اینترنت عادی** و **محدودیت شدید (Blackout)** است.

### ویژگی‌های شاخص
- **ظاهر مدرن با جدیدترین قابلیت‌های Telegram Bot API 9.4+**:
  - دکمه‌های رنگی (`primary` / `success` / `danger`) و پشتیبانی از آیکون ایموجی پریمیوم (`icon_custom_emoji_id` و `<tg-emoji>`) با فایل پیکربندی [`config/emoji.yaml`](config/emoji.yaml)
  - دکمه کپی یک‌کلیکی (`CopyTextButton`) برای لینک اشتراک، شماره کارت و لینک دعوت
  - افکت پیام جشن (`message_effect_id` 🎉) هنگام خرید موفق و دریافت اکانت تست
  - باکس‌های بازشونده (`<blockquote expandable>`) برای قوانین و راهنماها
- **مینی‌اپ سه‌بعدی (3D Glassmorphism Mini App)**:
  - هسته کوانتومی سه‌بعدی تعاملی بدون نیاز به CDN خارجی (لود آنی در ایران)
  - کارت‌های شیشه‌ای (Glassmorphism) راست‌به‌چپ با گیج مصرف حلقه‌ای، QR Code آنی، فروشگاه، کیف پول، زیرمجموعه‌گیری، تیکت و داشبورد مدیریت ادمین
  - احراز هویت امن `initData` با HMAC-SHA256
- **پرداخت‌ها (دقیقاً مطابق نیاز)**:
  - **کارت‌به‌کارت دستی**: نمایش کارت با دکمه کپی، آپلود عکس فیش، تشخیص فیش تکراری با هش تصویر، صف تایید/رد ادمین با دکمه‌های رنگی و قفل اتمی ضد دوباره‌تایید
  - **درگاه پرداخت آنلاین (دارای حالت تست/سندباکس)**: پشتیبانی از زرین‌پال (Zarinpal v4)، آیدی‌پی (IDPay v1.1) و درگاه آزمایشی داخلی (`mock`)
  - پرداخت از **کیف پول** و **پرداخت ترکیبی (کیف پول + کارت/درگاه)**
- **امکانات کامل مشتریان**:
  - اکانت تست رایگان (اتمی، یک‌بار برای هر کاربر) همراه با QR و کپی آنی
  - مشاور هوشمند اپراتورهای ایران (ایرانسل، همراه اول، رایتل، وای‌فای) + صفحه وضعیت زنده اپراتورها با گزارش کاربران
  - مدیریت اشتراک‌های **فعال و منقضی‌شده**، تمدید اشتراک منقضی، خرید حجم اضافه، تغییر لینک (Revoke)، تغییر نام، تمدید خودکار و پیش‌بینی هوشمند زمان اتمام حجم
  - سیستم وفاداری (برنزی / نقره‌ای / طلایی / کوانتوم) با تخفیف خودکار و کش‌بک خرید
  - سیستم زیرمجموعه‌گیری با پورسانت خودکار و جدول برترین‌ها
  - کارت هدیه، کد تخفیف پیشرفته (درصدی/مبلغی، سقف تعداد کاربر، سقف هر کاربر، زمان انقضا، پایان دستی)، راهنمای ۵ سیستم‌عامل و سیستم تیکت پشتیبانی
- **پنل مدیریت و لاگینگ کامل**:
  - داشبورد آمار (کاربران، اشتراک‌ها، فروش روز/ماه/کل، نرخ تبدیل تست به خرید)
  - مدیریت پلن‌ها و قیمت‌ها، کدهای تخفیف، کاربران (جستجو، مسدودسازی، تغییر موجودی)، کارت‌های بانکی، کارت هدیه، تیکت‌ها و تنظیمات زنده
  - ارسال پیام همگانی و **هدفمند بر اساس سگمنت** (همه، فعال‌ها، منقضی‌ها، بدون خرید، فقط تست، مشتریان ویژه، آیدی‌های مشخص)
  - لاگ جامع در دیتابیس (`audit_logs`)، فایل چرخشی (`logs/quantum_vpn.log`) و کانال لاگ تلگرام (`LOG_CHANNEL_ID`)
- **معماری آماده اتصال به ۲ پنل Cloudflare Pages**:
  - در حال حاضر از آداپتور آزمایشی [`MockVPNPanelAdapter`](quantum_vpn/panels/mock.py) برای تست کامل استفاده می‌شود و اسکلت [`CloudflarePagesPanelAdapter`](quantum_vpn/panels/cloudflare_stub.py) آماده اتصال در مرحله نهایی است.

</div>

---

## Quick Start (English)

### 1. Setup
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env and set BOT_TOKEN and ADMIN_IDS
```

### 2. Run Bot + 3D Mini App Together
```bash
python run_all.py
```
Or run separately:
```bash
bash scripts/run_bot.sh
bash scripts/run_webapp.sh
```

### 3. Run Tests
```bash
pytest -v
```

### 4. What to Provide Before Production Launch
1. **Bot Token** (`BOT_TOKEN`) from `@BotFather` & **Admin Telegram IDs** (`ADMIN_IDS`)
2. **Custom Premium Emoji Pack Links** (e.g., `t.me/addemoji/...` for Irancell, MCI, Rightel, UI icons) → mapped in `config/emoji.yaml`
3. **Bank Card Details** (`DEFAULT_CARDS_JSON` or via Admin Panel) & **Online Gateway Merchant ID** (`ZARINPAL_MERCHANT_ID` or `IDPAY_API_KEY`)
4. **Two Cloudflare Pages Panel URLs, code, and credentials** → wired into `quantum_vpn/panels/cloudflare_stub.py`
