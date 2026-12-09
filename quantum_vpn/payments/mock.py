"""Mock / Sandbox online payment gateway for end-to-end testing without live merchant credentials."""

from __future__ import annotations

import secrets
from typing import Any

from quantum_vpn.config import get_settings
from quantum_vpn.payments.base import (
    GatewayInitResult,
    GatewayVerifyResult,
    PaymentGateway,
)


class MockPaymentGateway(PaymentGateway):
    name = "mock"

    def __init__(self) -> None:
        self._sessions: dict[str, dict[str, Any]] = {}

    async def create_payment(
        self,
        amount_toman: int,
        order_ref: str,
        callback_url: str,
        description: str,
        mobile: str | None = None,
    ) -> GatewayInitResult:
        authority = f"MOCK_{secrets.token_hex(12).upper()}"
        base = get_settings().callback_base_url
        pay_url = f"{base}/payments/mock-pay/{authority}"
        self._sessions[authority] = {
            "amount_toman": amount_toman,
            "order_ref": order_ref,
            "callback_url": callback_url,
            "description": description,
            "verified": False,
            "ref_id": None,
        }
        return GatewayInitResult(
            authority=authority,
            pay_url=pay_url,
            raw={"sandbox": True, "order_ref": order_ref},
        )

    async def verify_payment(
        self,
        authority: str,
        amount_toman: int,
        order_ref: str | None = None,
    ) -> GatewayVerifyResult:
        if not authority.startswith("MOCK_"):
            return GatewayVerifyResult(ok=False, error_message="کد پیگیری نامعتبر است.")
        session = self._sessions.get(authority)
        if session is not None:
            if session["amount_toman"] != amount_toman:
                return GatewayVerifyResult(ok=False, error_message="مبلغ پرداخت با فاکتور مطابقت ندارد.")
            if session["verified"]:
                return GatewayVerifyResult(
                    ok=True,
                    ref_id=session["ref_id"],
                    card_pan="6037-99**-****-1234",
                    already_verified=True,
                )
            ref_id = str(secrets.randbelow(900_000_000) + 100_000_000)
            session["verified"] = True
            session["ref_id"] = ref_id
            return GatewayVerifyResult(
                ok=True,
                ref_id=ref_id,
                card_pan="6037-99**-****-1234",
                already_verified=False,
                raw={"sandbox": True},
            )
        # Allow verification across restarts in mock mode
        ref_id = str(secrets.randbelow(900_000_000) + 100_000_000)
        return GatewayVerifyResult(
            ok=True,
            ref_id=ref_id,
            card_pan="6037-99**-****-1234",
            already_verified=False,
            raw={"sandbox": True, "stateless": True},
        )
