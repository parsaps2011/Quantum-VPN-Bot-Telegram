"""Abstract interface for VPN panel backends (Mock now, Cloudflare Pages panels plugged in later)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class PanelUser:
    panel_user_id: str
    username: str
    sub_link: str
    configs: list[str] = field(default_factory=list)
    traffic_bytes: int = 0
    used_bytes: int = 0
    expire_at: datetime | None = None


@dataclass
class PanelUsage:
    panel_user_id: str
    used_bytes: int
    total_bytes: int
    expire_at: datetime | None
    online: bool = False


class VPNPanelAdapter(ABC):
    """Contract that every VPN panel backend (mock, Cloudflare Pages panel 1/2, etc.) must implement."""

    name: str = "base"

    @abstractmethod
    async def create_user(
        self,
        username: str,
        traffic_bytes: int,
        expire_at: datetime,
        server_key: str | None = None,
    ) -> PanelUser:
        """Provision a new paid VPN subscription on the panel."""

    @abstractmethod
    async def create_test(
        self,
        username: str,
        traffic_bytes: int,
        hours: int,
        server_key: str | None = None,
    ) -> PanelUser:
        """Provision a short-lived free test account on the panel."""

    @abstractmethod
    async def renew(
        self,
        panel_user_id: str,
        add_bytes: int,
        new_expire_at: datetime,
        reset_usage: bool = True,
    ) -> PanelUser:
        """Renew an active or expired subscription."""

    @abstractmethod
    async def add_traffic(self, panel_user_id: str, add_bytes: int) -> PanelUser:
        """Add extra traffic volume to an existing subscription."""

    @abstractmethod
    async def get_usage(self, panel_user_id: str) -> PanelUsage:
        """Fetch live usage & status from the panel."""

    @abstractmethod
    async def get_sub_link(self, panel_user_id: str) -> str:
        """Return the subscription URL for the given panel user."""

    @abstractmethod
    async def regenerate_link(self, panel_user_id: str) -> PanelUser:
        """Revoke old UUID/token and issue a fresh subscription link & configs."""

    @abstractmethod
    async def delete_user(self, panel_user_id: str) -> None:
        """Delete or disable a user on the panel."""

    @abstractmethod
    async def health(self) -> bool:
        """Return True if the panel is reachable and healthy."""
