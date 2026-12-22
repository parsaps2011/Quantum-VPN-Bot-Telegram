"""Unit tests for AegisPanelAdapter (mocked HTTP transport, no live panel mutations)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from quantum_vpn.panels.aegis import AegisPanelAdapter


@pytest.mark.asyncio
async def test_aegis_adapter_create_test_usage_and_health(monkeypatch):
    captured: list[tuple[str, str, dict | None, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.content.decode("utf-8")) if request.content else None
        captured.append((request.method, str(request.url), body, request.headers.get("X-API-Key")))
        if request.url.path.endswith("/overview"):
            return httpx.Response(200, json={"brand_name": "Aegis", "version": "3.0.0"})
        if request.url.path.endswith("/users/test"):
            return httpx.Response(
                200,
                json={
                    "user": {
                        "id": "tst_01",
                        "username": "test_01",
                        "sub_token": "tok_test",
                        "quota_bytes": 250 * 1024**2,
                        "used_total_bytes": 0,
                        "expires_at": int((datetime.now(timezone.utc) + timedelta(hours=2)).timestamp()),
                    },
                    "subscription_url": "https://panel.example/sub/tok_test",
                },
            )
        if request.url.path.endswith("/users") and request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "user": {
                        "id": "usr_01",
                        "username": body["username"],
                        "sub_token": "tok_usr",
                        "quota_bytes": 0,
                        "used_total_bytes": 0,
                        "expires_at": int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp()),
                    },
                    "subscription_url": "https://panel.example/sub/tok_usr",
                },
            )
        if request.url.path.endswith("/users/usr_01"):
            return httpx.Response(
                200,
                json={
                    "user": {
                        "id": "usr_01",
                        "username": "qv_123",
                        "sub_token": "tok_usr",
                        "quota_bytes": 0,
                        "used_total_bytes": 123456,
                        "expires_at": int((datetime.now(timezone.utc) + timedelta(days=25)).timestamp()),
                        "enabled": True,
                    }
                },
            )
        return httpx.Response(404, json={"detail": "not found"})

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)

    adapter = AegisPanelAdapter(api_url="https://panel.example/api/v1", api_key="secret_test_key")

    assert await adapter.health() is True

    u = await adapter.create_user(
        username="qv_123",
        traffic_bytes=0,  # Unlimited
        expire_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    assert u.panel_user_id == "usr_01"
    assert u.sub_link == "https://panel.example/sub/tok_usr"
    assert u.traffic_bytes == 0

    t = await adapter.create_test(username="qt_1", traffic_bytes=250 * 1024**2, hours=2)
    assert t.panel_user_id == "tst_01"
    assert t.sub_link == "https://panel.example/sub/tok_test"

    usage = await adapter.get_usage("usr_01")
    assert usage.used_bytes == 123456
    assert usage.online is True

    # Ensure API key header was sent on every call and unlimited quota_gb=0 was sent
    assert all(hdr == "secret_test_key" for _, _, _, hdr in captured)
    create_call = next(c for c in captured if c[0] == "POST" and c[1].endswith("/users"))
    assert create_call[2]["quota_gb"] == 0
    assert create_call[2]["expire_days"] >= 29
