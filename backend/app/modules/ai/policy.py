"""Spec §43 — AI provider data governance: which providers/models may receive data.

This is a **DATA-EGRESS decision, not an authorization decision**. Authorization
asks "may this user/tenant perform the action?" (see ``require_permission`` and
``EntitlementService``). This service asks a different question: *given that the
action is already authorized, is this tenant allowed to send THIS classified
payload to THIS provider/model at all?* A caller must apply both.

Everything here is expressed by the ``AIProviderPolicy`` model and nothing more:
one row per ``(tenant_id, provider)`` (unique constraint), carrying

- ``status``               — ``allowed`` | ``denied`` (the provider switch),
- ``allowed_models``       — a JSONB allow-list; empty means "any model",
- ``pii_redaction_required`` — the provider may only be used after PII redaction,
- ``data_classification``  — the most sensitive class this provider is cleared for,
- ``notes``                — free text for humans.

Precedence (highest first), documented because it is the whole point:

1. An **explicit deny** (``status == "denied"``) wins over everything — including
   a model that appears in ``allowed_models``. Deny always beats allow.
2. A non-empty ``allowed_models`` allow-list: a model not listed is denied.
3. Classification clearance: data classified above the provider's
   ``data_classification`` is denied (see ``_CLASSIFICATION_ORDER``).
4. Otherwise the call is allowed, and ``redact_required`` mirrors the policy's
   ``pii_redaction_required`` flag.

**Fail-open is the documented house default** for capabilities (see
``EntitlementService.can``: "unknown capabilities are allowed by default").
The same applies here: a provider with **no** policy row is allowed, because
shipping enforcement must not silently cut off every tenant that has not been
given a policy yet. Turning a provider off is an explicit, auditable act.

The service never commits — it flushes inside the caller's transaction.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError
from app.modules.ai.models import AIProviderPolicy

# Ordered data-classification ladder. A provider policy declares the most
# sensitive class it is cleared to receive; anything above it is denied.
# Unknown tokens are deliberately *unranked*: they cannot be compared, so the
# classification check is skipped rather than guessed (fail-open, per house
# default) — an operator who wants strictness uses one of these values.
_CLASSIFICATION_ORDER: dict[str, int] = {
    "public": 0,
    "internal": 1,
    "confidential": 2,
    "restricted": 3,
}

POLICY_STATUSES = frozenset({"allowed", "denied"})

# §43 "Classify" — the payload decides its own class. A prompt that carries
# direct identifiers is ``restricted``; anything else is treated as ordinary
# tenant business data (``internal``).
#
# The detector is deliberately *structural*, not "any long digit run": the
# previous phone pattern (``\d[\d\s\-()]{7,}\d``) matched ISO dates
# (``2026-12-19``), timestamps, UUID fragments, epoch seconds and price
# lists, so every ordinary assistant turn — whose context always carries
# dates and figures — classified ``restricted`` and was blocked above an
# ``internal``-cleared provider (production voice, 2026-12-19: five turns,
# five egress blocks, no answer spoken). A date is not a phone number.
# What stays restricted is what actually identifies a person or an account:
# an email, a phone in a real EG/SA/international shape, a Luhn-valid card,
# an Egyptian national ID with a valid birth-date/governorate structure, a
# Saudi ID/iqama with a valid checksum, an EG/SA IBAN, or an ID number
# named as one in context. The SAME detector backs classification and
# redaction (``redact_pii_text``), so the two can never drift apart again:
# redaction downgrades exactly what classification flagged, and masks
# nothing else (dates and figures survive for the model).
_DIGIT_TRANSLATION = {
    **{ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")},  # Arabic-Indic
    **{ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")},  # Eastern Arabic
}

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IBAN_RE = re.compile(r"\bEG\d{2}(?:[ ]?\d{4}){6}[ ]?\d\b|\bSA\d{2}(?:[ ]?\d{4}){5}[ ]?\d{2}\b")
# Phone shapes for the markets FIHRIST serves (Egypt, Saudi Arabia) plus
# explicit international form. Separators are the ones people actually
# type; a bare digit run must match a national numbering plan exactly.
_PHONE_RES = (
    # Egypt mobile: 01[0125] + 8, optionally +20 / 0020 / 20 prefixed.
    re.compile(r"(?<!\d)(?:(?:\+20|0020|20)[ .-]?)?\(?01[0125]\)?(?:[ .-]?\d){8}(?!\d)"),
    # Saudi mobile: 05 + 8, optionally +966 / 00966 / 966 prefixed
    # (the trunk 0 drops after the country code: +966 5x ...).
    re.compile(r"(?<!\d)(?:\+966|00966|966)[ .-]?5(?:[ .-]?\d){8}(?!\d)"),
    re.compile(r"(?<!\d)\(?05\)?(?:[ .-]?\d){8}(?!\d)"),
    # Egypt landline: Cairo 02 + 8; Alexandria 03 + 7; other areas 0xx + 7.
    re.compile(r"(?<!\d)02(?:[ .-]?\d){8}(?!\d)"),
    re.compile(r"(?<!\d)0(?:3|[4-9]\d)(?:[ .-]?\d){7}(?!\d)"),
    # Saudi landline: 01[1-7] + 7.
    re.compile(r"(?<!\d)01[1-7](?:[ .-]?\d){7}(?!\d)"),
    # Explicit international: a leading + is the signal a bare number
    # never carries; 7-15 digits total (E.164), grouped as typed.
    re.compile(r"(?<![\d+])\+[1-9]\d{0,2}(?:[ .-]?\(?\d{2,4}\)?){2,4}(?!\d)"),
    # North-American grouped form (3-3-4): phone-shaped, date-safe.
    re.compile(r"(?<!\d)(?:\(\d{3}\)[ .-]?|\d{3}[ .-])\d{3}[ .-]\d{4}(?!\d)"),
)
# Card candidates: contiguous 13-19, 4-grouped, or Amex 4-6-5. Shape alone
# is not enough — the Luhn check below decides, so order numbers and
# figure lists that merely look long stay internal.
_CARD_RE = re.compile(
    r"(?<!\d)(?:\d{13,19}|\d{4}(?:[ .-]\d{4}){2,3}(?:[ .-]\d{1,4})?"
    r"|\d{4}[ .-]\d{6}[ .-]\d{5})(?!\d)"
)
_EG_NATIONAL_ID_RE = re.compile(r"(?<!\d)[23]\d{13}(?!\d)")
_SA_ID_RE = re.compile(r"(?<!\d)[12]\d{9}(?!\d)")
# An ID number named as one: context is what makes a bare 9-14 digit run
# an identifier rather than an order/epoch/figure.
_ID_CONTEXT_RE = re.compile(
    r"(?:national[ ]?id|identity[ ]?card|passport|iqama|"
    r"الرقم القومي|رقم الهوية|الهوية الوطنية|بطاقة الهوية|الإقامة|جواز السفر)"
    r"[^\d]{0,24}(\d{9,14})(?!\d)",
    re.IGNORECASE,
)
# A person's name / postal address is PII exactly like a phone, but it has
# no checksum or numbering plan — the LABEL is the structure. The system
# itself stamps "اسم العميل: …" into the customer-agent context and tool
# results carry "customer_name"/"shipping_address" keys, so a detector
# that only knew emails/phones classified those payloads "internal" and
# they left raw even under a redaction policy (the name/address egress
# hole). Labelled values redact to end-of-line / closing quote; an
# unlabelled name in free prose remains undetectable by regex and is NOT
# claimed otherwise.
_LABELLED_PII_RES = (
    (
        re.compile(
            r"(?:اسم العميل|اسم المستلم|customer[_ ]?name|recipient[_ ]?name|full[_ ]?name)"
            r"\s*[:=]\s*([^\n,;]{2,80})",
            re.IGNORECASE,
        ),
        "[REDACTED_NAME]",
    ),
    (
        re.compile(
            r"(?:عنوان الشحن|عنوان التوصيل|العنوان|shipping[_ ]?address"
            r"|delivery[_ ]?address|address)"
            r"\s*[:=]\s*([^\n;]{4,160})",
            re.IGNORECASE,
        ),
        "[REDACTED_ADDRESS]",
    ),
    # JSON tool-result shape: {"customer_name": "…", "shipping_address": {…}}
    (
        re.compile(
            r'"(?:customer_name|recipient_name|full_name)"\s*:\s*"([^"]{2,80})"',
            re.IGNORECASE,
        ),
        "[REDACTED_NAME]",
    ),
    (
        re.compile(
            r'"(?:shipping_address|delivery_address|address|line1|line2)"\s*:\s*"([^"]{4,160})"',
            re.IGNORECASE,
        ),
        "[REDACTED_ADDRESS]",
    ),
)
_EG_GOVERNORATES = frozenset(
    {
        1,
        2,
        3,
        4,
        11,
        12,
        13,
        14,
        15,
        16,
        17,
        18,
        19,
        21,
        22,
        23,
        24,
        25,
        26,
        27,
        28,
        29,
        31,
        32,
        33,
        34,
        35,
        88,
    }
)


def _luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _eg_national_id_valid(digits: str) -> bool:
    """14 digits: century, YYMMDD birth date, governorate, serial, check."""
    if len(digits) != 14 or digits[0] not in "23":
        return False
    year = (1900 if digits[0] == "2" else 2000) + int(digits[1:3])
    month, day = int(digits[3:5]), int(digits[5:7])
    if not 1 <= month <= 12:
        return False
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    days_in_month = (31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    if not 1 <= day <= days_in_month[month - 1]:
        return False
    return int(digits[7:9]) in _EG_GOVERNORATES


def _pii_spans(text: str) -> list[tuple[int, int, str]]:
    """Every direct-identifier span in ``text`` as (start, end, label).

    Digit scripts are normalised 1:1 (Arabic-Indic/Eastern digits map to
    ASCII at the same offsets), so spans index the original text and
    redaction masks exactly what classification saw.
    """
    normalised = text.translate(_DIGIT_TRANSLATION)
    spans: list[tuple[int, int, str]] = []

    def add(start: int, end: int, label: str) -> None:
        spans.append((start, end, label))

    for match in _EMAIL_RE.finditer(normalised):
        add(match.start(), match.end(), "[REDACTED_EMAIL]")
    for match in _IBAN_RE.finditer(normalised):
        add(match.start(), match.end(), "[REDACTED_IBAN]")
    for pattern in _PHONE_RES:
        for match in pattern.finditer(normalised):
            digits = re.sub(r"\D", "", match.group(0))
            if 7 <= len(digits) <= 15:
                add(match.start(), match.end(), "[REDACTED_PHONE]")
    for match in _CARD_RE.finditer(normalised):
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn_valid(digits):
            add(match.start(), match.end(), "[REDACTED_CARD]")
    for match in _EG_NATIONAL_ID_RE.finditer(normalised):
        if _eg_national_id_valid(match.group(0)):
            add(match.start(), match.end(), "[REDACTED_ID]")
    for match in _SA_ID_RE.finditer(normalised):
        if _luhn_valid(match.group(0)):
            add(match.start(), match.end(), "[REDACTED_ID]")
    for match in _ID_CONTEXT_RE.finditer(normalised):
        add(match.start(1), match.end(1), "[REDACTED_ID]")
    for pattern, label in _LABELLED_PII_RES:
        for match in pattern.finditer(normalised):
            value = match.group(1).strip()
            # A placeholder / already-redacted value is not PII.
            if value and not value.startswith("[REDACTED"):
                add(match.start(1), match.end(1), label)

    # Resolve overlaps: earliest start wins, longest span breaks ties, so
    # a card that also parses as a phone is masked once, whole.
    spans.sort(key=lambda span: (span[0], -(span[1] - span[0])))
    resolved: list[tuple[int, int, str]] = []
    covered_until = -1
    for start, end, label in spans:
        if start >= covered_until:
            resolved.append((start, end, label))
            covered_until = end
    return resolved


def contains_restricted_pii(text: str) -> bool:
    """Whether ``text`` carries a direct identifier (see detector above)."""
    return bool(_pii_spans(text))


def redact_pii_text(text: str) -> str:
    """Mask every direct identifier in ``text``; leave the rest intact."""
    spans = _pii_spans(text)
    if not spans:
        return text
    pieces: list[str] = []
    cursor = 0
    for start, end, label in spans:
        pieces.append(text[cursor:start])
        pieces.append(label)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def classify_data(payload) -> str:
    """Classify what is about to leave the tenant boundary (§43).

    Accepts the provider message list (``[{"role", "content"}]``), a list of
    plain strings (the embedding path), or a single string. Content and
    tool-call arguments are both scanned: both leave the process.
    """
    if isinstance(payload, str):
        texts = [payload]
    elif isinstance(payload, list):
        texts = []
        contains_media = False
        for item in payload:
            if isinstance(item, str):
                texts.append(item)
            elif isinstance(item, dict):
                # Tool-call arguments leave the process too: an identifier
                # the model echoed into a call is egress exactly like one
                # in content, and redaction masks it on the same terms.
                for call in item.get("tool_calls") or []:
                    if isinstance(call, dict):
                        function = call.get("function") or {}
                        arguments = function.get("arguments")
                        if isinstance(arguments, str):
                            texts.append(arguments)
                content = item.get("content")
                if isinstance(content, str):
                    texts.append(content)
                elif isinstance(content, list):
                    for part in content:
                        if not isinstance(part, dict):
                            continue
                        media_types = {"image_url", "input_audio", "audio_url", "video_url"}
                        if part.get("type") in media_types:
                            contains_media = True
                        if part.get("type") == "text" and isinstance(part.get("text"), str):
                            texts.append(part["text"])
        # Media cannot be redacted by the text redactor (spoken PII / text in
        # images). Classify it at the most sensitive level; policies requiring
        # redaction are enforced separately as a hard block below.
        if contains_media:
            return "restricted"
    else:  # pragma: no cover - defensive
        return "internal"
    joined = "\n".join(texts)
    return "restricted" if contains_restricted_pii(joined) else "internal"


def _region_matches(residency: str, region: str) -> bool:
    """Does a provider region satisfy the declared residency?

    Substring match both ways so "eu" matches "eu-west-1" and "Frankfurt
    (eu-central-1)" — residency tokens are operator-declared, provider
    regions are configuration strings; a strict equality check would deny on
    formatting noise and teach nobody anything.
    """
    r = residency.strip().lower()
    g = region.strip().lower()
    return bool(r) and bool(g) and (r in g or g in r)


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    """Outcome of a §43 data-egress evaluation.

    ``policy_id`` is None when no policy row applied (the fail-open case), so a
    caller can tell "allowed because a policy said so" apart from "allowed
    because there is no policy".
    """

    allowed: bool
    reason: str
    redact_required: bool
    policy_id: uuid.UUID | None


def _level(value: str | None) -> int | None:
    """Rank a classification token, or None when it is not on the ladder."""
    if not value:
        return None
    return _CLASSIFICATION_ORDER.get(value.strip().lower())


def decide(
    policy: AIProviderPolicy | None,
    *,
    provider: str,
    model: str | None,
    data_class: str | None,
    region: str | None = None,
) -> PolicyDecision:
    """Pure precedence function — no session, so it is directly testable.

    ``AIProviderPolicyService.evaluate`` loads the row and delegates here. Kept
    module-level (not a method) precisely so the precedence rules can be pinned
    without a database. ``region`` is where the resolved model actually runs
    (from the model config's ``region`` key); it is only consulted when the
    policy declares a residency.
    """
    if policy is None:
        # No policy row: ordinary business data flows (shipping enforcement
        # must not cut off tenants who were never given a policy), but a
        # RESTRICTED payload — direct identifiers incl. labelled
        # name/address — is redacted before it leaves. Absence of a policy
        # is not consent to export raw PII; redaction is the fail-closed
        # default for the PII half, availability for the rest. After
        # redaction the payload re-classifies internal and this same
        # branch allows it.
        if (
            _level(data_class) is not None
            and _level(data_class) > _CLASSIFICATION_ORDER["internal"]
        ):
            return PolicyDecision(
                allowed=False,
                reason=(
                    f"no policy for provider '{provider}'; restricted data "
                    "is redacted by default before egress"
                ),
                redact_required=True,
                policy_id=None,
            )
        return PolicyDecision(
            allowed=True,
            reason=f"no policy for provider '{provider}'; allowed by default",
            redact_required=False,
            policy_id=None,
        )

    # 1. Explicit deny beats any allow, including a listed model.
    if policy.status == "denied":
        return PolicyDecision(
            allowed=False,
            reason=f"provider '{provider}' is explicitly denied by policy",
            redact_required=False,
            policy_id=policy.id,
        )

    # 2. Model allow-list. Empty list ⇒ any model permitted.
    allowed_models = list(policy.allowed_models or [])
    if allowed_models and model is not None and model not in allowed_models:
        return PolicyDecision(
            allowed=False,
            reason=(
                f"model '{model}' is not in provider '{provider}' allowed_models "
                f"{sorted(allowed_models)}"
            ),
            redact_required=False,
            policy_id=policy.id,
        )

    # 3. §43 Data residency: a declared residency is a hard constraint, and
    # an unknown provider region fails CLOSED — "we don't know where this
    # runs" is not the same as "it runs inside the residency you declared".
    residency = (getattr(policy, "data_residency", None) or "").strip()
    if residency:
        if not (region or "").strip():
            return PolicyDecision(
                allowed=False,
                reason=(
                    f"data residency '{residency}' declared but provider '{provider}' "
                    "region is unknown — configure the model config's 'region'"
                ),
                redact_required=False,
                policy_id=policy.id,
            )
        if not _region_matches(residency, region or ""):
            return PolicyDecision(
                allowed=False,
                reason=(
                    f"data residency '{residency}' violated: provider '{provider}' "
                    f"runs in region '{region}'"
                ),
                redact_required=False,
                policy_id=policy.id,
            )

    # 4. Classification clearance. Only enforced when both sides are ranked.
    # A clearance denial ALWAYS carries a redaction demand: the gateway's
    # order is Classify -> Redact -> Apply policy, so a payload that is
    # only above clearance because of maskable identifiers gets redacted
    # and re-evaluated at its downgraded class instead of being blocked
    # outright. ``pii_redaction_required`` governs payloads the provider
    # is ALREADY cleared for; it was never a licence to block an ordinary
    # turn whose context (tool results, history, the shop snapshot)
    # happens to carry a customer phone. Masking sends strictly LESS
    # data than the clearance allows — the identifier never leaves — so
    # demanding it here protects PII without silencing the assistant
    # (production voice 2026-12-19: internal clearance, redaction not
    # required, every real question blocked restricted>internal even
    # after the redaction downgrade shipped for mandatory-redaction
    # policies). Hard denials above (explicit deny, model allow-list,
    # residency) do not carry it — redaction cannot cure those, and the
    # caller must see the real refusal. If the payload is still above
    # clearance after redaction (unmaskable media, business data above a
    # public clearance), the re-evaluation denies.
    data_level = _level(data_class)
    # An unranked clearance token (typo, legacy value) fails CLOSED to
    # "internal" instead of skipping the check: a policy row exists, so
    # someone meant to govern this provider — guessing "cleared for
    # everything" from an unreadable value is the wrong guess.
    cleared_level = _level(policy.data_classification)
    if cleared_level is None and (policy.data_classification or "").strip():
        cleared_level = _CLASSIFICATION_ORDER["internal"]
    if data_level is not None and cleared_level is not None and data_level > cleared_level:
        return PolicyDecision(
            allowed=False,
            reason=(
                f"data class '{data_class}' exceeds provider '{provider}' clearance "
                f"'{policy.data_classification}'"
            ),
            redact_required=True,
            policy_id=policy.id,
        )

    # 5. Allowed by policy; redaction is whatever the policy demands.
    return PolicyDecision(
        allowed=True,
        reason=f"provider '{provider}' allowed by policy",
        redact_required=bool(policy.pii_redaction_required),
        policy_id=policy.id,
    )


class AIProviderPolicyService:
    """Read/decide/write the tenant's §43 provider policies."""

    @staticmethod
    async def evaluate(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        provider: str,
        model: str | None = None,
        data_class: str | None = None,
        region: str | None = None,
    ) -> PolicyDecision:
        """Decide whether ``data_class``-classified data may go to ``provider``.

        **Absent policy ⇒ allowed** (fail-open; see module docstring). An
        explicit deny always wins over any allow. This is a data-egress
        decision, NOT an authorization decision: it does not check user
        permissions, entitlements or budgets. ``region`` is consulted only
        when the policy declares a data residency.
        """
        policy = (
            await session.execute(
                select(AIProviderPolicy).where(
                    AIProviderPolicy.tenant_id == tenant_id,
                    AIProviderPolicy.provider == provider,
                )
            )
        ).scalar_one_or_none()
        return decide(policy, provider=provider, model=model, data_class=data_class, region=region)

    @staticmethod
    async def list_policies(session: AsyncSession, tenant_id: uuid.UUID) -> list[AIProviderPolicy]:
        """Every provider policy for the tenant, provider-name ordered."""
        rows = (
            await session.execute(
                select(AIProviderPolicy)
                .where(AIProviderPolicy.tenant_id == tenant_id)
                .order_by(AIProviderPolicy.provider.asc())
            )
        ).scalars()
        return list(rows.all())

    @staticmethod
    async def upsert(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        provider: str,
        status: str = "allowed",
        allowed_models: list[str] | None = None,
        pii_redaction_required: bool = False,
        data_classification: str = "internal",
        notes: str | None = None,
        data_residency: str | None = None,
        retention_terms: str | None = None,
    ) -> AIProviderPolicy:
        """Create or replace the ``(tenant_id, provider)`` policy row."""
        if status not in POLICY_STATUSES:
            raise ValidationError(
                f"invalid policy status: {status}",
                details={"allowed": sorted(POLICY_STATUSES)},
            )
        if not provider:
            raise ValidationError("provider is required")

        policy = (
            await session.execute(
                select(AIProviderPolicy).where(
                    AIProviderPolicy.tenant_id == tenant_id,
                    AIProviderPolicy.provider == provider,
                )
            )
        ).scalar_one_or_none()
        if policy is None:
            policy = AIProviderPolicy(tenant_id=tenant_id, provider=provider)
            session.add(policy)

        policy.status = status
        policy.allowed_models = list(allowed_models or [])
        policy.pii_redaction_required = pii_redaction_required
        policy.data_classification = data_classification
        policy.data_residency = (data_residency or "").strip() or None
        policy.retention_terms = (retention_terms or "").strip() or None
        policy.notes = notes
        await session.flush()
        return policy
