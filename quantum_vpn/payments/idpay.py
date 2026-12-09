"""IDPay v1.1 online payment gateway implementation (supports production & sandbox)."""

from __future__ import annotations

import httpx

from quantum_vpn.payments.base import (
    GatewayInitResult,
    GatewayVerifyResult,
    PaymentGateway,
)


class IDPayGateway(PaymentGateway):
    name = "idpay"

    def __init__(self, api_key: str, sandbox: bool = True, timeout: float = 15.0) -> None:
        self.api_key = api_key
        self.sandbox = sandbox
        self.timeout = timeout
        self.base_url = "https://api.idpay.ir/v1.1"

    def _headers(self) -> dict[str, str]:
        return {
            "X-API-KEY": self.api_key,
            "X-SANDBOX": "1" if self.sandbox else "0",
            "Content-Type": "application/json",
        }

    async def create_payment(
        self,
        amount_toman: int,
        order_ref: str,
        callback_url: str,
        description: str,
        mobile: str | None = None,
    ) -> GatewayInitResult:
        if not self.api_key:
            raise ValueError("IDPAY_API_KEY is not configured.")
        payload = {
            "order_id": str(order_ref),
            "amount": int(amount_toman) * 10,  # Rials
            "callback": callback_url,
            "desc": description or f"Quantum VPN Order {order_ref}",
        }
        if mobile:
            payload["phone"] = mobile
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(f"{self.base_url}/payment", json=payload, headers=self._headers())
            resp.raise_for_status()
            body = resp.json()
        if body.get("id") and body.get("link"):
            return GatewayInitResult(
                authority=str(body["id"]),
                pay_url=str(body["link"]),
                raw=body,
            )
        raise RuntimeError(f"IDPay request failed: {body}")

    async def verify_payment(
        self,
        authority: str,
        amount_toman: int,
        order_ref: str | None = None,
    ) -> GatewayVerifyResult:
        if not self.api_key:
            return GatewayVerifyResult(ok=False, error_message="درگاه آیدی‌پی پیکربندی نشده است.")
        payload = {"id": authority, "order_id": str(order_ref or "")}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(f"{self.base_url}/payment/verify", json=payload, headers=self._headers())
            resp.raise_for_status()
            body = resp.json()
        status = body.get("status")
        if status in (100, 101):
            payment_info = body.get("payment") or {}
            return GatewayVerifyResult(
                ok=True,
                ref_id=str(payment_info.get("track_id") or body.get("track_id") or ""),
                card_pan=payment_info.get("card_no"),
                already_verified=(status == 101),
                raw=body,
            )
        return GatewayVerifyResult(
            ok=False,
            error_message=body.get("error_message") or "تایید پرداخت ناموفق بود.",
            raw=body,
        )
