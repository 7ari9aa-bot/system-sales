"""Website chat (webchat) — connection spec.

No provider, no secrets to verify: connecting mints the tenant's public key
that the embeddable web widget signs its sessions with.
"""

from __future__ import annotations

from typing import Any

from app.modules.platform.channel_specs.base import (
    ConnectionSpec,
    VerifiedChannel,
    or_generate_public_key,
)


class WebchatConnectionSpec(ConnectionSpec):
    name = "webchat"
    display_name = "شات الموقع"
    description = "نافذة محادثة مدمجة في موقعك — بدون أي مزوّد خارجي"
    credential_fields = []
    # No config fields: the key is SERVER-MINTED only. Accepting a caller-
    # chosen key let anyone squat/predict a widget key; rotation is its own
    # endpoint. Existing stored keys keep working (verify preserves the
    # row's own key, passed from stored config by the connect flow).
    config_fields = []
    identity_field = "public_key"
    setup_notes = (
        "المفتاح العام يُولّد على الخادم. انسخ كود التضمين من إعدادات القناة "
        "وحطه في موقعك وهيظهر زر محادثة للزوار، ورسائلهم توصل الإنبوكس."
    )

    async def verify(
        self,
        credentials: dict[str, Any],
        config: dict[str, Any],
        *,
        client: Any = None,
    ) -> VerifiedChannel:
        return VerifiedChannel(
            {"public_key": or_generate_public_key(config)},
            "Website chat",
        )


webchat_connection_spec = WebchatConnectionSpec()
