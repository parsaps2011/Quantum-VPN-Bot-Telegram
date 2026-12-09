"""Abstract interface for Iranian online payment gateways (درگاه پرداخت)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class GatewayInitResult:
    authority: str
    pay_url: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class GatewayVerifyResult:
    ok: bool
    ref_id: str | None = None
    card_pan: str | None = None
    already_verified: bool = False
    error_message: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


class PaymentGateway(ABC):
    name: str = "base"

    @abstractmethod
    async def create_payment(
        self,
        amount_toman: int,
        order_ref: str,
        callback_url: str,
        description: str,
        mobile: str | None = None,
    ) -> GatewayInitResult:
        """Initiate a payment session and return authority + redirect URL."""

    @abstractmethod
    async def verify_payment(
        self,
        authority: str,
        amount_toman: int,
        order_ref: str | None = None,
    ) -> GatewayVerifyResult:
        """Verify a completed payment with the gateway."""
