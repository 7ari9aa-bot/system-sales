"""Notifications-layer round — failing-first tests (gaps 4, 1, 7, 8, 9, 10, 11,
12, 13, 14, 15, 17, 18, 20, 5, 6).

Every test here failed on the base commit (``59658967``) before the fix and
must pass after it. The tests pin behaviour, not implementation: a producer
that fires, a turned-off event that does not, quiet hours holding delivery,
digest batching, masters gating, Arabic copy, and the push path up to the
storage boundary (no device-token table exists yet — see
``app/modules/notifications/push_tokens.py`` for the migration spec).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.service import CatalogService
from app.modules.customers.service import CustomerService
from app.modules.identity.models import Role, TenantUser, User
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.notifications.digest import NotificationDigest
from app.modules.notifications.service import (
    NotificationPreferencesService,
    NotificationService,
    format_money_ar,
)
from app.modules.orders.service import OrderService
from app.modules.platform.models import Notification

# ---------------------------------------------------------------- helpers ---


async def _rows(
    db: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, kind: str
) -> list[Notification]:
    return list(
        (
            await db.execute(
                select(Notification).where(
                    Notification.tenant_id == tenant_id,
                    Notification.user_id == user_id,
                    Notification.kind == kind,
                )
            )
        )
        .scalars()
        .all()
    )


async def _staged_outbox_types(db: AsyncSession, tenant_id: uuid.UUID) -> list[str]:
    """EXTERNAL delivery events staged (email/push).

    ``notification.created``/``notification.updated`` are excluded: since
    Review Team 1 the in-app row always announces itself for the live bell,
    regardless of the external gates — these tests pin the external gating,
    and the announce contract has its own tests
    (``test_review1_channels_notifications.py``).
    """
    return list(
        (
            await db.execute(
                text(
                    "SELECT payload->>'event_type' AS event_type "
                    "FROM outbox_events "
                    "WHERE meta->>'tenant_id' = :tid "
                    "  AND meta->>'producer' = 'notifications' "
                    "  AND payload->>'event_type' NOT IN "
                    "      ('notification.created', 'notification.updated')"
                ),
                {"tid": str(tenant_id)},
            )
        )
        .scalars()
        .all()
    )


async def _enable_channels(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    email_master: bool = True,
    push_master: bool = True,
    person_email: bool = True,
    person_push: bool = True,
    digest_mode: str = "realtime",
) -> None:
    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService

    svc = SettingsService(db, tenant_id)
    await svc.set("notifications.email_enabled", email_master, scope=Scope.TENANT)
    await svc.set("notifications.push_enabled", push_master, scope=Scope.TENANT)
    await svc.set("notifications.digest_mode", digest_mode, scope=Scope.TENANT)
    await NotificationPreferencesService.update(
        db, tenant_id, user_id, email_enabled=person_email, push_enabled=person_push
    )
    await db.flush()


async def _manager(db: AsyncSession, tenant_id: uuid.UUID) -> User:
    role = (await db.execute(select(Role).where(Role.code == "manager"))).scalar_one()
    user = User(
        email=f"manager-{uuid.uuid4().hex[:8]}@test.local",
        password_hash="x",
        full_name="Test Manager",
    )
    db.add(user)
    await db.flush()
    db.add(TenantUser(tenant_id=tenant_id, user_id=user.id, role_id=role.id))
    await db.flush()
    return user


async def _warehouse(db: AsyncSession, tenant_id: uuid.UUID) -> Warehouse:
    warehouse = Warehouse(
        tenant_id=tenant_id,
        name="Order WH",
        code=f"WH-{uuid.uuid4().hex[:6].upper()}",
    )
    db.add(warehouse)
    await db.flush()
    return warehouse


async def _customer_and_variant(db: AsyncSession, tenant_id: uuid.UUID, stock: int = 10):
    customer = await CustomerService.get_or_create_by_identity(
        db,
        tenant_id,
        "whatsapp",
        f"wa-{uuid.uuid4().hex[:10]}",
        name="Test Buyer",
        phone=f"+2010{uuid.uuid4().hex[:8]}",
    )
    wh = await _warehouse(db, tenant_id)
    product = await CatalogService.create_product(
        db, tenant_id, title="Widget", slug=f"w-{uuid.uuid4().hex[:10]}"
    )
    await CatalogService.update_product(db, tenant_id, product.id, status="active")
    variant = await CatalogService.add_variant(
        db, tenant_id, product.id, sku=f"WGT-{uuid.uuid4().hex[:6].upper()}", price="25.50"
    )
    await InventoryService.move(
        db, tenant_id, variant.id, wh.id, direction="in", quantity=stock, reason="purchase"
    )
    return customer, variant, wh


async def _paid_order(db: AsyncSession, tenant_id: uuid.UUID):
    customer, variant, _wh = await _customer_and_variant(db, tenant_id, stock=6)
    order = await OrderService.create_order(
        db, tenant_id, customer.id, [{"variant_id": variant.id, "quantity": 1}]
    )
    payment = await OrderService.add_payment(db, tenant_id, order.id, method="card", amount="25.50")
    await db.flush()
    return order, payment


# ------------------------------------------------- gap 4: gating in create ---


async def test_create_stages_nothing_when_masters_off(db, tenant_ctx) -> None:
    tenant_id, user_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    # Masters default ON now; this case is about the OFF state, so set it.
    await _enable_channels(db, tenant_id, user_id, email_master=False, push_master=False)
    await NotificationService.create(
        db, tenant_id, user_id, kind="order_received", title="t", body="b"
    )
    await db.flush()
    assert await _rows(db, tenant_id, user_id, "order_received")
    assert await _staged_outbox_types(db, tenant_id) == []


async def test_create_stages_email_and_push_when_both_gates_open(db, tenant_ctx) -> None:
    tenant_id, user_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await _enable_channels(db, tenant_id, user_id)
    await NotificationService.create(
        db, tenant_id, user_id, kind="order_received", title="t", body="b"
    )
    await db.flush()
    staged = await _staged_outbox_types(db, tenant_id)
    assert "notification.email" in staged
    assert "notification.push" in staged


async def test_create_stages_nothing_when_person_turns_channel_off(db, tenant_ctx) -> None:
    tenant_id, user_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await _enable_channels(db, tenant_id, user_id, person_email=False, person_push=False)
    await NotificationService.create(
        db, tenant_id, user_id, kind="order_received", title="t", body="b"
    )
    await db.flush()
    assert await _staged_outbox_types(db, tenant_id) == []


async def test_create_holds_delivery_in_quiet_hours(db, tenant_ctx) -> None:
    tenant_id, user_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await _enable_channels(db, tenant_id, user_id)
    await NotificationPreferencesService.update(
        db, tenant_id, user_id, quiet_start="00:00", quiet_end="23:59"
    )
    await db.flush()
    await NotificationService.create(
        db, tenant_id, user_id, kind="order_received", title="t", body="b"
    )
    await db.flush()
    # The bell row still lands (it is the silent record); email/push are held.
    assert await _rows(db, tenant_id, user_id, "order_received")
    assert await _staged_outbox_types(db, tenant_id) == []
    pending = list(
        (
            await db.execute(
                select(NotificationDigest).where(
                    NotificationDigest.tenant_id == tenant_id,
                    NotificationDigest.user_id == user_id,
                    NotificationDigest.status == "pending",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(pending) == 1


async def test_create_batches_when_digest_mode_is_hourly(db, tenant_ctx) -> None:
    tenant_id, user_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await _enable_channels(db, tenant_id, user_id, digest_mode="hourly")
    for i in range(3):
        await NotificationService.create(
            db, tenant_id, user_id, kind="order_received", title="t", body=f"b{i}"
        )
    await db.flush()
    assert await _staged_outbox_types(db, tenant_id) == []
    pending = list(
        (
            await db.execute(
                select(NotificationDigest).where(
                    NotificationDigest.tenant_id == tenant_id,
                    NotificationDigest.user_id == user_id,
                    NotificationDigest.status == "pending",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(pending) == 1
    assert pending[0].count == 3


async def test_dispatch_is_create_with_the_same_gating(db, tenant_ctx) -> None:
    tenant_id, user_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await _enable_channels(db, tenant_id, user_id)
    await NotificationService.dispatch(
        db, tenant_id, user_id, kind="order_received", title="t", body="b"
    )
    await db.flush()
    assert "notification.email" in await _staged_outbox_types(db, tenant_id)


# ------------------------------------------------- gaps 13/14: digest sender ---


async def test_digest_sender_delivers_a_due_hourly_digest(db, tenant_ctx) -> None:
    tenant_id, user_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await _enable_channels(db, tenant_id, user_id, digest_mode="hourly")
    await NotificationService.create(
        db, tenant_id, user_id, kind="order_received", title="t", body="b"
    )
    await db.flush()
    result = await NotificationService.send_due_digests(db, tenant_id, force=True, now=None)
    await db.flush()
    assert result["sent"] == 1
    assert "notification.email" in await _staged_outbox_types(db, tenant_id)
    delivered = list(
        (
            await db.execute(
                select(NotificationDigest).where(
                    NotificationDigest.tenant_id == tenant_id,
                    NotificationDigest.status == "delivered",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(delivered) == 1


async def test_digest_sender_holds_when_quiet(db, tenant_ctx) -> None:
    tenant_id, user_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await _enable_channels(db, tenant_id, user_id, digest_mode="hourly")
    await NotificationPreferencesService.update(
        db, tenant_id, user_id, quiet_start="00:00", quiet_end="23:59"
    )
    await db.flush()
    await NotificationService.create(
        db, tenant_id, user_id, kind="order_received", title="t", body="b"
    )
    await db.flush()
    result = await NotificationService.send_due_digests(db, tenant_id, force=True)
    assert result["sent"] == 0
    assert result["skipped_quiet"] == 1


# ------------------------------------------------- recipients: notify_roles ---


async def test_notify_roles_reaches_owners_and_managers(db, tenant_ctx) -> None:
    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    manager = await _manager(db, tenant_id)
    created = await NotificationService.notify_roles(
        db,
        tenant_id,
        roles=("owner", "manager"),
        kind="refund_issued",
        title="Refund issued",
        title_ar="تم رد المبلغ",
        body="Refund of 10 issued.",
        body_ar="تم رد مبلغ 10.",
        dedup_key=f"refund-issued-test-{uuid.uuid4().hex[:8]}",
    )
    await db.flush()
    assert {str(r.user_id) for r in created} == {str(owner_id), str(manager.id)}
    for uid in (owner_id, manager.id):
        rows = await _rows(db, tenant_id, uid, "refund_issued")
        assert rows and rows[0].title_ar == "تم رد المبلغ"


async def test_notify_roles_dedups_on_repeat(db, tenant_ctx) -> None:
    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    key = f"dedup-test-{uuid.uuid4().hex[:8]}"
    first = await NotificationService.notify_roles(
        db, tenant_id, roles=("owner",), kind="x", title="t", body="b", dedup_key=key
    )
    second = await NotificationService.notify_roles(
        db, tenant_id, roles=("owner",), kind="x", title="t", body="b", dedup_key=key
    )
    await db.flush()
    assert len(first) == 1 and len(second) == 1
    assert first[0].id == second[0].id
    assert len(await _rows(db, tenant_id, owner_id, "x")) == 1


# ------------------------------------------------- gap 1: new inbox message ---


async def test_new_message_aggregates_per_conversation(db, tenant_ctx) -> None:
    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    conv = uuid.uuid4()
    await NotificationService.notify_new_message(
        db,
        tenant_id,
        conversation_id=conv,
        channel="whatsapp",
        customer_name="أم أحمد",
        preview="عندكم المقاس ده؟",
    )
    await NotificationService.notify_new_message(
        db,
        tenant_id,
        conversation_id=conv,
        channel="whatsapp",
        customer_name="أم أحمد",
        preview="طيب والسعر؟",
    )
    await db.flush()
    rows = await _rows(db, tenant_id, owner_id, "new_message")
    assert len(rows) == 1
    assert rows[0].payload["count"] == 2
    assert "أم أحمد" in (rows[0].body_ar or "")
    assert "2" in (rows[0].body_ar or "")
    assert rows[0].title_ar and "واتساب" in rows[0].title_ar


async def test_new_message_starts_a_new_row_after_read(db, tenant_ctx) -> None:
    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    conv = uuid.uuid4()
    await NotificationService.notify_new_message(
        db,
        tenant_id,
        conversation_id=conv,
        channel="instagram",
        customer_name="ليلى",
        preview="hello",
    )
    await db.flush()
    rows = await _rows(db, tenant_id, owner_id, "new_message")
    await NotificationService.mark_read(db, tenant_id, owner_id, rows[0].id)
    await NotificationService.notify_new_message(
        db,
        tenant_id,
        conversation_id=conv,
        channel="instagram",
        customer_name="ليلى",
        preview="again",
    )
    await db.flush()
    assert len(await _rows(db, tenant_id, owner_id, "new_message")) == 2


# ------------------------------------------------- gap 18: Arabic copy ---


def test_money_formats_in_egp_and_sar() -> None:
    assert format_money_ar(Decimal("450.00"), "EGP") == "450.00 ج.م"
    assert format_money_ar(Decimal("120.5"), "SAR") == "120.50 ر.س"
    assert format_money_ar(Decimal("10"), "USD") == "10.00 دولار"


async def test_order_received_carries_arabic_copy(db, tenant_ctx) -> None:
    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    customer, variant, _wh = await _customer_and_variant(db, tenant_id, stock=10)
    order = await OrderService.create_order(
        db, tenant_id, customer.id, [{"variant_id": variant.id, "quantity": 2}]
    )
    await db.flush()
    rows = await _rows(db, tenant_id, owner_id, "order_received")
    assert len(rows) == 1
    assert rows[0].title_ar and order.number in rows[0].title_ar
    assert rows[0].body_ar and order.number in rows[0].body_ar
    assert "51.00" in (rows[0].body_ar or "")
    assert "ج.م" in (rows[0].body_ar or "") or "EGP" in (rows[0].body_ar or "")


async def test_order_received_does_not_fire_when_turned_off(db, tenant_ctx) -> None:
    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService

    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await SettingsService(db, tenant_id).set(
        "notifications.order_received", False, scope=Scope.TENANT
    )
    await db.flush()
    customer, variant, _wh = await _customer_and_variant(db, tenant_id, stock=10)
    await OrderService.create_order(
        db, tenant_id, customer.id, [{"variant_id": variant.id, "quantity": 1}]
    )
    await db.flush()
    assert await _rows(db, tenant_id, owner_id, "order_received") == []


# ------------------------------------------------- gap 9: order status change ---


async def test_status_change_notifies_confirmed_and_delivered(db, tenant_ctx) -> None:
    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    order, _payment = await _paid_order(db, tenant_id)
    await db.flush()
    confirmed = await _rows(db, tenant_id, owner_id, "order_status_changed")
    assert len(confirmed) == 1
    assert confirmed[0].payload["to_status"] == "confirmed"
    assert "تم تأكيد" in (confirmed[0].body_ar or "")

    await OrderService.change_status(db, tenant_id, order.id, "processing")
    await OrderService.change_status(db, tenant_id, order.id, "shipped")
    await OrderService.change_status(db, tenant_id, order.id, "delivered")
    await db.flush()
    delivered = [
        r
        for r in await _rows(db, tenant_id, owner_id, "order_status_changed")
        if r.payload["to_status"] == "delivered"
    ]
    assert len(delivered) == 1
    assert "تم تسليم" in (delivered[0].body_ar or "")
    ready = [
        r
        for r in await _rows(db, tenant_id, owner_id, "order_status_changed")
        if r.payload["to_status"] == "processing"
    ]
    assert len(ready) == 1
    assert "تجهيز" in (ready[0].body_ar or "")


# ------------------------------------------------- gap 8: refund issued ---


async def test_refund_issued_notifies_owners_and_managers(db, tenant_ctx) -> None:
    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    manager = await _manager(db, tenant_id)
    order, payment = await _paid_order(db, tenant_id)
    await OrderService.register_refund(
        db, tenant_id, order.id, payment.id, amount=10, reason="damaged item"
    )
    await db.flush()
    for uid in (owner_id, manager.id):
        rows = await _rows(db, tenant_id, uid, "refund_issued")
        assert len(rows) == 1
        assert order.number in (rows[0].body_ar or "")
        assert "10" in (rows[0].body_ar or "")
        assert rows[0].title_ar


# ------------------------------------------------- gap 10: new customer ---


async def test_new_customer_notifies_owner(db, tenant_ctx) -> None:
    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await CustomerService.create_customer(db, tenant_id, name="عميلة جديدة", phone="+201234567890")
    await db.flush()
    rows = await _rows(db, tenant_id, owner_id, "new_customer")
    assert len(rows) == 1
    assert "عميلة جديدة" in (rows[0].body_ar or "")
    assert rows[0].title_ar


# ------------------------------------------------- gap 11: member joined ---


async def test_member_joined_notifies_owners(db, tenant_ctx) -> None:
    from app.modules.identity.services.tenant import TenantService

    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    invitation = await TenantService.invite(
        db,
        tenant_id=tenant_id,
        email=f"staff-{uuid.uuid4().hex[:8]}@test.local",
        role_code="staff",
        invited_by=owner_id,
        inviter_role_code="owner",
    )
    user, _inv = await TenantService.accept_invitation(
        db,
        token=invitation._raw_token,
        password="strong-password-1",
        full_name="New Staff",
    )
    await db.flush()
    rows = await _rows(db, tenant_id, owner_id, "member_joined")
    assert len(rows) == 1
    assert "New Staff" in (rows[0].body_ar or "")
    assert rows[0].title_ar


# ------------------------------------------------- gap 12: daily sales summary ---


async def test_daily_summary_skips_a_day_with_no_orders(db, tenant_ctx) -> None:
    from app.workers.scheduler_worker import _handle_daily_sales_summary

    result = await _handle_daily_sales_summary(db, tenant_ctx.tenant_id, {})
    assert result["orders"] == 0
    assert result["notifications"] == 0
    assert await _rows(db, tenant_ctx.tenant_id, tenant_ctx.user.id, "daily_sales_summary") == []


async def test_daily_summary_notifies_owners_with_todays_totals(db, tenant_ctx) -> None:
    from app.workers.scheduler_worker import _handle_daily_sales_summary

    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await _paid_order(db, tenant_id)
    await db.flush()
    result = await _handle_daily_sales_summary(db, tenant_id, {})
    await db.flush()
    assert result["orders"] == 1
    assert result["notifications"] == 1
    rows = await _rows(db, tenant_id, owner_id, "daily_sales_summary")
    assert len(rows) == 1
    assert "25.50" in (rows[0].body_ar or "")
    assert rows[0].title_ar
    # Second run the same day dedups — one summary per day.
    again = await _handle_daily_sales_summary(db, tenant_id, {})
    assert again["notifications"] == 0


# ------------------------------------------------- gap 7: return copy ---


def test_return_copy_is_plain_arabic() -> None:
    from app.modules.pos.service import return_notification_copy

    title, title_ar, body, body_ar = return_notification_copy(
        kind="return_requested",
        order_number="ORD-123",
        amount_ar="150.00 ج.م",
        item_count=2,
    )
    assert "ORD-123" in title_ar and "150.00" in body_ar and "ج.م" in body_ar
    assert "return" not in body_ar.lower()
    title2, title_ar2, _b, body_ar2 = return_notification_copy(
        kind="return_approved",
        order_number="ORD-123",
        amount_ar="150.00 ج.م",
        item_count=2,
    )
    assert "وافق" in title_ar2 or "تمت الموافقة" in body_ar2


# ------------------------------------------------- gap 17: automation notify ---


async def test_automation_notify_reaches_owners_visibly(db, tenant_ctx) -> None:
    from app.modules.automation.service import WorkflowService

    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    # The engine routes notify steps through the notifications module with a
    # user — the row must be visible in the owner's bell, not user_id NULL.
    await WorkflowService._notify_step(
        db,
        tenant_id,
        message="خصم الجمعة جاهز",
        subject="تنبيه سير العمل",
        execution_id=uuid.uuid4(),
        step_index=0,
        user_id=None,
    )
    await db.flush()
    rows = await _rows(db, tenant_id, owner_id, "automation_notify")
    assert len(rows) == 1
    assert rows[0].user_id == owner_id
    assert "خصم الجمعة جاهز" in (rows[0].body or "")


# ------------------------------------------------- gap 5/6: push tokens ---


async def test_push_token_registration_reports_missing_storage(db, tenant_ctx) -> None:
    from app.modules.notifications.push_tokens import (
        PushTokenStorageUnavailable,
        register_push_token,
    )

    with pytest.raises(PushTokenStorageUnavailable):
        await register_push_token(
            db,
            tenant_ctx.tenant_id,
            tenant_ctx.user.id,
            token="device-token-abc",
            platform="web",
        )


async def test_push_token_validation_rejects_blank_token(db, tenant_ctx) -> None:
    from app.core.errors import ValidationError
    from app.modules.notifications.push_tokens import register_push_token

    with pytest.raises(ValidationError):
        await register_push_token(
            db,
            tenant_ctx.tenant_id,
            tenant_ctx.user.id,
            token="   ",
            platform="web",
        )
    with pytest.raises(ValidationError):
        await register_push_token(
            db,
            tenant_ctx.tenant_id,
            tenant_ctx.user.id,
            token="x",
            platform="carrier-pigeon",
        )


async def test_delivery_worker_sends_push_when_a_token_exists(db, tenant_ctx) -> None:
    from types import SimpleNamespace

    from app.modules.notifications.providers import FakePushProvider
    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService
    from app.workers.notification_delivery_worker import NotificationDeliveryWorker

    tenant_id, user = tenant_ctx.tenant_id, tenant_ctx.user
    await SettingsService(db, tenant_id).set("notifications.push_enabled", True, scope=Scope.TENANT)
    await NotificationPreferencesService.update(db, tenant_id, user.id, push_enabled=True)
    await db.flush()

    async def _tokens(tid, uid):
        return ["device-token-abc"] if str(uid) == str(user.id) else []

    import json as _json
    from datetime import UTC, datetime

    from app.core.events.schemas import build_envelope, serialize

    envelope = build_envelope(
        "notification.push",
        tenant_id=tenant_id,
        aggregate_type="notification",
        aggregate_id=uuid.uuid4(),
        payload={"title": "Hello", "body": "World", "user_id": str(user.id)},
        occurred_at=datetime.now(UTC),
    )
    fields = serialize(envelope)
    event = SimpleNamespace(
        id=uuid.uuid4().hex,
        stream="notification.events",
        payload=_json.loads(fields["payload"]),
        meta=_json.loads(fields["meta"]),
    )

    async def _checker(tid, key):
        from app.core.settings_read import setting_bool

        return await setting_bool(db, tid, key)

    fake = FakePushProvider()
    worker = NotificationDeliveryWorker(
        bus=None, push_provider=fake, settings_checker=_checker, token_resolver=_tokens
    )
    await worker.handle(event)
    assert len(fake.sent) == 1
    assert fake.sent[0]["token"] == "device-token-abc"


# ------------------------------------------------- sound registry keys ---


def test_sound_registry_keys_have_the_required_defaults() -> None:
    from app.modules.settings.registry import Scope, get_definition

    assert get_definition("notifications.sound.whatsapp").default == "whatsapp-bubble"
    assert get_definition("notifications.sound.messenger").default == "messenger-ding"
    assert get_definition("notifications.sound.instagram").default == "instagram-ping"
    assert get_definition("notifications.sound.enabled").default is True
    assert get_definition("notifications.sound.repeat_urgent").default is False
    # Frontend contract: the picker saves per-user via single-key
    # PUT /settings/{key} with {scope: "user", scope_id: user.id} — the
    # keys must allow USER scope or the picker would read/save store-wide.
    for key in (
        "notifications.sound.whatsapp",
        "notifications.sound.messenger",
        "notifications.sound.instagram",
        "notifications.sound.enabled",
        "notifications.sound.repeat_urgent",
    ):
        assert get_definition(key).scopes == (Scope.TENANT, Scope.USER)


async def test_sound_keys_resolve_for_a_tenant(db, tenant_ctx) -> None:
    from app.core.settings_read import resolve_setting

    assert (
        await resolve_setting(db, tenant_ctx.tenant_id, "notifications.sound.whatsapp")
        == "whatsapp-bubble"
    )


async def test_per_user_sound_pick_wins_over_the_workspace_one(db, tenant_ctx) -> None:
    from app.modules.notifications.push_tokens import resolve_push_sound
    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService

    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await SettingsService(db, tenant_id).set(
        "notifications.sound.whatsapp",
        "my-tone",
        scope=Scope.USER,
        scope_id=owner_id,
    )
    await db.flush()
    tone, _repeat = await resolve_push_sound(db, tenant_id, channel="whatsapp", user_id=owner_id)
    assert tone == "my-tone"
    # Another user (and the workspace read) still get the default.
    tone2, _ = await resolve_push_sound(db, tenant_id, channel="whatsapp")
    assert tone2 == "whatsapp-bubble"


async def test_channel_without_a_tone_gets_no_sound(db, tenant_ctx) -> None:
    from app.modules.notifications.push_tokens import resolve_push_sound

    # telegram / webchat have no tone key: the client falls back to its
    # shared chime (same as the frontend does for an unmapped
    # payload.channel) instead of playing another channel's tone.
    assert await resolve_push_sound(db, tenant_ctx.tenant_id, channel="telegram") == (None, False)


async def test_new_message_row_stamps_payload_channel(db, tenant_ctx) -> None:
    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    conv = uuid.uuid4()
    await NotificationService.notify_new_message(
        db,
        tenant_id,
        conversation_id=conv,
        channel="whatsapp",
        customer_name="أم أحمد",
        preview="السلام عليكم",
    )
    await db.flush()
    rows = await _rows(db, tenant_id, owner_id, "new_message")
    assert len(rows) == 1
    # Frontend contract: the worker resolves the tone from payload.channel.
    assert rows[0].payload["channel"] == "whatsapp"


async def test_non_channel_event_leaves_payload_channel_unset(db, tenant_ctx) -> None:
    tenant_id, owner_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    customer, variant, _wh = await _customer_and_variant(db, tenant_id, stock=10)
    await OrderService.create_order(
        db, tenant_id, customer.id, [{"variant_id": variant.id, "quantity": 1}]
    )
    await db.flush()
    rows = await _rows(db, tenant_id, owner_id, "order_received")
    assert len(rows) == 1
    # No channel → the frontend plays the shared chime.
    assert "channel" not in (rows[0].payload or {})


# ------------------------------------------------- gap 20: platform rename ---


async def test_platform_queue_is_no_longer_called_notification_service(db) -> None:
    from app.modules.platform.service import NotificationQueue

    assert NotificationQueue is not None
    import app.modules.platform.service as platform_service

    assert not hasattr(platform_service, "NotificationService")


async def test_a_routing_db_failure_does_not_poison_the_callers_transaction(
    db: AsyncSession, tenant_ctx, monkeypatch
) -> None:
    """Best-effort routing must be savepoint-isolated: a DB error while staging
    the email used to be swallowed with the session left in a failed state, so
    the sale/return that produced the bell died on its next flush anyway."""
    tenant_id, user_id = tenant_ctx.tenant_id, tenant_ctx.user.id
    await _enable_channels(db, tenant_id, user_id)

    async def _broken_email(session, *_args, **_kwargs):
        await session.execute(text("SELECT * FROM table_that_does_not_exist_xyz"))

    monkeypatch.setattr(NotificationService, "_send_email", staticmethod(_broken_email))
    notif = await NotificationService.create(
        db, tenant_id, user_id, kind="order_received", body="x", dedup_key="poison-check"
    )
    assert notif.id is not None
    # The caller's transaction is still usable and the bell row is really there.
    await db.flush()
    assert len(await _rows(db, tenant_id, user_id, "order_received")) == 1
