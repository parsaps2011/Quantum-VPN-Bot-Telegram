"""Zarinpal v4 online payment gateway implementation (supports production & sandbox)."""

from __future__ import annotations

import httpx

from quantum_vpn.payments.base import (
    GatewayInitResult,
    GatewayVerifyResult,
    PaymentGateway,
)


class ZarinpalGateway(PaymentGateway):
    name = "zarinpal"

    def __init__(self, merchant_id: str, sandbox: bool = True, timeout: float = 15.0) -> None:
        self.merchant_id = merchant_id
        self.sandbox = sandbox
        self.timeout = timeout
        host = "sandbox.zarinpal.com" if sandbox else "payment.zarinpal.com"
        self.request_url = f"https://{host}/pg/v4/payment/request.json"
        self.verify_url = f"https://{host}/pg/v4/payment/verify.json"
        self.start_pay_base = f"https://{host}/pg/StartPay"

    async def create_payment(
        self,
        amount_toman: int,
        order_ref: str,
        callback_url: str,
        description: str,
        mobile: str | None = None,
    ) -> GatewayInitResult:
        if not self.merchant_id:
            raise ValueError("ZARINPAL_MERCHANT_ID is not configured.")
        payload: dict = {
            "merchant_id": self.merchant_id,
            "amount": int(amount_toman) * 10,  # IRR (Rials)
            "currency": "IRR",
            "callback_url": callback_url,
            "description": description or f"Quantum VPN Order {order_ref}",
            "metadata": {"order_id": str(order_ref)},
        }
        if mobile:
            payload["metadata"]["mobile"] = mobile

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(self.request_url, json=payload)
            resp.raise_for_status()
            body = resp.json()

        data = body.get("data") or {}
        if data.get("code") == 100 and data.get("authority"):
            authority = str(data["authority"])
            return GatewayInitResult(
                authority=authority,
                pay_url=f"{self.start_pay_base}/{authority}",
                raw=body,
            )
        err = body.get("errors") or {}
        raise RuntimeError(f"Zarinpal request failed: {err}")

    async def verify_payment(
        self,
        authority: str,
        amount_toman: int,
        order_ref: str | None = None,
    ) -> GatewayVerifyResult:
        if not self.merchant_id:
            return GatewayVerifyResult(ok=False, error_message="درگاه زرین‌پال پیکربندی نشده است.")
        payload = {
            "merchant_id": self.merchant_id,
            "amount": int(amount_toman) * 10,
            "authority": authority,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(self.verify_url, json=payload)
            resp.raise_for_status()
            body = resp.json()

        data = body.get("data") or {}
        code = data.get("code")
        if code in (100, 101):
            return GatewayVerifyResult(
                ok=True,
                ref_id=str(data.get("ref_id")) if data.get("ref_id") else None,
                card_pan=data.get("card_pan"),
                already_verified=(code == 101),
                raw=body,
            )
        errors = body.get("errors") or {}
        msg = errors.get("message") if isinstance(errors, dict) else str(errors)
        return GatewayVerifyResult(ok=False, error_message=msg or "تایید پرداخت ناموفق بود.", raw=body)
