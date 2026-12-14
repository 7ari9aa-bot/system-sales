"""Response models for the Brand Marketing workspace/screens/control
routes. Typed core fields (money stays string), extra keys allowed so
a service addition never silently drops from the wire."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class ProfileOut(_Out):
    status: str
    store_name: str | None = None
    profile: dict[str, Any] = {}
    autonomy_level: int = 0
    activated_at: str | None = None


class PlanItemOut(_Out):
    id: str
    spec_id: str | None = None
    product_id: str | None = None
    channel: str
    account_id: str | None = None
    scheduled_at: str
    status: str
    note: str | None = None


class WeekPlanOut(_Out):
    id: str
    week_start: str
    status: str
    items: list[PlanItemOut] = []


class WorkspaceOut(_Out):
    mode: str
    profile: ProfileOut | None = None
    readiness: dict[str, Any] | None = None
    queue_count: int
    week_plan: WeekPlanOut | None = None


class ProfileWrapOut(_Out):
    profile: ProfileOut | None = None


class WeekPlanWrapOut(_Out):
    week_plan: WeekPlanOut


class PlanDecisionOut(_Out):
    id: str
    status: str


class SpecOut(_Out):
    spec_id: str
    status: str
    revision: int
    spec_hash: str
    compile_hash: str | None = None
    product_id: str | None = None
    valid_until: str
    spec: dict[str, Any] = {}
    preview: dict[str, Any] | None = None
    updated_at: str | None = None


class QueueOut(_Out):
    items: list[SpecOut] = []


class ScheduleOut(_Out):
    publish_record_id: str
    status: str
    scheduled_at: str


class CardOut(_Out):
    kind: str
    title: str


class ChatOut(_Out):
    body: str
    cards: list[dict[str, Any]] = []


class ChatThreadOut(_Out):
    id: str
    title: str = ""
    title_source: str = "auto"
    status: str = "active"
    context: dict[str, Any] = {}
    message_count: int = 0
    last_message_at: str | None = None
    last_message_preview: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ChatThreadListOut(_Out):
    threads: list[ChatThreadOut] = []
    mode: str = "shadow"
    brain_configured: bool = False


class ChatMessageOut(_Out):
    id: str
    thread_id: str | None = None
    sequence_no: int | None = None
    role: str
    body: str
    status: str = "completed"
    cards: list[dict[str, Any]] = []
    context: dict[str, Any] = {}
    provenance: dict[str, Any] = {}
    created_at: str | None = None


class ChatMessageListOut(_Out):
    thread: ChatThreadOut
    messages: list[ChatMessageOut] = []


class ChatSendOut(_Out):
    thread: ChatThreadOut
    thread_id: str
    merchant_message: ChatMessageOut
    assistant_message: ChatMessageOut
    body: str
    cards: list[dict[str, Any]] = []
    provenance: dict[str, Any] = {}
    context: dict[str, Any] = {}
    replayed: bool = False


class ControlStatusOut(_Out):
    mode: str = "off"
    status: str
    queue_count: int
    autonomy_level: int
    assistant_allowed: list[str] = []
    assistant_forbidden: list[str] = []
    card: dict[str, Any] = {}


class ControlLookupOut(_Out):
    found: bool
    result: dict[str, Any] | None = None


class ControlActionOut(_Out):
    action: str
    allowed: bool
    card: dict[str, Any] | None = None


class AssetOut(_Out):
    id: str
    kind: str
    title: str | None = None
    storage_ref: str | None = None
    rights_status: str
    check_status: str
    usage_count: int = 0


class LibraryOut(_Out):
    assets: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    templates: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    total: int = 0
    limit: int = 100
    offset: int = 0
    has_more: bool = False
    has_any: bool = False
    truncated: bool = False
    filters: dict[str, Any] = {}
    empty: bool = False


class ConstitutionOut(_Out):
    id: str
    version: int
    status: str
    layers: list[dict[str, Any]] = []
    golden_set: list[dict[str, Any]] = []
    created_by: str


class BrandBrainOut(_Out):
    constitution: ConstitutionOut | None = None
    versions: list[dict[str, Any]] = []
    knowledge_layers: list[str] = []
    unconfirmed_inferred: list[dict[str, Any]] = []
    system_profile: dict[str, Any] | None = None
    feedback_ledger: list[dict[str, Any]] = []
    empty: bool = False


class FeedbackOut(_Out):
    id: str
    spec_id: str | None = None
    kind: str
    reason: str | None = None
    actor_kind: str
    actor_id: str


class CostOut(_Out):
    # Null when a filter (channel) cannot honestly attribute cost.
    accepted_posts: int | None = None
    model_calls: int | None = None
    priced_calls: int | None = None
    unpriced_calls: int | None = None
    total_cost_usd: str | None = None
    cost_per_accepted_post_usd: str | None = None
    note: str | None = None


class InsightsOut(_Out):
    publish_counts: dict[str, int] = {}
    published_or_verified: int = 0
    scheduled: int = 0
    ambiguous: int = 0
    recent_publishes: list[dict[str, Any]] = []
    plan_item_counts: dict[str, int] = {}
    experiments: list[dict[str, Any]] = []
    trust_ledger: list[dict[str, Any]] = []
    refused_actions: int | None = 0
    cost: CostOut
    scope_note: str
    empty: bool = False


class ExperimentOut(_Out):
    id: str
    name: str
    hypothesis: str
    metric: str
    status: str
    result: dict[str, Any] = {}
    created_by: str


class AccountsOut(_Out):
    channels: list[dict[str, Any]] = []
    profile_status: str
    store_name: str | None = None
    autonomy: dict[str, Any] = {}
    assistant_grants: dict[str, bool] = {}
    assistant_forbidden: list[str] = []


class GrantOut(_Out):
    capability: str
    granted: bool


class AutonomyOut(_Out):
    level: int
    code: str
    label_ar: str


class SchedulingOut(_Out):
    mode: str
    publish_gate: str
    timezone: str
    range: dict[str, Any] = {}
    filters: dict[str, Any] = {}
    can_schedule_real: bool = False
    schedule_blockers: list[str] = []
    schedule_note: str = ""
    items: list[dict[str, Any]] = []
    total: int = 0
    limit: int = 100
    offset: int = 0
    has_more: bool = False
    status_counts: dict[str, int] = {}
    channel_counts: dict[str, int] = {}
    conflicts: list[dict[str, Any]] = []
    publish_records: list[dict[str, Any]] = []
    publish_records_total: int = 0
    awaiting_schedule: dict[str, Any] = {}
    week_plans: list[dict[str, Any]] = []
    empty: bool = False


class CampaignsOut(_Out):
    mode: str
    timezone: str
    filters: dict[str, Any] = {}
    campaigns: list[dict[str, Any]] = []
    total: int = 0
    limit: int = 50
    offset: int = 0
    has_more: bool = False
    ungrouped_content: dict[str, Any] = {}
    read_only: bool = True
    empty: bool = False


class CampaignDetailOut(_Out):
    mode: str
    timezone: str
    campaign: dict[str, Any] = {}
    items: list[dict[str, Any]] = []
    content: list[dict[str, Any]] = []
    publish_records: list[dict[str, Any]] = []


class ChannelsToolsOut(_Out):
    mode: str
    flags: dict[str, Any] = {}
    channels: list[dict[str, Any]] = []
    excluded_channels: list[dict[str, Any]] = []
    tools: list[dict[str, Any]] = []
    link_route: str
    assistant_can_link: bool = False
    assistant_can_publish: bool = False
    assistant_can_schedule: bool = False


class SettingsOut(_Out):
    mode: str
    flags: dict[str, Any] = {}
    profile_status: str
    store_name: str | None = None
    autonomy: dict[str, Any] = {}
    assistant_grants: dict[str, bool] = {}
    grants: list[dict[str, Any]] = []
    grantable_capabilities: list[str] = []
    assistant_allowed: list[str] = []
    assistant_forbidden: list[str] = []
    grants_write_route: str = ""
    channels: list[dict[str, Any]] = []
    linking: dict[str, Any] = {}
    merchant_screen_only: list[str] = []
