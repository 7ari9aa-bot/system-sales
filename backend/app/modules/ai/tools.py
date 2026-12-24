"""AI tool registry — the central engine connecting LLMs to business logic.

Hard rule: the LLM never touches SQL. It may only request one of the tools
registered here; every handler is a tenant-safe application-service call or a
parameter-bound, tenant-scoped select. UUID args are coerced by the pydantic
``args_schema`` before a handler ever runs; no SQL strings are ever built from
model output.

This module houses the core registry mechanics (ToolSpec, registration, OpenAI
schema conversion, approval checks). Individual agent tools live with their
respective agents:
- Customer tools: ``app.modules.ai.agents.customer.tools``
- Sales Intelligence tools: ``app.modules.ai.agents.sales_intelligence.tools``

All historical customer tool symbols and handlers are re-exported here for 100%
backward compatibility.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from pydantic import BaseModel

# (session, tenant_id, **validated kwargs) -> JSON-safe result dict
Handler = Callable[..., Awaitable[dict]]


@dataclass(slots=True)
class ToolSpec:
    """One callable capability exposed to agents."""

    name: str
    description: str
    args_schema: type[BaseModel]
    handler: Handler
    # extra metadata surfaced in logs/UI
    tags: list[str] = field(default_factory=list)
    # §135: HIGH-risk tools mutate business state and must pass through a
    # durable ApprovalRequest (human-in-the-loop) before execution; LOW runs
    # inline. See requires_approval().
    #
    # FAIL-CLOSED classification (review loop round 1, team2 F2): there is
    # deliberately NO default. ``None`` means "unclassified", and
    # register_tool() resolves it only from the reviewed table in
    # app.core.risk — an unknown name with no explicit declaration is
    # refused at registration instead of silently running LOW/inline.
    risk_level: str | None = None
    # The declared effect: "read" (no state change, no external send) or
    # "write" (anything else). A write never registers LOW. ``None`` is
    # resolved from the reviewed table / explicit risk at registration;
    # an unresolvable effect is refused, never guessed as "read".
    effect: str | None = None
    # The permission code the ASKER must hold to see this tool at all (e.g. ``finance:read``).
    # ``None`` = no extra requirement. See ``tools_visible_to``.
    requires: str | None = None
    # FIHRIST v2 ownership metadata: the specialist accountable for this tool
    # and the specialists who may read through it. Host-side only — never
    # sent to the model, and not a visibility gate (``requires`` above is).
    # ``None`` / ``()`` = no v2 owner declared, exactly as before v2.
    owner: str | None = None
    readable_by: tuple[str, ...] = ()
    # Sunset contract (Batch N, ledger I14): a retired tool stays
    # registered for historical rows, but says so in machine-readable
    # form — when it was deprecated, the date after which removal may
    # be proposed (removal itself still needs the owner's word), and
    # the replacement callers should use. ``None`` = not deprecated.
    deprecated_since: str | None = None
    sunset_date: str | None = None
    replacement: str | None = None


TOOLS: dict[str, ToolSpec] = {}


def tools_visible_to(tools, permission_codes) -> list:
    """The tools the asker may be shown, by the permission each one ``requires``.

    A tool the asker cannot use is not refused after the call, it is never offered: a model that
    never saw ``si_profit`` cannot be talked into calling it. Every shop user shares one
    ``tenant_id``, so this is the only thing standing between an employee and the shop's money.

    FAILS CLOSED, on purpose, unlike the publish-time tool policy (which fails open so a typo
    cannot strip a live agent). Here a doubt must hide the tool:

    * unknown asker (``None``) or a permission set that is not a collection of strings -> only
      the tools with no requirement;
    * a ``requires`` that is empty, blank, or not a string -> hidden, never read as "none".
    """
    held: set[str] = set()
    if isinstance(permission_codes, (set, frozenset, list, tuple)):
        held = {p for p in permission_codes if isinstance(p, str) and p.strip()}
    shown = []
    for tool in tools:
        need = getattr(tool, "requires", None)
        if need is None:
            shown.append(tool)
        elif isinstance(need, str) and need.strip() and need in held:
            shown.append(tool)
    return shown


#: A name that only DESCRIBES money (an info/policy page) is not a money
#: action — unless it also carries an action verb, in which case it does
#: something (``create_refund_policy`` writes; ``refund_policy`` only reads).
_INFORMATIONAL_TOKENS = frozenset({"info", "policy"})
_ACTION_VERBS = frozenset(
    {
        "apply",
        "issue",
        "create",
        "grant",
        "set",
        "remove",
        "update",
        "change",
        "modify",
        "cancel",
        "void",
        "charge",
        "redeem",
        "override",
        "collect",
        "record",
        "process",
        "take",
        "mark",
        "adjust",
        "waive",
        "place",
        "confirm",
        "delete",
        "edit",
    }
)

#: Verbs that name a state change. A tool whose name starts with one is not
#: a read, whatever its author remembered to set risk_level to.
_MUTATING_VERBS = frozenset(
    {
        "add",
        "adjust",
        "apply",
        "approve",
        "archive",
        "assign",
        "block",
        "book",
        "cancel",
        "change",
        "charge",
        "close",
        "comp",
        "create",
        "delete",
        "edit",
        "export",
        "give",
        "grant",
        "hold",
        "import",
        "issue",
        "mark",
        "merge",
        "message",
        "modify",
        "move",
        "notify",
        "place",
        "post",
        "publish",
        "refund",
        "release",
        "remove",
        "reply",
        "reserve",
        "schedule",
        "send",
        "set",
        "ship",
        "transfer",
        "update",
        "void",
        "write",
    }
)

#: Write-like name shapes whose first token is a noun, so the verb list
#: above cannot see them (``price_match`` changes what a customer pays).
_WRITE_LIKE_PAIRS = (frozenset({"price", "match"}), frozenset({"give", "free"}))


def _name_tokens(name: str) -> list[str]:
    import re

    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    return [t for t in re.split(r"[^a-z0-9]+", spaced.lower()) if t]


def _mutating_verb_for_tool(name: str) -> str | None:
    tokens = _name_tokens(name)
    # A name that only DESCRIBES a thing (``refund_policy``, ``discount_info``)
    # is a read even when its first token is a verb elsewhere; an action verb
    # beside it (``create_refund_policy``) makes it a write again. Same
    # exemption _money_action_for_tool applies, for the same reason.
    if {"info", "policy"} & set(tokens) and not (_ACTION_VERBS & set(tokens)):
        return None
    if any(pair <= set(tokens) for pair in _WRITE_LIKE_PAIRS):
        return tokens[0] if tokens else "write"
    return tokens[0] if tokens and tokens[0] in _MUTATING_VERBS else None


def _reviewed_classification(name: str) -> tuple[str, str] | None:
    """(risk_level, effect) from the closed reviewed table, or None.

    The table is app.core.risk's registry: every shipped tool is in it
    (tests/test_risk_engine.py proves coverage), so a name absent from it
    is a NEW tool whose author must declare risk+effect explicitly.
    CRITICAL in the table maps to HIGH here (approval either way).
    """
    from app.core.risk import RiskLevel, classify, known_actions

    if name not in known_actions():
        return None
    level = classify(name).level
    risk = "HIGH" if level in (RiskLevel.HIGH, RiskLevel.CRITICAL) else level.name
    return risk, ("read" if risk == "LOW" else "write")


def _classify_spec(spec: ToolSpec) -> None:
    """Resolve spec.risk_level/effect fail-closed, or raise ValueError.

    Rules: a declared risk/effect must be a real value; the reviewed
    table fills gaps and may not be contradicted downward; an unknown
    name needs BOTH declarations (an explicit LOW alone is exactly the
    hole this closes); a declared write, or a write-like name, never
    resolves to LOW/read.
    """
    if spec.risk_level is not None and spec.risk_level not in ("LOW", "MEDIUM", "HIGH"):
        raise ValueError(f"Tool '{spec.name}' has unknown risk_level {spec.risk_level!r}")
    if spec.effect is not None and spec.effect not in ("read", "write"):
        raise ValueError(f"Tool '{spec.name}' has unknown effect {spec.effect!r}")
    reviewed = _reviewed_classification(spec.name)
    if reviewed is not None:
        reviewed_risk, reviewed_effect = reviewed
        order = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
        if spec.risk_level is not None and order[spec.risk_level] < order[reviewed_risk]:
            raise ValueError(
                f"Tool '{spec.name}' is reviewed {reviewed_risk} in app.core.risk; "
                f"it cannot register as {spec.risk_level}"
            )
        if spec.effect is not None and spec.effect != reviewed_effect:
            raise ValueError(
                f"Tool '{spec.name}' is reviewed as a {reviewed_effect} in "
                f"app.core.risk; it cannot declare effect={spec.effect!r}"
            )
        spec.risk_level = spec.risk_level or reviewed_risk
        spec.effect = spec.effect or reviewed_effect
    else:
        if spec.effect is None and spec.risk_level in ("MEDIUM", "HIGH"):
            # An explicit MEDIUM/HIGH is a deliberate declaration that
            # this tool acts (MEDIUM inline-idempotent, HIGH approval);
            # its effect is write by construction.
            spec.effect = "write"
        if spec.risk_level is None or spec.effect is None:
            raise ValueError(
                f"Tool '{spec.name}' is not in the reviewed risk table "
                "(app.core.risk) and does not declare both risk_level and "
                "effect — refusing to guess LOW/read for an unknown tool. "
                "Declare them explicitly (and add the tool to the table)."
            )
    if spec.effect == "write" and spec.risk_level == "LOW":
        raise ValueError(
            f"Tool '{spec.name}' declares effect='write' at LOW — a write "
            "runs MEDIUM (inline, idempotent) or HIGH (approval), never LOW"
        )
    if (
        spec.name not in MONEY_ACTION_TOOLS
        and _mutating_verb_for_tool(spec.name) is not None
        and (spec.risk_level == "LOW" or spec.effect == "read")
    ):
        raise ValueError(
            f"Mutating tool '{spec.name}' must be registered HIGH or MEDIUM "
            "with effect='write' or listed in MONEY_ACTION_TOOLS — a LOW/read "
            "mutating tool would run inline without approval"
        )


def register_tool(spec: ToolSpec, *, allow_override: bool = False) -> ToolSpec:
    """Register one tool. Fail-closed on a conflicting duplicate name.

    A global tool name is a platform contract: two agents accidentally
    registering different handlers under one name would silently give the
    second agent the first agent's authority. Re-registering the SAME spec
    (the import/test idempotency path) is allowed; anything else must opt in
    with ``allow_override=True``.
    """
    existing = TOOLS.get(spec.name)
    if existing is not None and existing != spec and not allow_override:
        raise ValueError(
            f"Duplicate tool registration forbidden: tool '{spec.name}' is already "
            "registered with a different specification"
        )
    # Fail-closed at registration: a money-named tool must be marked HIGH (the
    # runtime then requires approval unconditionally) or listed in
    # MONEY_ACTION_TOOLS (the runtime then gates it on the agent's autonomy,
    # Confirm-first by default). Registering it LOW/MEDIUM with no entry would
    # let the next run execute a money action inline — refuse loudly at
    # startup instead of silently at runtime.
    if (
        spec.name not in MONEY_ACTION_TOOLS
        and spec.risk_level != "HIGH"
        and _money_action_for_tool(spec.name) is not None
    ):
        raise ValueError(
            f"Money tool '{spec.name}' must be registered HIGH or listed in "
            "MONEY_ACTION_TOOLS — a LOW/MEDIUM money tool would run inline "
            "without approval"
        )
    # Fail-closed classification: resolve risk/effect from the reviewed
    # table or the author's explicit declaration; an unknown,
    # undeclared, or write-at-LOW tool is refused here, at startup.
    _classify_spec(spec)
    TOOLS[spec.name] = spec
    return spec


def get_tool(name: str) -> ToolSpec | None:
    return TOOLS.get(name)


#: Money-action tools, by registered name → autonomy action. Empty today: the customer
#: agent's tools are read-only plus handover, so no money tool exists to list. The
#: mapping is the enforcement registry for the day one is added: a money tool's
#: author registers its action here (or marks the tool HIGH), and the runtime
#: gate below treats the entry as the money action.
#:
#: Fail-closed design (round-2 fix-up, HAMED-confirmed Confirm-first default):
#: the runtime gate must never silently run a money action inline. It classifies
#: a tool three ways, in order — registered money action, token-aware name
#: pattern (the backstop for a future tool nobody registered yet), and the
#: ``risk_level`` contract (HIGH = mutates business state). :func:`register_tool`
#: additionally refuses to register a money-named tool as LOW/MEDIUM unless it
#: is in this registry, so a future money tool fails loudly at startup instead
#: of silently running inline. The name pattern is a heuristic backstop, not
#: the primary control — the registry and the risk level are.
MONEY_ACTION_TOOLS: dict[str, str] = {}

#: Token sets that name a money action, as snake_case tokens that must ALL be
#: present. Token-aware, not substring: ``address_lookup`` carries the token
#: ``address`` but no money verb, so it is NOT a money tool, while
#: ``apply_discount`` and ``issue_credit`` are. The ``_INFORMATIONAL_TOKENS``
#: carve-out below keeps read-only lookups (``discount_info``,
#: ``refund_policy``) out of the net.
_MONEY_ACTION_PATTERNS: tuple[tuple[frozenset[str], str], ...] = (
    (frozenset({"refund"}), "refund"),
    (frozenset({"coupon"}), "discount"),
    (frozenset({"credit"}), "refund"),
    (frozenset({"gift", "card"}), "refund"),
    (frozenset({"void"}), "order_change"),
    (frozenset({"charge"}), "refund"),
    (frozenset({"exchange"}), "order_change"),
    (frozenset({"return", "order"}), "order_change"),
    (frozenset({"price", "override"}), "discount"),
    (frozenset({"cancel", "order"}), "order_change"),
    (frozenset({"change", "order"}), "order_change"),
    (frozenset({"update", "order"}), "order_change"),
    (frozenset({"modify", "order"}), "order_change"),
    (frozenset({"change", "address"}), "address_change"),
    (frozenset({"update", "address"}), "address_change"),
    (frozenset({"modify", "address"}), "address_change"),
    (frozenset({"set", "address"}), "address_change"),
    (frozenset({"discount"}), "discount"),
    # Payment verbs (final review, security MED-1): a future payment tool
    # whose author forgot to register it HIGH must still fail closed — the
    # backstop used to miss the whole payment family (pay_invoice,
    # capture_payment, payout, ...). Over-matching only costs an approval.
    (frozenset({"pay"}), "refund"),
    (frozenset({"capture"}), "refund"),
    (frozenset({"authorize"}), "refund"),
    (frozenset({"payout"}), "refund"),
    (frozenset({"transfer"}), "refund"),
    (frozenset({"settle"}), "refund"),
    (frozenset({"voucher"}), "discount"),
    (frozenset({"wallet"}), "refund"),
    (frozenset({"withdraw"}), "refund"),
    (frozenset({"deduct"}), "refund"),
    (frozenset({"redeem"}), "discount"),
    (frozenset({"create", "order"}), "order_change"),
    (frozenset({"place", "order"}), "order_change"),
    (frozenset({"set", "price"}), "discount"),
    (frozenset({"update", "price"}), "discount"),
    (frozenset({"change", "price"}), "discount"),
    (frozenset({"adjust", "stock"}), "order_change"),
    (frozenset({"adjust", "inventory"}), "order_change"),
    (frozenset({"cancel", "booking"}), "order_change"),
    (frozenset({"cancel", "reservation"}), "order_change"),
    # Verb families the first net missed (review team 1, security): a
    # future LOW tool named delete_order / adjust_price / create_order
    # would have registered and run inline. Pairs, not single tokens, so
    # read-only lookups (price_lookup, order_status) stay out.
    (frozenset({"delete", "order"}), "order_change"),
    (frozenset({"edit", "order"}), "order_change"),
    (frozenset({"create", "order"}), "order_change"),
    (frozenset({"place", "order"}), "order_change"),
    (frozenset({"adjust", "price"}), "discount"),
    (frozenset({"set", "price"}), "discount"),
    (frozenset({"change", "price"}), "discount"),
    (frozenset({"update", "price"}), "discount"),
    (frozenset({"payment", "link"}), "refund"),
    (frozenset({"delete", "booking"}), "order_change"),
    (frozenset({"edit", "booking"}), "order_change"),
    # Order-lifecycle/payment verbs the landed net still missed (review
    # team 3): checkout commits stock and a total, collect/record/process/
    # take/accept_payment move money, mark_paid rewrites what is owed, and
    # create/issue_invoice + waive_* likewise — registered LOW, any of them
    # would have run inline with no approval.
    (frozenset({"confirm", "order"}), "order_change"),
    (frozenset({"checkout"}), "order_change"),
    (frozenset({"collect", "payment"}), "refund"),
    (frozenset({"record", "payment"}), "refund"),
    (frozenset({"process", "payment"}), "refund"),
    (frozenset({"take", "payment"}), "refund"),
    (frozenset({"accept", "payment"}), "refund"),
    (frozenset({"mark", "paid"}), "refund"),
    (frozenset({"create", "invoice"}), "refund"),
    (frozenset({"issue", "invoice"}), "refund"),
    (frozenset({"waive"}), "discount"),
)


def _money_action_for_tool(name: str) -> str | None:
    """The money action a tool performs, if it performs one (registered name, else pattern).

    Token-aware: the name is split on ``_`` and matched as whole tokens, so
    ``address_lookup`` (no money verb) is not an address change, while
    ``issue_credit``, ``apply_coupon`` and ``void_order`` are. A purely
    informational name (``discount_info``, ``refund_policy``) is not a money
    action.
    """
    if name in MONEY_ACTION_TOOLS:
        return MONEY_ACTION_TOOLS[name]
    # Tokenise the name the way an author might actually spell it: snake_case
    # is the house style, but issueRefund and apply-discount are the same
    # money action and must not slip the net on spelling alone.
    import re

    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    tokens = frozenset(t for t in re.split(r"[^a-z0-9]+", spaced.lower()) if t)
    if tokens & _INFORMATIONAL_TOKENS and not (tokens & _ACTION_VERBS):
        return None
    for required, action in _MONEY_ACTION_PATTERNS:
        if required <= tokens:
            return action
    return None


async def requires_approval(
    spec: ToolSpec,
    context: dict | None = None,
    *,
    autonomy: dict | None = None,
) -> bool:
    """§135: True when THIS call must wait for human approval before it runs.

    The agent runtime awaits this before executing; HIGH tools persist an
    ApprovalRequest (status PENDING) and the run parks in WAITING_APPROVAL
    until a user decides. LOW/MEDIUM tools run inline — MEDIUM marks
    light-touch side effects (the handover write) that are idempotent by
    design and need no human sign-off.

    Money actions are Confirm-first by default (``ai.personality``): a refund,
    order change, discount or address change requires an approval record before
    executing unless the agent's ``autonomy`` object explicitly sets that action
    to ``"autonomous"``. ``autonomy=None`` means Confirm-first for all of them.

    Fail-closed: a spec whose ``risk_level`` is not one of LOW/MEDIUM/HIGH is
    a malformed registration (a typo must not read as "safe"), so it requires
    approval too. The money-name pattern is the backstop for a future tool
    nobody registered yet; the primary controls are the registry and the
    risk level — see :func:`register_tool`.
    """
    if spec.risk_level == "HIGH":
        return True
    if spec.risk_level not in (None, "LOW", "MEDIUM") or spec.effect not in (
        None,
        "read",
        "write",
    ):
        # A typo'd risk/effect is a malformed registration: fail closed.
        return True
    action = _money_action_for_tool(spec.name)
    if action is not None:
        # The money gate is the specific one: Confirm-first unless the agent's
        # autonomy explicitly allows this action. It must run before the
        # generic mutating-name backstop below, or an explicitly autonomous
        # refund would still park for approval and the autonomy setting would
        # mean nothing.
        from app.modules.ai.personality import money_action_requires_approval

        return money_action_requires_approval(autonomy, action)
    if spec.risk_level is None or spec.effect is None:
        # Unclassified spec that bypassed registration: fail closed,
        # unless the reviewed table classifies this exact name as a LOW
        # read (the shipped-tool path registration would have resolved)
        # or the name is purely informational (``discount_info``,
        # ``address_lookup`` — the money backstop above already had its
        # say). An unknown, non-informational name gets approval.
        reviewed = _reviewed_classification(spec.name)
        tokens = _name_tokens(spec.name)
        informational = bool({"info", "policy", "lookup"} & set(tokens)) and not (
            _ACTION_VERBS & set(tokens)
        )
        if reviewed != ("LOW", "read") and not informational:
            return True
        if spec.risk_level not in (None, "LOW") or spec.effect not in (None, "read"):
            return True
    if spec.effect == "write" and spec.risk_level == "LOW":
        return True
    if spec.risk_level == "LOW" and _mutating_verb_for_tool(spec.name) is not None:
        # Registration refuses this shape; a spec that bypassed registration
        # (built directly, restored from storage) still fails closed here.
        return True
    return False


def tool_to_openai_schema(spec: ToolSpec) -> dict:
    """OpenAI function-calling schema derived from the pydantic args model."""
    return {
        "type": "function",
        "function": {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.args_schema.model_json_schema(),
        },
    }


# ------------------------------------------------------------- bootstrapping --


def _bootstrap() -> None:
    """Register default built-in tools."""
    from app.modules.ai.agents.customer.tools import register_customer_tools

    register_customer_tools()


_bootstrap()


# ---------------------------------------------------------------- re-exports --
#
# Re-exported from app.modules.ai.agents.customer.tools for backward compatibility
# with existing callers and tests.

from app.modules.ai.agents.customer.tools import (  # noqa: E402, F401
    FindProductByImageArgs,
    GetProductDetailsArgs,
    GetProductPhotosArgs,
    GetStoreInfoArgs,
    HandoverToHumanArgs,
    SearchCatalogArgs,
    SearchKnowledgeArgs,
    _find_product_by_image,
    _get_product_details,
    _get_product_photos,
    _get_store_info,
    _handover_to_human,
    _money,
    _parse_bound_id,
    _search_catalog,
    _search_knowledge,
    media_payload_for_ids,
    sellable_product_statuses,
)
