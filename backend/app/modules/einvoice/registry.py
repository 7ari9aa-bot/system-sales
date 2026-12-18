"""E-invoicing provider registry and resolver."""

from __future__ import annotations

from app.core.errors import ValidationError
from app.modules.einvoice.ports import EInvoiceProvider
from app.modules.einvoice.providers.eta import EtaEInvoiceProvider
from app.modules.einvoice.providers.peppol_ae import PeppolAeEInvoiceProvider
from app.modules.einvoice.providers.sandbox import SandboxEInvoiceProvider
from app.modules.einvoice.providers.zatca import ZatcaEInvoiceProvider

_PROVIDERS: dict[str, type[EInvoiceProvider]] = {
    "sandbox": SandboxEInvoiceProvider,
    "zatca": ZatcaEInvoiceProvider,
    "eta": EtaEInvoiceProvider,
    "peppol_ae": PeppolAeEInvoiceProvider,
}

_COUNTRY_DEFAULT_PROVIDERS: dict[str, str] = {
    "SA": "zatca",
    "EG": "eta",
    "AE": "peppol_ae",
}


def register_provider(provider_type: str, provider_cls: type[EInvoiceProvider]) -> None:
    """Register a concrete e-invoicing provider implementation."""
    _PROVIDERS[provider_type.lower()] = provider_cls


def default_provider_type_for_country(country_code: str) -> str | None:
    """The authority provider for a country, or ``None`` when none is activated."""
    return _COUNTRY_DEFAULT_PROVIDERS.get(country_code.strip().upper())


def get_einvoice_provider(
    provider_type: str | None = None,
    *,
    country_code: str | None = None,
) -> EInvoiceProvider:
    """Retrieve an active EInvoiceProvider instance.

    Resolves by explicit provider_type, or infers the country's authority
    provider from country_code. Fails closed with ``ValidationError`` when
    neither names a known provider: silently falling back to the sandbox is
    how a till once reported receipts as "cleared" that no authority had
    ever seen, so an unknown provider or country is an explicit refusal,
    never a simulated success. The sandbox itself stays reachable only when
    named explicitly, and its submission fails as not activated.
    """
    key = provider_type.lower() if provider_type else None

    if not key and country_code:
        key = default_provider_type_for_country(country_code)

    provider_cls = _PROVIDERS.get(key) if key else None
    if provider_cls is None:
        raise ValidationError(
            "مزود الفوترة الإلكترونية غير معروف أو غير مفعّل لهذه الدولة؛ "
            "لم يُرسل أي مستند إلى أي جهة ضريبية."
        )
    return provider_cls()
