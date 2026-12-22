"""Aegis v3 Bot REST API panel adapter.

Connects to the user's live Aegis control plane via X-API-Key authentication.
Credentials are loaded from environment variables (AEGIS_API_URL, AEGIS_API_KEY)
and must NEVER be hardcoded in source control.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from quantum_vpn.panels.base import PanelUsage, PanelUser, VPNPanelAdapter

logger = logging.getLogger("quantum_vpn.panels.aegis")

GB_BYTES = 1024**3


def _parse_expire_at(raw_ts: Any) -> datetime | None:
    if not raw_ts:
        return None
    try:
        ts = int(raw_ts)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def _days_until(expire_at: datetime) -> int:
    now = datetime.now(timezone.utc)
    exp = expire_at if expire_at.tzinfo else expire_at.replace(tzinfo=timezone.utc)
    delta_days = (exp - now).total_seconds() / 86400.0
    return max(1, int(delta_days + 0.999))


class AegisPanelAdapter(VPNPanelAdapter):
    """Production adapter for the Aegis v3 Bot REST API (/api/v1)."""

    name = "aegis"

    def __init__(
        self,
        api_url: str,
        api_key: str,
        timeout: float = 20.0,
        default_max_ips: int = 2,
    ) -> None:
        self.api_url = api_url.strip().rstrip("/")
        self.api_key = api_key.strip()
        self.timeout = timeout
        self.default_max_ips = default_max_ips

    def _headers(self) -> dict[str, str]:
        return {
            "X-API-Key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _ensure_configured(self) -> None:
        if not self.api_url or not self.api_key:
            raise RuntimeError("AEGIS_API_URL or AEGIS_API_KEY is not configured in .env")

    def _base_origin(self) -> str:
        if "/api/" in self.api_url:
            return self.api_url.split("/api/", 1)[0]
        return self.api_url

    def _extract_sub_url(self, data: dict[str, Any]) -> str:
        sub_url = data.get("subscription_url") or data.get("sub_url") or ""
        if sub_url:
            return str(sub_url)
        token = data.get("sub_token")
        if token:
            return f"{self._base_origin()}/sub/{token}"
        return ""

    def _to_panel_user(self, payload: dict[str, Any], fallback_username: str = "") -> PanelUser:
        user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else payload
        sub_url = payload.get("subscription_url") or self._extract_sub_url(user_obj)
        configs = payload.get("links") or payload.get("configs") or []
        if not isinstance(configs, list):
            configs = []
        return PanelUser(
            panel_user_id=str(user_obj.get("id") or ""),
            username=str(user_obj.get("username") or fallback_username),
            sub_link=str(sub_url),
            configs=[str(c) for c in configs],
            traffic_bytes=int(user_obj.get("quota_bytes") or 0),
            used_bytes=int(user_obj.get("used_total_bytes") or 0),
            expire_at=_parse_expire_at(user_obj.get("expires_at")),
        )

    async def _request(self, method: str, path: str, json_body: dict[str, Any] | None = None) -> dict[str, Any]:
        self._ensure_configured()
        url = f"{self.api_url}{path}"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.request(method, url, headers=self._headers(), json=json_body)
            resp.raise_for_status()
            return resp.json() if resp.content else {}

    async def create_user(
        self,
        username: str,
        traffic_bytes: int,
        expire_at: datetime,
        server_key: str | None = None,
    ) -> PanelUser:
        quota_gb = 0 if traffic_bytes <= 0 else max(1, round(traffic_bytes / GB_BYTES))
        expire_days = _days_until(expire_at)
        body = {
            "username": username,
            "quota_gb": quota_gb,
            "expire_days": expire_days,
            "max_ips": self.default_max_ips,
        }
        data = await self._request("POST", "/users", json_body=body)
        return self._to_panel_user(data, fallback_username=username)

    async def create_test(
        self,
        username: str,
        traffic_bytes: int,
        hours: int,
        server_key: str | None = None,
    ) -> PanelUser:
        quota_mb = max(50, int(traffic_bytes / (1024**2))) if traffic_bytes > 0 else 250
        body = {
            "hours": max(1, int(hours)),
            "quota_mb": quota_mb,
        }
        data = await self._request("POST", "/users/test", json_body=body)
        return self._to_panel_user(data, fallback_username=username)

    async def renew(
        self,
        panel_user_id: str,
        add_bytes: int,
        new_expire_at: datetime,
        reset_usage: bool = True,
    ) -> PanelUser:
        quota_gb = 0 if add_bytes <= 0 else max(1, round(add_bytes / GB_BYTES))
        expire_days = _days_until(new_expire_at)
        if reset_usage:
            try:
                await self._request("POST", f"/users/{panel_user_id}/reset-traffic")
            except httpx.HTTPError as exc:
                logger.warning("Aegis reset-traffic failed for %s: %s", panel_user_id, exc)
        data = await self._request(
            "PATCH",
            f"/users/{panel_user_id}",
            json_body={"quota_gb": quota_gb, "expire_days": expire_days, "enabled": True},
        )
        return self._to_panel_user(data, fallback_username=panel_user_id)

    async def add_traffic(self, panel_user_id: str, add_bytes: int) -> PanelUser:
        current = await self._request("GET", f"/users/{panel_user_id}")
        user_obj = current.get("user") if isinstance(current.get("user"), dict) else current
        cur_gb = int(user_obj.get("quota_gb") or 0)
        if cur_gb == 0:
            return self._to_panel_user(current, fallback_username=panel_user_id)
        new_gb = cur_gb + max(1, round(add_bytes / GB_BYTES))
        data = await self._request("PATCH", f"/users/{panel_user_id}", json_body={"quota_gb": new_gb})
        return self._to_panel_user(data, fallback_username=panel_user_id)

    async def get_usage(self, panel_user_id: str) -> PanelUsage:
        data = await self._request("GET", f"/users/{panel_user_id}")
        user_obj = data.get("user") if isinstance(data.get("user"), dict) else data
        return PanelUsage(
            panel_user_id=str(user_obj.get("id") or panel_user_id),
            used_bytes=int(user_obj.get("used_total_bytes") or 0),
            total_bytes=int(user_obj.get("quota_bytes") or 0),
            expire_at=_parse_expire_at(user_obj.get("expires_at")),
            online=bool(user_obj.get("enabled", True)),
        )

    async def get_sub_link(self, panel_user_id: str) -> str:
        data = await self._request("GET", f"/users/{panel_user_id}")
        return self._extract_sub_url(data)

    async def regenerate_link(self, panel_user_id: str) -> PanelUser:
        try:
            data = await self._request("POST", f"/users/{panel_user_id}/rotate")
            return self._to_panel_user(data, fallback_username=panel_user_id)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (404, 405):
                logger.info("Aegis panel does not expose /rotate; returning current user link.")
                data = await self._request("GET", f"/users/{panel_user_id}")
                return self._to_panel_user(data, fallback_username=panel_user_id)
            raise

    async def delete_user(self, panel_user_id: str) -> None:
        await self._request("DELETE", f"/users/{panel_user_id}")

    async def health(self) -> bool:
        try:
            await self._request("GET", "/overview")
            return True
        except Exception as exc:
            logger.warning("Aegis panel health check failed: %s", exc)
            return False
