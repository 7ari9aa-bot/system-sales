"""Customer book import/export (CSV).

Import is two-step like Square/Shopify: a dry run reports every row
(would-create / duplicate / error) before anything is written, then the
commit writes row by row through ``create_from_import`` — the same intake
rules as every other door, never a bypass. Export escapes spreadsheet
formula injection: a customer named ``=cmd`` must stay a name.
"""

from __future__ import annotations

import csv
import io
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.contact_norm import ContactNormalizationError, normalize_email, normalize_phone
from app.modules.customers.models import Customer
from app.modules.customers.services.customer import CustomerService
from app.modules.errors import ConflictError, ValidationError

_HEADERS = {
    "name": "name",
    "الاسم": "name",
    "phone": "phone",
    "الهاتف": "phone",
    "رقم الهاتف": "phone",
    "email": "email",
    "البريد": "email",
    "البريد الإلكتروني": "email",
    "tags": "tags",
    "وسوم": "tags",
    "الوسوم": "tags",
}
MAX_IMPORT_ROWS = 2000
MAX_EXPORT_ROWS = 10000


def parse_csv(content: str) -> list[dict]:
    if len(content) > 2_000_000:
        raise ValidationError("ملف الاستيراد أكبر من الحد المسموح (2MB)")
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    if not reader.fieldnames:
        raise ValidationError("الملف فارغ أو بلا عناوين أعمدة")
    mapping = {}
    for raw in reader.fieldnames:
        key = _HEADERS.get((raw or "").strip().lower())
        if key:
            mapping[raw] = key
    if "name" not in mapping.values():
        raise ValidationError("الملف يحتاج عمود name (أو الاسم) على الأقل")
    rows = []
    for raw_row in reader:
        row = {
            mapping[k]: _unescape_cell((v or "").strip())
            for k, v in raw_row.items()
            if k in mapping
        }
        if not any(row.values()):
            continue
        rows.append(row)
        if len(rows) > MAX_IMPORT_ROWS:
            raise ValidationError(f"الحد الأقصى {MAX_IMPORT_ROWS} صف في المرة الواحدة")
    return rows


async def _row_problem(session: AsyncSession, tenant_id: UUID, row: dict) -> str | None:
    if not row.get("name"):
        return "missing_name"
    try:
        phone = normalize_phone(row.get("phone") or None)
        email = normalize_email(row.get("email") or None)
    except ContactNormalizationError:
        return "invalid_contact"
    for column, value in ((Customer.phone, phone), (Customer.email, email)):
        if value:
            clash = (
                await session.execute(
                    select(Customer.id).where(
                        Customer.tenant_id == tenant_id,
                        column == value,
                        Customer.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if clash is not None:
                return "duplicate"
    return None


async def import_customers(
    session: AsyncSession, tenant_id: UUID, content: str, *, dry_run: bool
) -> dict:
    rows = parse_csv(content)
    report = {"total": len(rows), "created": 0, "duplicates": 0, "errors": []}
    seen_phones: set[str] = set()
    for index, row in enumerate(rows, start=2):  # line 1 is the header
        phone_key = (row.get("phone") or "").strip()
        if phone_key and phone_key in seen_phones:
            report["duplicates"] += 1
            continue
        if phone_key:
            seen_phones.add(phone_key)
        problem = await _row_problem(session, tenant_id, row)
        if problem == "duplicate":
            report["duplicates"] += 1
            continue
        if problem:
            report["errors"].append({"line": index, "reason": problem})
            continue
        if dry_run:
            report["created"] += 1
            continue
        try:
            async with session.begin_nested():
                await CustomerService.create_from_import(
                    session,
                    tenant_id,
                    name=row["name"],
                    phone=row.get("phone") or None,
                    email=row.get("email") or None,
                    tags=row.get("tags") or None,
                )
            report["created"] += 1
        except ConflictError:
            report["duplicates"] += 1
        except ContactNormalizationError:
            report["errors"].append({"line": index, "reason": "invalid_contact"})
    return report


def _safe_cell(value: object) -> str:
    """A cell a spreadsheet reads as text, never as a formula.

    Spreadsheets trim leading whitespace before deciding, so the
    check runs on the lstripped value: " =2+5" executed under a
    first-char-only guard. The apostrophe also keeps a +20… phone as
    text instead of a number that loses its plus; ``_unescape_cell``
    reverses exactly this guard on import so our own export
    round-trips.
    """
    text_value = "" if value is None else str(value)
    if text_value.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@", "|"):
        return "'" + text_value
    return text_value


def _unescape_cell(value: str) -> str:
    """Reverse ``_safe_cell``'s apostrophe guard (one layer, only where
    the guard would have been added)."""
    if value[:1] == "'" and value[1:].lstrip(" \t\r\n")[:1] in (
        "=",
        "+",
        "-",
        "@",
        "|",
    ):
        return value[1:]
    return value


async def export_csv(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    segment: str | None = None,
    search: str | None = None,
    include_contacts: bool = True,
) -> str:
    customers = await CustomerService.list_customers(
        session,
        tenant_id,
        segment=segment,
        search=search,
        sort="name_asc",
        limit=MAX_EXPORT_ROWS + 1,
        # The export search must not probe contacts the export itself
        # withholds: substring contact search only with the contacts.
        may_search_contact=include_contacts,
    )
    if len(customers) > MAX_EXPORT_ROWS:
        # Never a silent truncation labelled as the whole book: the
        # merchant narrows the segment/search, as the operations-log
        # export already requires past its cap.
        raise ValidationError(
            f"export exceeds {MAX_EXPORT_ROWS} customers; narrow the segment or search"
        )
    tags_by_customer: dict[str, list[str]] = {}
    # Consent travels with the export: a merchant exporting the book to
    # message it must see, per row, who actually consented — exporting
    # bare phone numbers invited messaging everyone. Latest ledger
    # state per channel/purpose (the profile rows' four), granted only
    # reads "granted"; anything else is honestly not granted.
    consent_by_customer: dict[str, dict[str, str]] = {}
    if customers:
        consent_rows = (
            await session.execute(
                text(
                    """
                    SELECT DISTINCT ON (customer_id, channel, purpose)
                           customer_id, channel, purpose, status
                      FROM consents
                     WHERE tenant_id = :t AND customer_id = ANY(:ids)
                     ORDER BY customer_id, channel, purpose,
                              captured_at DESC, id DESC
                    """
                ),
                {"t": tenant_id, "ids": [c.id for c in customers]},
            )
        ).mappings()
        for r in consent_rows:
            consent_by_customer.setdefault(str(r["customer_id"]), {})[
                f"{r['channel']}:{r['purpose']}"
            ] = r["status"]
    if customers:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT ct.customer_id, t.name FROM customer_tags ct
                    JOIN tags t ON t.id = ct.tag_id AND t.tenant_id = :t
                    WHERE ct.customer_id = ANY(:ids)
                    """
                ),
                {"t": tenant_id, "ids": [c.id for c in customers]},
            )
        ).mappings()
        for r in rows:
            tags_by_customer.setdefault(str(r["customer_id"]), []).append(r["name"])
    out = io.StringIO()
    writer = csv.writer(out)
    consent_columns = [
        ("whatsapp:service_messages", "consent_whatsapp_service"),
        ("whatsapp:marketing", "consent_whatsapp_marketing"),
        ("email:marketing", "consent_email_marketing"),
        ("sms:marketing", "consent_sms_marketing"),
    ]
    writer.writerow(
        [
            "name",
            "phone",
            "email",
            "tags",
            "lifetime_value",
            "is_blocked",
            "created_at",
            *[header for _key, header in consent_columns],
        ]
    )
    for c in customers:
        consents = consent_by_customer.get(str(c.id), {})
        writer.writerow(
            [
                _safe_cell(c.name),
                _safe_cell(c.phone) if include_contacts else "",
                _safe_cell(c.email) if include_contacts else "",
                _safe_cell(",".join(tags_by_customer.get(str(c.id), []))),
                str(c.lifetime_value),
                "true" if c.is_blocked else "false",
                c.created_at.isoformat() if c.created_at else "",
                *[
                    "granted" if consents.get(key) == "granted" else "not_granted"
                    for key, _header in consent_columns
                ],
            ]
        )
    return out.getvalue()
