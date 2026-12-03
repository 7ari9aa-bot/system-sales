"""Durable delivery of account-security email through Resend.

Reset tokens are validated from their hash in Postgres. The encrypted copy is
used only by this worker to retry delivery until expiry or a terminal failure.
"""

from __future__ import annotations

import logging
import uuid
from html import escape as _escape
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx
from sqlalchemy import or_, select, update

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.secrets import get_envelope_store
from app.modules.identity.models import (
    EmailChangeToken,
    EmailVerificationToken,
    InvitationEmail,
    PasswordResetToken,
    User,
)

logger = logging.getLogger(__name__)

_RESEND_EMAILS_URL = "https://api.resend.com/emails"
_MAX_ATTEMPTS = 8
_LEASE_SECONDS = 60

_ARABIC_EMAIL_SHELL = """<!doctype html>
<html lang="ar" dir="rtl">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:24px;background:#f6f6f4;font-family:'Segoe UI',Tahoma,Arial,sans-serif;color:#1c1c1a;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:16px;">
<tr><td style="padding:32px;text-align:right;">
<p style="margin:0 0 8px;font-size:14px;color:#6b6b66;">{brand}</p>
<h1 style="margin:0 0 16px;font-size:22px;line-height:1.6;">{title}</h1>
<p style="margin:0 0 24px;font-size:16px;line-height:1.9;color:#3a3a36;">{intro}</p>
{button_block}
<p style="margin:0;font-size:14px;line-height:1.9;color:#6b6b66;">{note}</p>
<p style="margin:24px 0 0;font-size:12px;line-height:1.8;color:#8a8a84;border-top:1px solid #e6e6e2;padding-top:16px;">هذه رسالة آلية من فهرست ولا تُستقبل عليها ردود. إن لم تكن أنت من طلب هذا، فتجاهل الرسالة ولن يتغير شيء في حسابك.</p>
</td></tr></table>
</body></html>"""


_DEFAULT_BRAND = "فهرست"


def _auth_email_html(
    *,
    title: str,
    intro: str,
    note: str,
    url: str = "",
    button_label: str = "",
    brand: str = _DEFAULT_BRAND,
) -> str:
    """The one Arabic RTL shell every account-security email is rendered in.

    One table with inline styles because mail clients strip <style>. ``dir`` and
    ``lang`` sit on the root so the text aligns from the right before any style
    applies, and the footer states that the message is automatic so nobody
    replies into a mailbox that is never read. ``url`` is optional because an
    alert (a new device, a changed password) asks for no click; when it is given
    the button block is the only element carrying it.
    """
    button_block = ""
    if url and button_label:
        button_block = (
            '<p style="margin:0 0 24px;"><a href="'
            + url
            + '" style="display:inline-block;background:#1c1c1a;color:#ffffff;'
            'text-decoration:none;padding:14px 28px;border-radius:10px;font-size:16px;">'
            + button_label
            + "</a></p>"
        )
    return _ARABIC_EMAIL_SHELL.format(
        brand=brand,
        title=title,
        intro=intro,
        button_block=button_block,
        note=note,
    )


def _plain_body(
    *,
    title: str,
    intro: str,
    note: str = "",
    url: str = "",
    button_label: str = "",
) -> str:
    """The text/plain alternative: same words, link spelled out in full."""
    lines = [title, "", intro]
    if url:
        lines += ["", f"{button_label}: {url}" if button_label else url]
    if note:
        lines += ["", note]
    lines += ["", "هذه رسالة آلية من فهرست ولا تُستقبل عليها ردود."]
    return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class _Delivery:
    id: uuid.UUID
    email: str
    encrypted_token: str
    attempts: int


def invitation_failure_outcome(
    attempts: int, *, retryable: bool, max_attempts: int = _MAX_ATTEMPTS
) -> tuple[bool, timedelta | None]:
    """Decide what a failed invitation send means: terminal, or wait and retry.

    Kept as a pure function so the retry policy is provable without a database.
    A provider refusal that will never succeed (a malformed address, a rejected
    key) is terminal immediately; a transient one backs off exponentially and
    stops after ``max_attempts``, at which point the row is terminal too. The
    invitation itself stays valid for its full seven days either way — the admin
    who created it still holds the raw link.
    """
    if not retryable or attempts >= max_attempts:
        return True, None
    return False, timedelta(seconds=min(60 * (2 ** max(attempts - 1, 0)), 3600))


class EmailDeliveryError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


class ResendEmailSender:
    """Minimal server-side Resend adapter for account recovery messages."""

    def __init__(self, client_factory=httpx.AsyncClient) -> None:
        self._client_factory = client_factory

    async def send_password_reset(
        self, *, delivery_id: uuid.UUID, recipient: str, token: str
    ) -> None:
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            raise EmailDeliveryError("email delivery is not configured", retryable=True)

        reset_url = (
            f"{settings.frontend_public_url.rstrip('/')}/reset-password"
            f"#token={quote(token, safe='')}"
        )
        title = "إعادة تعيين كلمة المرور"
        intro = (
            "وصلنا طلب لإعادة تعيين كلمة المرور الخاصة بحسابك. اضغط الزر أدناه "
            "لاختيار كلمة مرور جديدة."
        )
        button = "اختيار كلمة مرور جديدة"
        note = "الرابط صالح لمدة ساعة واحدة فقط. إن لم تطلب إعادة التعيين فتجاهل هذه الرسالة."
        payload = {
            "from": settings.email_from,
            "to": [recipient],
            "subject": title,
            "html": _auth_email_html(
                title=title, intro=intro, button_label=button, url=reset_url, note=note
            ),
            "text": (
                f"{title}\n\n{intro}\n\n{reset_url}\n\n{note}\n\n"
                "هذه رسالة آلية من فهرست ولا تُستقبل عليها ردود."
            ),
        }
        await self._send(delivery_id=delivery_id, payload=payload)

    async def send_email_verification(
        self, *, delivery_id: uuid.UUID, recipient: str, token: str
    ) -> None:
        """The verification half of the account pre-hijack guard (audit finding 3).

        Same transport, same idempotency discipline as the reset message; only
        the copy and the link differ. The link is what proves inbox control —
        the fact accept_invitation requires of an existing account before it
        will bind a membership to it.
        """
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            raise EmailDeliveryError("email delivery is not configured", retryable=True)

        verify_url = (
            f"{settings.frontend_public_url.rstrip('/')}/verify-email"
            f"#token={quote(token, safe='')}"
        )
        title = "تأكيد البريد الإلكتروني"
        intro = (
            "استخدم الرابط أدناه لتأكيد البريد الإلكتروني لحسابك، وبعد التأكيد "
            "يمكنك تسجيل الدخول واستقبال دعوات مساحة العمل."
        )
        button = "تأكيد بريدي الإلكتروني"
        note = "الرابط صالح لمدة ٢٤ ساعة. إن لم تكن أنت من أنشأ الحساب فتجاهل هذه الرسالة."
        payload = {
            "from": settings.email_from,
            "to": [recipient],
            "subject": title,
            "html": _auth_email_html(
                title=title, intro=intro, button_label=button, url=verify_url, note=note
            ),
            "text": (
                f"{title}\n\n{intro}\n\n{verify_url}\n\n{note}\n\n"
                "هذه رسالة آلية من فهرست ولا تُستقبل عليها ردود."
            ),
        }
        await self._send(delivery_id=delivery_id, payload=payload)

    async def send_receipt(
        self,
        *,
        delivery_id: uuid.UUID,
        recipient: str,
        subject: str,
        html: str,
        text: str,
    ) -> None:
        """Generic transactional send — currently the POS receipt request.

        Same transport and Idempotency-Key discipline as the auth mail; the
        caller owns the copy. The configured gate is re-checked here so the
        adapter can never turn into an unauthenticated send path.
        """
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            raise EmailDeliveryError("email delivery is not configured", retryable=True)
        payload = {
            "from": settings.email_from,
            "to": [recipient],
            "subject": subject,
            "html": html,
            "text": text,
        }
        await self._send(delivery_id=delivery_id, payload=payload)

    async def send_invitation(
        self,
        *,
        delivery_id: uuid.UUID,
        recipient: str,
        token: str,
        workspace_name: str,
        inviter_name: str = "",
        role_label: str = "",
    ) -> None:
        """The invitation the matrix says never existed (row 11.3).

        The workspace name is the brand line, because the recipient is joining
        that workspace, not browsing a generic product page.
        """
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            raise EmailDeliveryError("email delivery is not configured", retryable=True)

        accept_url = (
            f"{settings.frontend_public_url.rstrip('/')}/accept-invitation"
            f"#token={quote(token, safe='')}"
        )
        workspace = _escape(workspace_name)
        title = f"دعوة للانضمام إلى {workspace}"
        invited_by = f"دعاك {_escape(inviter_name)} " if inviter_name else "وصلتك دعوة "
        role = f" بدور {_escape(role_label)}" if role_label else ""
        intro = (
            f"{invited_by}للانضمام إلى {workspace} في فهرست{role}. اضغط الزر أدناه "
            "لقبول الدعوة، وسيُطلب منك إنشاء كلمة مرور إن لم يكن لديك حساب."
        )
        note = (
            "الدعوة صالحة لمدة سبعة أيام. إن لم تكن تتوقع هذه الدعوة فتجاهل الرسالة، "
            "ولن يُنشأ لك أي حساب."
        )
        payload = {
            "from": settings.email_from,
            "to": [recipient],
            "subject": title,
            "html": _auth_email_html(
                title=title,
                intro=intro,
                note=note,
                url=accept_url,
                button_label="قبول الدعوة",
                brand=workspace,
            ),
            "text": _plain_body(
                title=title,
                intro=intro,
                note=note,
                url=accept_url,
                button_label="قبول الدعوة",
            ),
        }
        await self._send(delivery_id=delivery_id, payload=payload)

    async def send_new_device_alert(
        self,
        *,
        delivery_id: uuid.UUID,
        recipient: str,
        device_label: str,
        when_text: str = "",
    ) -> None:
        """Tells the owner a session opened somewhere new, with a way to review it."""
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            raise EmailDeliveryError("email delivery is not configured", retryable=True)

        security_url = f"{settings.frontend_public_url.rstrip('/')}/settings?tab=security"
        device = _escape(device_label)
        when = f" في {_escape(when_text)}" if when_text else ""
        title = "تسجيل دخول من جهاز جديد"
        intro = (
            f"سُجّل الدخول إلى حسابك من جهاز جديد: {device}{when}. إن كنت أنت من سجّل "
            "الدخول فلا حاجة لأي إجراء."
        )
        note = (
            "إن لم تكن أنت، فغيّر كلمة المرور فورًا وأنهِ الجلسات الأخرى من صفحة الأمان "
            "في إعداداتك."
        )
        payload = {
            "from": settings.email_from,
            "to": [recipient],
            "subject": title,
            "html": _auth_email_html(
                title=title,
                intro=intro,
                note=note,
                url=security_url,
                button_label="مراجعة جلساتي",
            ),
            "text": _plain_body(
                title=title,
                intro=intro,
                note=note,
                url=security_url,
                button_label="مراجعة جلساتي",
            ),
        }
        await self._send(delivery_id=delivery_id, payload=payload)

    async def send_password_changed(
        self, *, delivery_id: uuid.UUID, recipient: str
    ) -> None:
        """Confirms a password change the user may not have made."""
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            raise EmailDeliveryError("email delivery is not configured", retryable=True)

        title = "تم تغيير كلمة المرور"
        intro = (
            "تم تغيير كلمة المرور لحسابك، وأُنهيت كل الجلسات الأخرى على الأجهزة "
            "المتبقية. إن كنت أنت من قام بالتغيير فلا حاجة لأي إجراء."
        )
        note = (
            "إن لم تكن أنت، فاستعد حسابك فورًا من صفحة نسيت كلمة المرور، وتواصل معنا "
            "من نفس البريد."
        )
        payload = {
            "from": settings.email_from,
            "to": [recipient],
            "subject": title,
            "html": _auth_email_html(title=title, intro=intro, note=note),
            "text": _plain_body(title=title, intro=intro, note=note),
        }
        await self._send(delivery_id=delivery_id, payload=payload)

    async def send_delivery_failure_notice(
        self,
        *,
        delivery_id: uuid.UUID,
        recipient: str,
        queue_label: str,
        failures: int,
        window_text: str,
    ) -> None:
        """Warns the owner when the queue keeps failing, instead of failing silently."""
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            raise EmailDeliveryError("email delivery is not configured", retryable=True)

        title = "تعذّر إرسال رسائل الحساب"
        intro = (
            f"فشل إرسال {failures} رسالة من نوع {_escape(queue_label)} خلال "
            f"{_escape(window_text)}. الطابور يعيد المحاولة تلقائيًا، لكن استمرار الفشل "
            "يعني أن المستخدمين لا يستلمون روابط التأكيد والاستعادة."
        )
        note = "افحص مفتاح Resend والبريد المرسل الموثّق في إعدادات الخادم."
        payload = {
            "from": settings.email_from,
            "to": [recipient],
            "subject": title,
            "html": _auth_email_html(title=title, intro=intro, note=note),
            "text": _plain_body(title=title, intro=intro, note=note),
        }
        await self._send(delivery_id=delivery_id, payload=payload)

    async def _send(self, *, delivery_id: uuid.UUID, payload: dict) -> None:
        settings = get_settings()
        try:
            async with self._client_factory(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
                response = await client.post(
                    _RESEND_EMAILS_URL,
                    headers={
                        "Authorization": f"Bearer {settings.resend_api_key}",
                        # Retries after a network timeout must not send the
                        # same message more than once.
                        "Idempotency-Key": str(delivery_id),
                    },
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise EmailDeliveryError("resend network error", retryable=True) from exc

        if response.is_success:
            return
        retryable = response.status_code in {408, 409, 425, 429} or response.status_code >= 500
        # Do not persist or log the provider response body; it may echo
        # recipient data or credential-adjacent request details.
        raise EmailDeliveryError(
            f"resend rejected delivery (http {response.status_code})",
            retryable=retryable,
        )


class PasswordResetEmailDelivery:
    """Leased, at-least-once email queue consumer started by SchedulerWorker."""

    @staticmethod
    async def run_once(*, sender: ResendEmailSender | None = None) -> int:
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            return 0

        now = datetime.now(UTC)
        delivery: _Delivery | None = None
        async with SessionLocal() as session:
            async with session.begin():
                # Expired entries retain only a hash and metadata after cleanup.
                await session.execute(
                    update(PasswordResetToken)
                    .where(
                        PasswordResetToken.expires_at <= now,
                        PasswordResetToken.consumed_at.is_(None),
                    )
                    .values(
                        consumed_at=now,
                        encrypted_token="",
                        lease_expires_at=None,
                    )
                )
                candidate = (
                    await session.execute(
                        select(PasswordResetToken, User.email)
                        .join(User, User.id == PasswordResetToken.user_id)
                        .where(
                            User.is_active.is_(True),
                            PasswordResetToken.sent_at.is_(None),
                            PasswordResetToken.consumed_at.is_(None),
                            PasswordResetToken.delivery_failed_at.is_(None),
                            PasswordResetToken.expires_at > now,
                            PasswordResetToken.next_attempt_at <= now,
                            or_(
                                PasswordResetToken.lease_expires_at.is_(None),
                                PasswordResetToken.lease_expires_at <= now,
                            ),
                        )
                        .order_by(PasswordResetToken.requested_at)
                        .with_for_update(of=PasswordResetToken, skip_locked=True)
                        .limit(1)
                    )
                ).one_or_none()
                if candidate is None:
                    await _warn_if_rows_blocked(PasswordResetToken, "password_reset")
                    return 0
                row, email = candidate
                row.attempts += 1
                row.lease_expires_at = now + timedelta(seconds=_LEASE_SECONDS)
                delivery = _Delivery(
                    id=row.id,
                    email=email,
                    encrypted_token=row.encrypted_token,
                    attempts=row.attempts,
                )

        assert delivery is not None
        try:
            token = get_envelope_store().decrypt(delivery.encrypted_token).value
            await (sender or ResendEmailSender()).send_password_reset(
                delivery_id=delivery.id,
                recipient=delivery.email,
                token=token,
            )
        except EmailDeliveryError as exc:
            await PasswordResetEmailDelivery._record_failure(delivery, exc)
            logger.warning(
                "auth.password_reset_email_failed delivery_id=%s reason=%s",
                delivery.id,
                str(exc),
            )
            return 1
        except Exception:  # noqa: BLE001 — keep poller alive on corrupt ciphertext/provider bugs
            await PasswordResetEmailDelivery._record_failure(
                delivery,
                EmailDeliveryError("email delivery internal error", retryable=False),
            )
            logger.exception("auth.password_reset_email_internal_error delivery_id=%s", delivery.id)
            return 1

        finished_at = datetime.now(UTC)
        async with SessionLocal() as session:
            async with session.begin():
                row = (
                    await session.execute(
                        select(PasswordResetToken)
                        .where(PasswordResetToken.id == delivery.id)
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if row is not None:
                    row.sent_at = finished_at
                    row.encrypted_token = ""
                    row.lease_expires_at = None
                    row.last_error = None
        return 1

    @staticmethod
    async def _record_failure(delivery: _Delivery, error: EmailDeliveryError) -> None:
        now = datetime.now(UTC)
        async with SessionLocal() as session:
            async with session.begin():
                row = (
                    await session.execute(
                        select(PasswordResetToken)
                        .where(PasswordResetToken.id == delivery.id)
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if row is None:
                    return
                row.lease_expires_at = None
                row.last_error = str(error)[:255]
                if not error.retryable or row.attempts >= _MAX_ATTEMPTS:
                    row.delivery_failed_at = now
                    row.encrypted_token = ""
                    return
                delay_seconds = min(15 * (2 ** max(row.attempts - 1, 0)), 900)
                row.next_attempt_at = now + timedelta(seconds=delay_seconds)


class EmailVerificationEmailDelivery:
    """Leased delivery for email-verification messages (audit finding 3).

    A structural twin of PasswordResetEmailDelivery over
    ``email_verification_tokens`` — same lease/at-least-once economics, same
    failure bookkeeping, same expiry sweep — kept as an explicit class rather
    than parameterised into the reset worker so each queue's lifecycle stays
    independently readable (and the reset worker's tested behavior is not
    re-plumbed to carry a second table).

    NOTE for operators: like the reset queue, this worker must be registered
    in app/workers/scheduler_worker.py's GLOBAL_SWEEPERS to be polled; the
    registration line ships with the feature (identity module owns the class,
    the scheduler owns the polling loop).
    """

    @staticmethod
    async def run_once(*, sender: ResendEmailSender | None = None) -> int:
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            return 0

        now = datetime.now(UTC)
        delivery: _Delivery | None = None
        async with SessionLocal() as session:
            async with session.begin():
                # Expired verification links are terminal: retain only a hash
                # and metadata after cleanup, exactly like the reset queue.
                await session.execute(
                    update(EmailVerificationToken)
                    .where(
                        EmailVerificationToken.expires_at <= now,
                        EmailVerificationToken.consumed_at.is_(None),
                    )
                    .values(
                        consumed_at=now,
                        encrypted_token="",
                        lease_expires_at=None,
                    )
                )
                candidate = (
                    await session.execute(
                        select(EmailVerificationToken, User.email)
                        .join(User, User.id == EmailVerificationToken.user_id)
                        .where(
                            User.is_active.is_(True),
                            EmailVerificationToken.sent_at.is_(None),
                            EmailVerificationToken.consumed_at.is_(None),
                            EmailVerificationToken.delivery_failed_at.is_(None),
                            EmailVerificationToken.expires_at > now,
                            EmailVerificationToken.next_attempt_at <= now,
                            or_(
                                EmailVerificationToken.lease_expires_at.is_(None),
                                EmailVerificationToken.lease_expires_at <= now,
                            ),
                        )
                        .order_by(EmailVerificationToken.requested_at)
                        .with_for_update(of=EmailVerificationToken, skip_locked=True)
                        .limit(1)
                    )
                ).one_or_none()
                if candidate is None:
                    await _warn_if_rows_blocked(EmailVerificationToken, "email_verification")
                    return 0
                row, email = candidate
                row.attempts += 1
                row.lease_expires_at = now + timedelta(seconds=_LEASE_SECONDS)
                delivery = _Delivery(
                    id=row.id,
                    email=email,
                    encrypted_token=row.encrypted_token,
                    attempts=row.attempts,
                )

        assert delivery is not None
        try:
            token = get_envelope_store().decrypt(delivery.encrypted_token).value
            await (sender or ResendEmailSender()).send_email_verification(
                delivery_id=delivery.id,
                recipient=delivery.email,
                token=token,
            )
        except EmailDeliveryError as exc:
            await _record_token_delivery_failure(EmailVerificationToken, delivery, exc)
            logger.warning(
                "auth.email_verification_failed delivery_id=%s reason=%s",
                delivery.id,
                str(exc),
            )
            return 1
        except Exception:  # noqa: BLE001 — keep poller alive on corrupt ciphertext/provider bugs
            await _record_token_delivery_failure(
                EmailVerificationToken,
                delivery,
                EmailDeliveryError("email delivery internal error", retryable=False),
            )
            logger.exception("auth.email_verification_internal_error delivery_id=%s", delivery.id)
            return 1

        finished_at = datetime.now(UTC)
        async with SessionLocal() as session:
            async with session.begin():
                row = (
                    await session.execute(
                        select(EmailVerificationToken)
                        .where(EmailVerificationToken.id == delivery.id)
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if row is not None:
                    row.sent_at = finished_at
                    row.encrypted_token = ""
                    row.lease_expires_at = None
                    row.last_error = None
        return 1



_blocked_log_at: dict[str, datetime] = {}


async def _warn_if_rows_blocked(model, label: str) -> None:
    """Explain an empty claim instead of returning 0 in silence.

    A sweeper that finds no candidate looks identical whether the queue is empty
    or every row is stuck behind a lease, a backoff or a failed state. Once a
    minute, and only when waiting rows exist, say how many and what holds them.
    """
    now = datetime.now(UTC)
    last = _blocked_log_at.get(label)
    if last is not None and (now - last).total_seconds() < 60:
        return
    _blocked_log_at[label] = now
    async with SessionLocal() as session:
        rows = (
            await session.execute(
                select(
                    model.next_attempt_at,
                    model.lease_expires_at,
                    model.attempts,
                    model.last_error,
                )
                .where(
                    model.consumed_at.is_(None),
                    model.delivery_failed_at.is_(None),
                    model.sent_at.is_(None),
                    model.expires_at > now,
                )
                .limit(5)
            )
        ).all()
    if not rows:
        return
    logger.warning(
        "auth.%s_queue_blocked waiting=%s sample=%s",
        label,
        len(rows),
        [
            {
                "next": r[0].isoformat() if r[0] else None,
                "lease": r[1].isoformat() if r[1] else None,
                "attempts": r[2],
                "error": (r[3] or "")[:120],
            }
            for r in rows
        ],
    )

async def _record_token_delivery_failure(
    model: type[PasswordResetToken] | type[EmailVerificationToken],
    delivery: _Delivery,
    error: EmailDeliveryError,
) -> None:
    """Book a failed attempt for a token-email queue row (shared by both workers).

    Extracted from PasswordResetEmailDelivery so the verification worker gets
    IDENTICAL retry economics: non-retryable errors (or exhausted attempts)
    fail the delivery terminally and drop the encrypted copy; retryable ones
    back off exponentially, capped at 15 minutes.
    """
    now = datetime.now(UTC)
    async with SessionLocal() as session:
        async with session.begin():
            row = (
                await session.execute(
                    select(model).where(model.id == delivery.id).with_for_update()
                )
            ).scalar_one_or_none()
            if row is None:
                return
            row.lease_expires_at = None
            row.last_error = str(error)[:255]
            if not error.retryable or row.attempts >= _MAX_ATTEMPTS:
                row.delivery_failed_at = now
                row.encrypted_token = ""
                return
            delay_seconds = min(15 * (2 ** max(row.attempts - 1, 0)), 900)
            row.next_attempt_at = now + timedelta(seconds=delay_seconds)


    async def send_email_change_confirm(
        self, *, delivery_id: uuid.UUID, recipient: str, token: str, side: str
    ) -> None:
        """One half of an address change: the old inbox is told it is leaving,
        the new inbox is told it is arriving. Both carry the same link shape."""
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            raise EmailDeliveryError("email delivery is not configured", retryable=True)

        url = (
            f"{settings.frontend_public_url.rstrip('/')}/confirm-email-change"
            f"#token={quote(token, safe='')}"
        )
        if side == "new":
            title = "تأكيد عنوان البريد الجديد"
            intro = (
                "طُلب تغيير عنوان البريد الإلكتروني لحسابك إلى هذا العنوان. "
                "اضغط الزر لتأكيد أن هذا الصندوق لك."
            )
            button = "أؤكد هذا العنوان"
        else:
            title = "تأكيد نقل الحساب من هذا العنوان"
            intro = (
                "طُلب نقل حسابك إلى عنوان بريد آخر. اضغط الزر لتأكيد أنك أنت من طلب النقل. "
                "إن لم تكن أنت، فتجاهل الرسالة وغيّر كلمة مرورك."
            )
            button = "أؤكد طلب النقل"
        note = "الرابط صالح ٢٤ ساعة، ويُطبَّق التغيير بعد تأكيد العنوانين معًا."
        payload = {
            "from": settings.email_from,
            "to": [recipient],
            "subject": title,
            "html": _auth_email_html(
                title=title, intro=intro, note=note, url=url, button_label=button
            ),
            "text": _plain_body(title=title, intro=intro, note=note, url=url),
        }
        await self._send(delivery_id=delivery_id, payload=payload)


class EmailChangeEmailDelivery:
    """Leased consumer for the two links of an address change.

    One row per inbox, so the worker sends each side independently: a bounce on
    the new address must not stop the old address from being told.
    """

    @staticmethod
    async def run_once(*, sender: ResendEmailSender | None = None) -> int:
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            return 0

        now = datetime.now(UTC)
        async with SessionLocal() as session:
            async with session.begin():
                await session.execute(
                    update(EmailChangeToken)
                    .where(
                        EmailChangeToken.expires_at <= now,
                        EmailChangeToken.consumed_at.is_(None),
                    )
                    .values(consumed_at=now, encrypted_token="", lease_expires_at=None)
                )
                candidate = (
                    await session.execute(
                        select(EmailChangeToken)
                        .where(
                            EmailChangeToken.sent_at.is_(None),
                            EmailChangeToken.consumed_at.is_(None),
                            EmailChangeToken.delivery_failed_at.is_(None),
                            EmailChangeToken.expires_at > now,
                            EmailChangeToken.next_attempt_at <= now,
                            or_(
                                EmailChangeToken.lease_expires_at.is_(None),
                                EmailChangeToken.lease_expires_at <= now,
                            ),
                        )
                        .order_by(EmailChangeToken.requested_at)
                        .with_for_update(of=EmailChangeToken, skip_locked=True)
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if candidate is None:
                    return 0
                row = candidate
                row.attempts += 1
                row.lease_expires_at = now + timedelta(seconds=_LEASE_SECONDS)
                delivery_id = row.id
                side = row.side
                recipient = row.new_email if side == "new" else None
                encrypted = row.encrypted_token
                attempts = row.attempts

        if recipient is None:
            # The old side is addressed to the CURRENT address, read at send
            # time so a change to it since the request still reaches a mailbox.
            async with SessionLocal() as session:
                current = (
                    await session.execute(
                        select(User.email)
                        .join(EmailChangeToken, EmailChangeToken.user_id == User.id)
                        .where(EmailChangeToken.id == delivery_id)
                    )
                ).scalar_one_or_none()
            recipient = current or ""
        if not recipient:
            return 1

        try:
            token = get_envelope_store().decrypt(encrypted).value
            await (sender or ResendEmailSender()).send_email_change_confirm(
                delivery_id=delivery_id, recipient=recipient, token=token, side=side
            )
        except EmailDeliveryError as exc:
            async with SessionLocal() as session:
                async with session.begin():
                    await session.execute(
                        update(EmailChangeToken)
                        .where(EmailChangeToken.id == delivery_id)
                        .values(
                            last_error=str(exc)[:255],
                            next_attempt_at=datetime.now(UTC)
                            + timedelta(seconds=min(60 * (2**attempts), 3600)),
                            delivery_failed_at=None if exc.retryable else datetime.now(UTC),
                            lease_expires_at=None,
                        )
                    )
            logger.warning("email change delivery failed: %s", exc)
            return 1

        async with SessionLocal() as session:
            async with session.begin():
                await session.execute(
                    update(EmailChangeToken)
                    .where(EmailChangeToken.id == delivery_id)
                    .values(sent_at=datetime.now(UTC), lease_expires_at=None)
                )
        return 1


class InvitationEmailDelivery:
    """Leased consumer for the invitation message the matrix expected (row I-01).

    A structural twin of EmailChangeEmailDelivery: same lease, same
    Idempotency-Key, same rule that the raw token is cleared from the row the
    moment delivery succeeds or becomes terminal. The row is the only place the
    raw token exists, so clearing it is what keeps a delivered invitation from
    remaining a readable key in a backup.
    """

    @staticmethod
    async def run_once(*, sender: ResendEmailSender | None = None) -> int:
        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            # Nothing is dropped: rows stay pending and go out once the owner
            # configures a sender, because the invitation's own expiry is what
            # decides whether it is still worth sending.
            return 0

        now = datetime.now(UTC)
        delivery: _Delivery | None = None
        workspace_name = ""
        inviter_name = ""
        role_label = ""
        async with SessionLocal() as session:
            async with session.begin():
                # An invitation that expired before it was ever delivered is not
                # worth sending: accept_invitation would refuse the link. Clear
                # the ciphertext and mark it terminal so the queue drains.
                await session.execute(
                    update(InvitationEmail)
                    .where(
                        InvitationEmail.expires_at <= now,
                        InvitationEmail.sent_at.is_(None),
                    )
                    .values(
                        encrypted_token="",
                        delivery_failed_at=now,
                        last_error="expired before delivery",
                        lease_expires_at=None,
                    )
                )
                candidate = (
                    await session.execute(
                        select(InvitationEmail)
                        .where(
                            InvitationEmail.sent_at.is_(None),
                            InvitationEmail.delivery_failed_at.is_(None),
                            InvitationEmail.expires_at > now,
                            InvitationEmail.next_attempt_at <= now,
                            or_(
                                InvitationEmail.lease_expires_at.is_(None),
                                InvitationEmail.lease_expires_at <= now,
                            ),
                        )
                        .order_by(InvitationEmail.requested_at)
                        .with_for_update(of=InvitationEmail, skip_locked=True)
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if candidate is None:
                    return 0
                row = candidate
                row.attempts += 1
                row.lease_expires_at = now + timedelta(seconds=_LEASE_SECONDS)
                delivery = _Delivery(
                    id=row.id,
                    email=row.recipient,
                    encrypted_token=row.encrypted_token,
                    attempts=row.attempts,
                )
                workspace_name = row.workspace_name
                inviter_name = row.inviter_name or ""
                role_label = row.role_label or ""

        assert delivery is not None
        try:
            token = get_envelope_store().decrypt(delivery.encrypted_token).value
            await (sender or ResendEmailSender()).send_invitation(
                delivery_id=delivery.id,
                recipient=delivery.email,
                token=token,
                workspace_name=workspace_name,
                inviter_name=inviter_name,
                role_label=role_label,
            )
        except EmailDeliveryError as exc:
            await InvitationEmailDelivery._record_failure(delivery, exc)
            logger.warning(
                "auth.invitation_email_failed delivery_id=%s reason=%s",
                delivery.id,
                str(exc),
            )
            return 1
        except Exception:  # noqa: BLE001 — keep the poller alive on corrupt ciphertext/provider bugs
            await InvitationEmailDelivery._record_failure(
                delivery,
                EmailDeliveryError("email delivery internal error", retryable=False),
            )
            logger.exception("auth.invitation_email_internal_error delivery_id=%s", delivery.id)
            return 1

        async with SessionLocal() as session:
            async with session.begin():
                await session.execute(
                    update(InvitationEmail)
                    .where(InvitationEmail.id == delivery.id)
                    .values(
                        sent_at=datetime.now(UTC),
                        delivery_failed_at=None,
                        encrypted_token="",
                        lease_expires_at=None,
                        last_error=None,
                    )
                )
        return 1

    @staticmethod
    async def _record_failure(delivery: _Delivery, error: EmailDeliveryError) -> None:
        terminal, retry_in = invitation_failure_outcome(
            delivery.attempts, retryable=error.retryable
        )
        finished_at = datetime.now(UTC)
        values: dict = {
            "last_error": str(error)[:255],
            "lease_expires_at": None,
        }
        if terminal:
            values["delivery_failed_at"] = finished_at
            values["encrypted_token"] = ""
        else:
            assert retry_in is not None
            values["next_attempt_at"] = finished_at + retry_in
        async with SessionLocal() as session:
            async with session.begin():
                await session.execute(
                    update(InvitationEmail)
                    .where(InvitationEmail.id == delivery.id)
                    .values(**values)
                )
