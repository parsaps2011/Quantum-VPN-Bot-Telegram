"""Factory / registry returning the configured VPNPanelAdapter."""

from __future__ import annotations

from quantum_vpn.config import get_settings
from quantum_vpn.panels.aegis import AegisPanelAdapter
from quantum_vpn.panels.base import VPNPanelAdapter
from quantum_vpn.panels.cloudflare_stub import CloudflarePagesPanelAdapter
from quantum_vpn.panels.mock import MockVPNPanelAdapter

_panel_instance: VPNPanelAdapter | None = None


def get_panel_adapter() -> VPNPanelAdapter:
    global _panel_instance
    if _panel_instance is not None:
        return _panel_instance
    settings = get_settings()
    adapter_name = settings.panel_adapter.lower()
    if adapter_name == "aegis":
        _panel_instance = AegisPanelAdapter(
            api_url=settings.aegis_api_url,
            api_key=settings.aegis_api_key,
        )
    elif adapter_name == "cloudflare":
        _panel_instance = CloudflarePagesPanelAdapter(
            panel_1_url=settings.cf_panel_1_url,
            panel_1_token=settings.cf_panel_1_token,
            panel_2_url=settings.cf_panel_2_url,
            panel_2_token=settings.cf_panel_2_token,
        )
    else:
        _panel_instance = MockVPNPanelAdapter()
    return _panel_instance


def set_panel_adapter(adapter: VPNPanelAdapter | None) -> None:
    """Override the panel adapter (useful for tests)."""
    global _panel_instance
    _panel_instance = adapter
