"""Lightweight JSON-based i18n with Persian (fa) default and English (en) support."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from quantum_vpn.config import get_settings

LOCALES_DIR = Path(__file__).resolve().parent.parent / "locales"
_CACHE: dict[str, dict[str, str]] = {}


def _load_locale(lang: str) -> dict[str, str]:
    if lang in _CACHE:
        return _CACHE[lang]
    path = LOCALES_DIR / f"{lang}.json"
    if not path.exists():
        path = LOCALES_DIR / "fa.json"
    if not path.exists():
        _CACHE[lang] = {}
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    _CACHE[lang] = {str(k): str(v) for k, v in data.items()}
    return _CACHE[lang]


def t(key: str, lang: str | None = None, **kwargs: Any) -> str:
    target = lang or get_settings().default_lang or "fa"
    catalog = _load_locale(target)
    text = catalog.get(key)
    if text is None and target != "fa":
        text = _load_locale("fa").get(key)
    if text is None:
        return key
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text
