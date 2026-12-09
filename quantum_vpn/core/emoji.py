"""Custom Telegram Premium Emoji manager with graceful Unicode fallbacks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from quantum_vpn.config import get_settings


@dataclass(frozen=True)
class EmojiEntry:
    fallback: str
    custom_id: str | None = None


class EmojiManager:
    def __init__(self, config_path: str | Path | None = None, enabled: bool | None = None) -> None:
        settings = get_settings()
        self.config_path = Path(config_path or settings.emoji_config_path)
        self.enabled = settings.custom_emoji_enabled if enabled is None else enabled
        self._entries: dict[str, EmojiEntry] = {}
        self._packs: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        self._entries.clear()
        self._packs.clear()
        if not self.config_path.exists():
            return
        with self.config_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        self._packs = {k: str(v or "") for k, v in (data.get("packs") or {}).items()}
        for key, raw in (data.get("emojis") or {}).items():
            if isinstance(raw, dict):
                fallback = str(raw.get("fallback", "•"))
                cid = raw.get("id")
                self._entries[key] = EmojiEntry(
                    fallback=fallback,
                    custom_id=str(cid) if cid else None,
                )
            elif isinstance(raw, str):
                self._entries[key] = EmojiEntry(fallback=raw, custom_id=None)

    def html(self, key: str, default: str = "•") -> str:
        """Render an emoji for HTML messages (<tg-emoji> if enabled & configured, else Unicode)."""
        entry = self._entries.get(key)
        if not entry:
            return default
        if self.enabled and entry.custom_id:
            return f'<tg-emoji emoji-id="{entry.custom_id}">{entry.fallback}</tg-emoji>'
        return entry.fallback

    def icon_id(self, key: str) -> str | None:
        """Return custom_emoji_id for InlineKeyboardButton.icon_custom_emoji_id (Bot API 9.4+)."""
        if not self.enabled:
            return None
        entry = self._entries.get(key)
        return entry.custom_id if entry and entry.custom_id else None

    def plain(self, key: str, default: str = "•") -> str:
        """Return the plain Unicode fallback (safe for button labels, logs, and Mini App)."""
        entry = self._entries.get(key)
        return entry.fallback if entry else default

    def missing_ids(self) -> list[str]:
        return [k for k, v in self._entries.items() if not v.custom_id]

    def summary(self) -> dict[str, Any]:
        total = len(self._entries)
        configured = sum(1 for v in self._entries.values() if v.custom_id)
        return {
            "enabled": self.enabled,
            "total": total,
            "configured": configured,
            "missing": total - configured,
            "packs": self._packs,
        }


async def extract_pack_emoji_ids(bot: Any, pack_name_or_url: str) -> list[dict[str, str | None]]:
    """Utility to inspect a Telegram custom emoji pack (t.me/addemoji/<name>) via Bot API."""
    name = pack_name_or_url.strip().rstrip("/")
    if "/" in name:
        name = name.rsplit("/", 1)[-1]
    sticker_set = await bot.get_sticker_set(name)
    results: list[dict[str, str | None]] = []
    for st in sticker_set.stickers:
        results.append(
            {
                "emoji": st.emoji,
                "custom_emoji_id": getattr(st, "custom_emoji_id", None),
            }
        )
    return results


_default_manager: EmojiManager | None = None


def get_emoji_manager() -> EmojiManager:
    global _default_manager
    if _default_manager is None:
        _default_manager = EmojiManager()
    return _default_manager


def em(key: str, default: str = "•") -> str:
    return get_emoji_manager().html(key, default)


def btn_icon(key: str) -> str | None:
    return get_emoji_manager().icon_id(key)
