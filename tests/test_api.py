"""Integration tests for FastAPI Mini App API, Telegram initData HMAC auth, payment callbacks, and admin RBAC."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import httpx
import pytest
import pytest_asyncio

from quantum_vpn.config import get_settings
from quantum_vpn.web.app import create_app


def make_init_data(user_id: int, username: str = "tester", first_name: str = "Reza", auth_date: int | None = None, bot_token: str | None = None) -> str:
    """Generate a valid Telegram WebApp initData string signed with HMAC-SHA256."""
    token = bot_token or get_settings().bot_token
    ts = auth_date if auth_date is not None else int(time.time())
    user_json = json.dumps(
        {"id": user_id, "first_name": first_name, "username": username, "language_code": "fa"},
        separators=(",", ":"),
    )
    params = {"auth_date": str(ts), "query_id": "AAHdF6IQAAAAAN0XohDhrOrc", "user": user_json}
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret_key = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
    sig = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    params["hash"] = sig
    return urlencode(params)


@pytest_asyncio.fixture
async def client(db_session):
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest.mark.asyncio
async def test_initdata_auth_security(client: httpx.AsyncClient):
    # Missing initData -> 401
    r = await client.get("/api/me")
    assert r.status_code == 401

    # Tampered signature -> 401
    bad = make_init_data(5001) + "tampered"
    r = await client.get("/api/me", headers={"X-Telegram-Init-Data": bad})
    assert r.status_code == 401

    # Expired initData (48 hours old) -> 401
    expired = make_init_data(5001, auth_date=int(time.time()) - 172800)
    r = await client.get("/api/me", headers={"X-Telegram-Init-Data": expired})
    assert r.status_code == 401

    # Valid initData -> 200
    valid = make_init_data(5001, first_name="Parsa")
    r = await client.get("/api/me", headers={"X-Telegram-Init-Data": valid})
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == 5001
    assert body["first_name"] == "Parsa"
    assert body["is_admin"] is False


@pytest.mark.asyncio
async def test_miniapp_full_user_and_admin_flow(client: httpx.AsyncClient):
    user_hdr = {"X-Telegram-Init-Data": make_init_data(6001, first_name="Nima")}
    admin_hdr = {"X-Telegram-Init-Data": make_init_data(900001, first_name="Owner")}

    # Non-admin blocked from admin API
    r_forbid = await client.get("/api/admin/stats", headers=user_hdr)
    assert r_forbid.status_code == 403

    # Health & static index.html served
    r_home = await client.get("/")
    assert r_home.status_code == 200
    assert "quantum-canvas" in r_home.text

    # Claim free test account via Mini App
    r_test = await client.post("/api/test-account", headers=user_hdr)
    assert r_test.status_code == 200
    sub_id = r_test.json()["subscription"]["id"]

    # Second test claim rejected
    r_test2 = await client.post("/api/test-account", headers=user_hdr)
    assert r_test2.status_code == 400

    # QR code returns PNG
    r_qr = await client.get(f"/api/subscriptions/{sub_id}/qr", headers=user_hdr)
    assert r_qr.status_code == 200
    assert r_qr.content.startswith(b"\x89PNG")

    # Fetch plans & create card-to-card order
    plans = (await client.get("/api/plans", headers=user_hdr)).json()["plans"]
    plan_id = plans[0]["id"]
    order = (
        await client.post("/api/orders", headers=user_hdr, json={"order_type": "new", "plan_id": plan_id})
    ).json()

    # Upload receipt image
    r_up = await client.post(
        f"/api/orders/{order['id']}/submit-card",
        headers=user_hdr,
        files={"receipt": ("receipt.png", b"\x89PNG\r\n\x1a\nFAKEIMAGE", "image/png")},
    )
    assert r_up.status_code == 200
    payment_id = r_up.json()["payment_id"]

    # Admin sees pending payment and approves it
    pending = (await client.get("/api/admin/payments/pending", headers=admin_hdr)).json()["payments"]
    assert any(p["id"] == payment_id for p in pending)

    r_app = await client.post(f"/api/admin/payments/{payment_id}/approve", headers=admin_hdr)
    assert r_app.status_code == 200
    assert r_app.json()["already_processed"] is False

    # Double-approve via API is idempotent
    r_app2 = await client.post(f"/api/admin/payments/{payment_id}/approve", headers=admin_hdr)
    assert r_app2.status_code == 200
    assert r_app2.json()["already_processed"] is True

    # User now has 2 subscriptions (1 test + 1 paid)
    subs = (await client.get("/api/subscriptions", headers=user_hdr)).json()["subscriptions"]
    assert len(subs) == 2

    # Gateway top-up + callback HTML page
    topup = (
        await client.post("/api/orders", headers=user_hdr, json={"order_type": "topup", "topup_amount": 150000})
    ).json()
    gw = (await client.post(f"/api/orders/{topup['id']}/pay-gateway", headers=user_hdr)).json()
    r_cb = await client.get(f"/payments/callback/mock?Authority={gw['authority']}&Status=OK")
    assert r_cb.status_code == 200
    assert "پرداخت با موفقیت انجام شد" in r_cb.text

    # Admin stats reflect revenue
    st = (await client.get("/api/admin/stats", headers=admin_hdr)).json()
    assert st["revenue_total"] > 0
    assert st["active_subs"] == 2
