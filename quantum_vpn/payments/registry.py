"""Registry for the active online PaymentGateway."""

from __future__ import annotations

from quantum_vpn.config import get_settings
from quantum_vpn.payments.base import PaymentGateway
from quantum_vpn.payments.idpay import IDPayGateway
from quantum_vpn.payments.mock import MockPaymentGateway
from quantum_vpn.payments.zarinpal import ZarinpalGateway

_gateway_instance: PaymentGateway | None = None


def get_payment_gateway(name: str | None = None) -> PaymentGateway:
    global _gateway_instance
    if name is None and _gateway_instance is not None:
        return _gateway_instance
    settings = get_settings()
    chosen = (name or settings.payment_gateway or "mock").strip().lower()
    if chosen == "zarinpal":
        gw: PaymentGateway = ZarinpalGateway(
            merchant_id=settings.zarinpal_merchant_id,
            sandbox=settings.zarinpal_sandbox,
        )
    elif chosen == "idpay":
        gw = IDPayGateway(
            api_key=settings.idpay_api_key,
            sandbox=settings.idpay_sandbox,
        )
    else:
        gw = MockPaymentGateway()
    if name is None:
        _gateway_instance = gw
    return gw


def set_payment_gateway(gateway: PaymentGateway | None) -> None:
    global _gateway_instance
    _gateway_instance = gateway
