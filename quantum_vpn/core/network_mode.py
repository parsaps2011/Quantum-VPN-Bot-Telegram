"""NetworkMode strategy abstraction: normal international internet now, blackout mode ready for later."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from quantum_vpn.config import get_settings


class NetworkMode(str, Enum):
    NORMAL = "normal"
    BLACKOUT = "blackout"


@dataclass(frozen=True)
class ModeProfile:
    mode: NetworkMode
    badge_fa: str
    badge_en: str
    banner_fa: str
    recommended_protocols: tuple[str, ...]
    allow_standard_plans: bool
    allow_blackout_plans: bool


MODE_PROFILES: dict[NetworkMode, ModeProfile] = {
    NetworkMode.NORMAL: ModeProfile(
        mode=NetworkMode.NORMAL,
        badge_fa="🌐 حالت عادی (اینترنت بین‌الملل)",
        badge_en="🌐 Normal Mode (International)",
        banner_fa="سرورهای پرسرعت بین‌الملل کوانتوم با پینگ پایین و پایداری کامل فعال هستند.",
        recommended_protocols=("VLESS-Reality", "VLESS-WS-TLS", "Trojan-gRPC"),
        allow_standard_plans=True,
        allow_blackout_plans=False,
    ),
    NetworkMode.BLACKOUT: ModeProfile(
        mode=NetworkMode.BLACKOUT,
        badge_fa="🛡️ حالت اضطراری (محدودیت شدید اینترنت)",
        badge_en="🛡️ Blackout Mode (Restricted Network)",
        banner_fa="حالت عبور از محدودیت شدید فعال است؛ از تانل‌های اختصاصی و سرورهای پشتیبان استفاده کنید.",
        recommended_protocols=("Tunnel-Relay", "VLESS-CDN", "Fallback-DNS"),
        allow_standard_plans=False,
        allow_blackout_plans=True,
    ),
}


def get_current_mode(override: str | None = None) -> NetworkMode:
    raw = (override or get_settings().network_mode or "normal").strip().lower()
    try:
        return NetworkMode(raw)
    except ValueError:
        return NetworkMode.NORMAL


def get_mode_profile(override: str | None = None) -> ModeProfile:
    return MODE_PROFILES[get_current_mode(override)]
