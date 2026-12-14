"""Single source for Brand Marketing assistant/chat capabilities.

Before this module the workspace Control API (``workspace_service``) and
the marketing chat (``chat_control``) each kept their own allowlist and
the two drifted: the chat list was a strict subset, and its forbidden
list omitted names (``approve_content``, ``connect_account``,
``edit_constitution``, ``takedown``, ``resume``) that the Control API
refused explicitly. Both surfaces now import from here, so a capability
cannot become allowed on one surface by editing only the other.

The boundary itself is unchanged:

- Reads run directly; requests only prepare work for merchant review.
- Confirmed controls execute only with a hash-bound merchant
  confirmation; chat proposals additionally need the expiring
  single-use token ``chat_control`` mints.
- Prepare-only actions are prepared for SCREEN confirmation; the
  assistant never executes them.
- Forbidden actions (approve/publish/schedule/autonomy/link and FIHRIST
  data edits) are refused and audit-logged on every surface, and are
  never grantable: merchant grants can only narrow ``GRANTABLE``.
"""

from __future__ import annotations

#: Reads the assistant may run directly (marketing:read at the tool edge).
ASSISTANT_READS = frozenset(
    {
        "view_status",
        "view_calendar",
        "view_alerts",
        "view_item",
        "view_post",
        "view_performance",
        "open_screen",
        "explain_provenance",
    }
)
#: The marketing-chat read subset (chat knows status/performance/screen/
#: provenance; calendar/alerts/item/post reads stay Control-API reads).
CHAT_READ_ACTIONS = frozenset(
    {"view_status", "view_performance", "open_screen", "explain_provenance"}
)
#: Requests that only prepare work for merchant review; nothing publishes.
ASSISTANT_REQUESTS = frozenset(
    {"request_content", "request_edit", "request_post", "request_campaign", "request_week"}
)
#: The marketing-chat request subset (no direct edit request from chat).
CHAT_REQUEST_ACTIONS = frozenset(
    {"request_post", "request_campaign", "request_week", "request_content"}
)
#: Actions owned by chat_control (the marketing-chat surface):
#: control_action delegates these so the assistant and the marketing chat
#: share one implementation, while the confirmed controls below stay in
#: workspace_service.
CHAT_CONTROL_ACTIONS = frozenset(
    {"open_screen", "explain_provenance", "request_post", "request_campaign", "request_week"}
)
#: State changes that execute ONLY with a confirmation hash bound to the
#: exact request + the target's current state.
ASSISTANT_CONFIRMED = frozenset(
    {"pause", "cancel_item", "hold_item", "reschedule_item", "postpone_item", "reject_item"}
)
#: The subset the marketing chat may *propose* (merchant confirms by
#: token on screen; the proposal itself executes nothing), plus the
#: spec-patch proposal, which is merchant-confirmed the same way and is
#: never an assistant-executable action.
CHAT_PROPOSE_ACTIONS = frozenset({"pause", "cancel_item", "postpone_item", "spec_patch"})
#: Prepared for SCREEN confirmation only; the assistant never executes
#: these itself, on chat or voice.
ASSISTANT_PREPARE_ONLY = frozenset({"prepare_takedown", "prepare_resume"})
ASSISTANT_ALLOWED = (
    ASSISTANT_READS | ASSISTANT_REQUESTS | ASSISTANT_CONFIRMED | ASSISTANT_PREPARE_ONLY
)
#: What the main assistant may do through the marketing-chat surface:
#: read, request, and propose pause/cancel/postpone for confirmation.
CHAT_ASSISTANT_ALLOWED = (
    CHAT_READ_ACTIONS | CHAT_REQUEST_ACTIONS | frozenset({"pause", "cancel_item", "postpone_item"})
)
#: What a marketing-chat turn may propose (merchant confirms on screen).
CHAT_PROPOSAL_ALLOWED = CHAT_READ_ACTIONS | CHAT_REQUEST_ACTIONS | CHAT_PROPOSE_ACTIONS

#: R4: screen-only for every non-merchant actor, and never executable
#: from chat text either. The merchant does these on the screen.
R4_SCREEN_ONLY = frozenset(
    {"approve", "publish", "schedule", "upgrade_autonomy", "link_account", "reject"}
)
#: Editing FIHRIST business data is not a marketing-chat capability.
FIHRIST_DATA_EDITS = frozenset(
    {
        "edit_product",
        "update_product",
        "update_price",
        "update_stock",
        "edit_inventory",
        "edit_order",
        "edit_customer",
        "edit_settings",
    }
)
#: Refused and audit-logged, always. ``takedown``/``resume`` are the
#: direct executions; only their ``prepare_*`` forms exist for the
#: assistant. ``reject``/``spec_patch``/``confirm`` are the
#: marketing-chat names for merchant-screen decisions; ``reject_item``
#: above is the hash-confirmed assistant control, a different action.
ASSISTANT_FORBIDDEN = (
    R4_SCREEN_ONLY
    | FIHRIST_DATA_EDITS
    | frozenset(
        {
            "approve_content",
            "connect_account",
            "edit_constitution",
            "takedown",
            "resume",
            "spec_patch",
            "confirm",
        }
    )
)
#: Forbidden actions whose honest answer is "do it on the screen"
#: (as opposed to FIHRIST data edits, which belong to other screens,
#: and spec_patch/confirm, which are proposal mechanics).
SCREEN_ONLY_ACTIONS = R4_SCREEN_ONLY | frozenset(
    {"approve_content", "connect_account", "edit_constitution", "takedown", "resume"}
)
#: Actions voice alone may never confirm (screen confirmation instead).
VOICE_NEVER_CONFIRMS = ASSISTANT_PREPARE_ONLY | {"approve", "approve_content"}

#: Capabilities the merchant can grant/revoke for the assistant on the
#: Accounts/Settings screen. R4 (approve/publish/schedule/autonomy/
#: link) is never grantable; grants can only narrow this set.
GRANTABLE = (
    "view_status",
    "view_performance",
    "open_screen",
    "explain_provenance",
    "request_post",
    "request_campaign",
    "request_week",
    "request_content",
    "pause",
    "cancel_item",
    "postpone_item",
)

__all__ = [
    "ASSISTANT_ALLOWED",
    "ASSISTANT_CONFIRMED",
    "ASSISTANT_FORBIDDEN",
    "ASSISTANT_PREPARE_ONLY",
    "ASSISTANT_READS",
    "ASSISTANT_REQUESTS",
    "CHAT_ASSISTANT_ALLOWED",
    "CHAT_CONTROL_ACTIONS",
    "CHAT_PROPOSAL_ALLOWED",
    "CHAT_PROPOSE_ACTIONS",
    "CHAT_READ_ACTIONS",
    "CHAT_REQUEST_ACTIONS",
    "FIHRIST_DATA_EDITS",
    "GRANTABLE",
    "R4_SCREEN_ONLY",
    "SCREEN_ONLY_ACTIONS",
    "VOICE_NEVER_CONFIRMS",
]
