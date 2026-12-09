"""Placeholder adapter for the user's two Cloudflare Pages VPN panels.

Intentionally NOT connected yet per user instructions. Once the user provides the
Cloudflare Pages panel source code, endpoints, and credentials, implement each
method below using httpx.AsyncClient and set PANEL_ADAPTER=cloudflare in .env.
"""

from __future__ import annotations

from datetime import datetime

from quantum_vpn.panels.base import PanelUsage, PanelUser, VPNPanelAdapter


class CloudflarePagesPanelAdapter(VPNPanelAdapter):
    name = "cloudflare"

    def __init__(
        self,
        panel_1_url: str,
        panel_1_token: str,
        panel_2_url: str = "",
        panel_2_token: str = "",
    ) -> None:
        self.panels = {
            "cf_panel_1": {"url": panel_1_url.rstrip("/"), "token": panel_1_token},
            "cf_panel_2": {"url": panel_2_url.rstrip("/"), "token": panel_2_token},
        }

    def _not_connected(self) -> RuntimeError:
        return RuntimeError(
            "CloudflarePagesPanelAdapter is a stub awaiting panel API details. "
            "Use PANEL_ADAPTER=mock for testing until Cloudflare panels are wired."
        )

    async def create_user(
        self, username: str, traffic_bytes: int, expire_at: datetime, server_key: str | None = None
    ) -> PanelUser:
        raise self._not_connected()

    async def create_test(
        self, username: str, traffic_bytes: int, hours: int, server_key: str | None = None
    ) -> PanelUser:
        raise self._not_connected()

    async def renew(
        self, panel_user_id: str, add_bytes: int, new_expire_at: datetime, reset_usage: bool = True
    ) -> PanelUser:
        raise self._not_connected()

    async def add_traffic(self, panel_user_id: str, add_bytes: int) -> PanelUser:
        raise self._not_connected()

    async def get_usage(self, panel_user_id: str) -> PanelUsage:
        raise self._not_connected()

    async def get_sub_link(self, panel_user_id: str) -> str:
        raise self._not_connected()

    async def regenerate_link(self, panel_user_id: str) -> PanelUser:
        raise self._not_connected()

    async def delete_user(self, panel_user_id: str) -> None:
        raise self._not_connected()

    async def health(self) -> bool:
        return False
