"""Persian formatting utilities: Jalali dates, Persian digits, Toman currency, progress bars."""

from __future__ import annotations

from datetime import datetime, timezone
from html import escape as html_escape

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
ENGLISH_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

JALALI_MONTHS = (
    "",
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
)


def to_persian_digits(value: str | int | float) -> str:
    return str(value).translate(PERSIAN_DIGITS)


def to_english_digits(value: str) -> str:
    return value.translate(ENGLISH_DIGITS)


def format_toman(amount: int, persian_digits: bool = True) -> str:
    formatted = f"{int(amount):,}"
    if persian_digits:
        formatted = to_persian_digits(formatted)
    return f"{formatted} تومان"


def format_bytes(num_bytes: int, persian_digits: bool = True) -> str:
    if num_bytes < 0:
        num_bytes = 0
    gb = num_bytes / (1024**3)
    if gb >= 1:
        text = f"{gb:.2f}".rstrip("0").rstrip(".") + " گیگابایت"
    else:
        mb = num_bytes / (1024**2)
        text = f"{mb:.1f}".rstrip("0").rstrip(".") + " مگابایت"
    return to_persian_digits(text) if persian_digits else text


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Pure-Python Gregorian to Jalali (Solar Hijri) calendar converter."""
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        355666
        + (365 * gy)
        + ((gy2 + 3) // 4)
        - ((gy2 + 99) // 100)
        + ((gy2 + 399) // 400)
        + gd
        + g_d_m[gm - 1]
    )
    jy = -1595 + (33 * (days // 12053))
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + (days // 31)
        jd = 1 + (days % 31)
    else:
        jm = 7 + ((days - 186) // 30)
        jd = 1 + ((days - 186) % 30)
    return jy, jm, jd


def format_jalali(dt: datetime | None, include_time: bool = True, persian_digits: bool = True) -> str:
    if dt is None:
        return "نامشخص"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    # Iran Standard Time is UTC+3:30
    from datetime import timedelta

    iran_dt = dt.astimezone(timezone(timedelta(hours=3, minutes=30)))
    jy, jm, jd = gregorian_to_jalali(iran_dt.year, iran_dt.month, iran_dt.day)
    date_part = f"{jd} {JALALI_MONTHS[jm]} {jy}"
    if include_time:
        date_part += f" • {iran_dt.hour:02d}:{iran_dt.minute:02d}"
    return to_persian_digits(date_part) if persian_digits else date_part


def progress_bar(used: int, total: int, width: int = 10) -> str:
    if total <= 0:
        return "▱" * width
    ratio = max(0.0, min(1.0, used / total))
    filled = round(ratio * width)
    return "▰" * filled + "▱" * (width - filled)


def safe_html(text: str | None) -> str:
    return html_escape(str(text or ""), quote=True)


def mask_card(card_number: str) -> str:
    digits = "".join(ch for ch in to_english_digits(card_number) if ch.isdigit())
    if len(digits) == 16:
        return f"{digits[:4]}-{digits[4:8]}-{digits[8:12]}-{digits[12:]}"
    return card_number
