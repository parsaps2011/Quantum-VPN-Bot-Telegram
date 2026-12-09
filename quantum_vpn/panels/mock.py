"""In-memory Mock VPN Panel Adapter for full end-to-end testing prior to Cloudflare panel integration."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from quantum_vpn.panels.base import PanelUsage, PanelUser, VPNPanelAdapter


class MockVPNPanelAdapter(VPNPanelAdapter):
    name = "mock"

    def __init__(self, base_sub_url: str = "https://sub.quantum-vpn.example") -> None:
        self.base_sub_url = base_sub_url.rstrip("/")
        self._users: dict[str, PanelUser] = {}

    def _build_configs(self, username: str, token: str, server_key: str | None) -> tuple[str, list[str]]:
        sub_link = f"{self.base_sub_url}/sub/{token}"
        uid = str(uuid.uuid4())
        tag = server_key or "quantum-eu1"
        configs = [
            f"vless://{uid}@edge1.quantum-vpn.example:443?encryption=none&security=tls&type=ws&path=%2Fquantum#{username}-{tag}-WS",
            f"vless://{uid}@edge2.quantum-vpn.example:443?encryption=none&security=reality&type=grpc&serviceName=qgrpc#{username}-{tag}-Reality",
            f"trojan://{token[:16]}@edge3.quantum-vpn.example:443?security=tls&type=ws&path=%2Fqtr#{username}-{tag}-Trojan",
        ]
        return sub_link, configs

    async def create_user(
        self,
        username: str,
        traffic_bytes: int,
        expire_at: datetime,
        server_key: str | None = None,
    ) -> PanelUser:
        panel_user_id = f"mock_{secrets.token_hex(6)}"
        token = secrets.token_urlsafe(18)
        sub_link, configs = self._build_configs(username, token, server_key)
        user = PanelUser(
            panel_user_id=panel_user_id,
            username=username,
            sub_link=sub_link,
            configs=configs,
            traffic_bytes=traffic_bytes,
            used_bytes=0,
            expire_at=expire_at,
        )
        self._users[panel_user_id] = user
        return user

    async def create_test(
        self,
        username: str,
        traffic_bytes: int,
        hours: int,
        server_key: str | None = None,
    ) -> PanelUser:
        expire_at = datetime.now(timezone.utc) + timedelta(hours=hours)
        return await self.create_user(
            username=username,
            traffic_bytes=traffic_bytes,
            expire_at=expire_at,
            server_key=server_key or "test-node",
        )

    async def renew(
        self,
        panel_user_id: str,
        add_bytes: int,
        new_expire_at: datetime,
        reset_usage: bool = True,
    ) -> PanelUser:
        existing = self._users.get(panel_user_id)
        if existing is None:
            # Recreate seamlessly if process restarted in mock mode
            token = secrets.token_urlsafe(18)
            sub_link, configs = self._build_configs(panel_user_id, token, "renew")
            existing = PanelUser(
                panel_user_id=panel_user_id,
                username=panel_user_id,
                sub_link=sub_link,
                configs=configs,
                traffic_bytes=add_bytes,
                used_bytes=0,
                expire_at=new_expire_at,
            )
            self._users[panel_user_id] = existing
            return existing
        if reset_usage:
            existing.used_bytes = 0
            existing.traffic_bytes = add_bytes
        else:
            existing.traffic_bytes += add_bytes
        existing.expire_at = new_expire_at
        return existing

    async def add_traffic(self, panel_user_id: str, add_bytes: int) -> PanelUser:
        existing = self._users.get(panel_user_id)
        if existing is None:
            return await self.renew(
                panel_user_id,
                add_bytes=add_bytes,
                new_expire_at=datetime.now(timezone.utc) + timedelta(days=30),
                reset_usage=False,
            )
        existing.traffic_bytes += add_bytes
        return existing

    async def get_usage(self, panel_user_id: str) -> PanelUsage:
        existing = self._users.get(panel_user_id)
        if existing is None:
            return PanelUsage(
                panel_user_id=panel_user_id,
                used_bytes=0,
                total_bytes=0,
                expire_at=None,
                online=False,
            )
        return PanelUsage(
            panel_user_id=panel_user_id,
            used_bytes=existing.used_bytes,
            total_bytes=existing.traffic_bytes,
            expire_at=existing.expire_at,
            online=True,
        )

    async def get_sub_link(self, panel_user_id: str) -> str:
        existing = self._users.get(panel_user_id)
        if existing:
            return existing.sub_link
        return f"{self.base_sub_url}/sub/{panel_user_id}"

    async def regenerate_link(self, panel_user_id: str) -> PanelUser:
        existing = self._users.get(panel_user_id)
        token = secrets.token_urlsafe(18)
        username = existing.username if existing else panel_user_id
        sub_link, configs = self._build_configs(username, token, "regen")
        if existing:
            existing.sub_link = sub_link
            existing.configs = configs
            return existing
        recreated = PanelUser(
            panel_user_id=panel_user_id,
            username=username,
            sub_link=sub_link,
            configs=configs,
            traffic_bytes=0,
            used_bytes=0,
            expire_at=datetime.now(timezone.utc) + timedelta(days=30),
        )
        self._users[panel_user_id] = recreated
        return recreated

    async def delete_user(self, panel_user_id: str) -> None:
        self._users.pop(panel_user_id, None)

    async def health(self) -> bool:
        return True
