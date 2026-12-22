"""Application configuration loaded from environment variables / .env."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram Bot
    bot_token: str = Field(default="000000:TEST_TOKEN", alias="BOT_TOKEN")
    bot_username: str = Field(default="QuantumVPNBot", alias="BOT_USERNAME")
    admin_ids_raw: str = Field(default="", alias="ADMIN_IDS")
    log_channel_id: int | None = Field(default=None, alias="LOG_CHANNEL_ID")
    forced_join_channel: str = Field(default="", alias="FORCED_JOIN_CHANNEL")

    # Web / Mini App
    webapp_host: str = Field(default="0.0.0.0", alias="WEBAPP_HOST")
    webapp_port: int = Field(default=8000, alias="WEBAPP_PORT")
    webapp_url: str = Field(default="", alias="WEBAPP_URL")
    public_base_url: str = Field(default="", alias="PUBLIC_BASE_URL")
    allow_dev_webapp_auth: bool = Field(default=False, alias="ALLOW_DEV_WEBAPP_AUTH")
    dev_webapp_user_id: int = Field(default=123456789, alias="DEV_WEBAPP_USER_ID")

    # Database
    database_url: str = Field(
        default="sqlite+aiosqlite:///./quantum_vpn.db",
        alias="DATABASE_URL",
    )

    # VPN Panel
    panel_adapter: str = Field(default="mock", alias="PANEL_ADAPTER")
    aegis_api_url: str = Field(default="", alias="AEGIS_API_URL")
    aegis_api_key: str = Field(default="", alias="AEGIS_API_KEY")
    cf_panel_1_url: str = Field(default="", alias="CF_PANEL_1_URL")
    cf_panel_1_token: str = Field(default="", alias="CF_PANEL_1_TOKEN")
    cf_panel_2_url: str = Field(default="", alias="CF_PANEL_2_URL")
    cf_panel_2_token: str = Field(default="", alias="CF_PANEL_2_TOKEN")

    # Network mode: normal | blackout
    network_mode: str = Field(default="normal", alias="NETWORK_MODE")

    # Payments
    payment_gateway: str = Field(default="mock", alias="PAYMENT_GATEWAY")
    zarinpal_merchant_id: str = Field(default="", alias="ZARINPAL_MERCHANT_ID")
    zarinpal_sandbox: bool = Field(default=True, alias="ZARINPAL_SANDBOX")
    idpay_api_key: str = Field(default="", alias="IDPAY_API_KEY")
    idpay_sandbox: bool = Field(default=True, alias="IDPAY_SANDBOX")
    default_cards_json: str = Field(
        default='[{"card_number":"6037-9975-0000-0000","holder_name":"کوانتوم وی‌پی‌ان","bank_name":"بانک ملی"}]',
        alias="DEFAULT_CARDS_JSON",
    )

    # Emojis
    custom_emoji_enabled: bool = Field(default=False, alias="CUSTOM_EMOJI_ENABLED")
    emoji_config_path: str = Field(default="config/emoji.yaml", alias="EMOJI_CONFIG_PATH")

    # Brand & i18n
    brand_name: str = Field(default="Quantum VPN", alias="BRAND_NAME")
    brand_name_fa: str = Field(default="کوانتوم وی‌پی‌ان", alias="BRAND_NAME_FA")
    default_lang: str = Field(default="fa", alias="DEFAULT_LANG")
    support_username: str = Field(default="QuantumVPNSupport", alias="SUPPORT_USERNAME")

    # Logging
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_file: str = Field(default="logs/quantum_vpn.log", alias="LOG_FILE")

    @field_validator("log_channel_id", mode="before")
    @classmethod
    def _empty_str_to_none(cls, v: Any) -> Any:
        if v == "" or v is None:
            return None
        return int(v)

    @property
    def admin_ids(self) -> set[int]:
        ids: set[int] = set()
        for part in self.admin_ids_raw.split(","):
            part = part.strip()
            if part.isdigit():
                ids.add(int(part))
        return ids

    @property
    def callback_base_url(self) -> str:
        base = (self.public_base_url or self.webapp_url or f"http://localhost:{self.webapp_port}").rstrip("/")
        return base

    @property
    def default_cards(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.default_cards_json)
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return []


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
