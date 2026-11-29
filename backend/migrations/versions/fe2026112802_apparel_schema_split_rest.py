"""The rest of the apparel tables follow the trading tables into ``apparel``.

``fe2026112801`` moved the trading modules and stopped, deliberately: it said the
analytics, marketing, conversations and AI tables stayed in ``public`` "until
their ownership is settled, because moving a table whose owner is undecided would
only move the argument". The ownership is settled now, and the rule it is settled
by is the one this codebase already applies everywhere else:

    every fact about the shop - what it sells, what it owns, what it owes, what it
    charged in tax, what it told a customer, what it knows about its own trade -
    belongs to the shop's application. Identity, subscriptions, security, the
    deployment and the outside providers do not.

So the shop's books, expenses, prices, tax classes, e-invoice documents, its
marketing campaigns, its analysis findings, its knowledge base, its agents'
instructions and its customer conversations all move. What stays behind is the
machinery that is not the shop's: the model provider configuration, the platform's
own SLO telemetry, the phone numbers and WhatsApp/social accounts (outside
providers), the template blueprints those providers require, and ``ai_usage``,
which is partitioned and whose partition helpers are ``public`` functions that
name it by schema (``app/core/partitioning.py``), so moving it would break
partition creation rather than organise anything.

The move is the same catalogue change as the first split - data, indexes,
constraints, grants, RLS policies and inbound foreign keys follow the table - and
it is written to be idempotent, so it runs unchanged on this production database
and on a fresh one built from migrations.
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112802"
down_revision = "fe2026112801"
branch_labels = None
depends_on = None

#: What the shop earns, spends, charges and campaigns on.
COMMERCE_TABLES: tuple[str, ...] = (
    "ad_sets",
    "ads",
    "analysis_evidence",
    "analysis_findings",
    "attributions",
    "business_profiles",
    "campaign_runs",
    "campaigns",
    "chart_of_accounts",
    "conversions",
    "discount_rules",
    "document_counters",
    "einvoice_devices",
    "einvoice_documents",
    "einvoice_notifications",
    "expense_categories",
    "expenses",
    "financial_entries",
    "financial_transactions",
    "journey_runs",
    "journeys",
    "leads",
    "price_list_items",
    "price_lists",
    "tax_classes",
    "touchpoints",
)

#: The shop's own agent configuration and what it knows: instructions, knowledge, memories,
#: budgets, approvals, its chat threads with the agent, and the attributes it asked
#: the model to index.
AGENT_TABLES: tuple[str, ...] = (
    "agent_deployments",
    "agent_runs",
    "agent_tools",
    "agent_versions",
    "agents",
    "ai_budget_policies",
    "ai_budget_reservations",
    "ai_chat_messages",
    "ai_chat_threads",
    "ai_evaluations",
    "ai_handovers",
    "ai_provider_policies",
    "approval_requests",
    "conversation_agent_states",
    "incoming_stock",
    "knowledge_items",
    "memories",
    "owner_memories",
    "owner_memory_settings",
    "product_attributes",
    "product_embeddings",
    "prompts",
    "support_playbooks",
    "tool_calls",
    "model_calls",
)

#: What the shop said to a customer and what the customer said back. The engine is shared;
#: the conversation and the reply policy are the shop's.
CONVERSATION_TABLES: tuple[str, ...] = (
    "ai_sessions",
    "assignments",
    "attachments",
    "conversations",
    "messages",
)

#: Deliberately NOT moved, with the reason each one is not the shop's.
STAYS_IN_PUBLIC: dict[str, str] = {
    "ai_usage": "partitioned; its partition helpers are public functions that name public.ai_usage",
    "model_configs": "provider/model configuration is engine machinery, not a shop fact",
    "phone_numbers": "telephony accounts belong to the outside provider",
    "calls": "call records are the provider's leg of the conversation",
    "call_sessions": "telephony session mechanics",
    "call_legs": "telephony session mechanics",
    "whatsapp_contact_tombstones": "WhatsApp opt-out ledger, where the provider sync writes it",
    "whatsapp_sync_runs": "provider sync bookkeeping",
    "social_posts": "social provider content",
    "social_comments": "social provider content",
    "page_activity": "provider page bookkeeping",
    "message_templates": "the blueprint the provider requires, not the shop's copy",
    "template_approvals": "the provider's approval state for that blueprint",
}

APP_ROLE = "sales_app"


def _move(tables: tuple[str, ...]) -> None:
    """Move each table from ``public`` to ``apparel``, skipping the ones already there.

    ``to_regclass`` answers NULL instead of raising, so a table that is already in
    ``apparel`` - this production database was split by hand once - is skipped and
    the revision stays safe to re-run.
    """
    for table in tables:
        op.execute(
            "DO $$ BEGIN "
            "IF to_regclass('public." + table + "') IS NOT NULL "
            "AND to_regclass('apparel." + table + "') IS NULL THEN "
            "EXECUTE 'ALTER TABLE public." + table + " SET SCHEMA apparel'; "
            "END IF; END $$;"
        )


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS apparel")
    _move(COMMERCE_TABLES)
    _move(AGENT_TABLES)
    _move(CONVERSATION_TABLES)


def downgrade() -> None:
    for table in CONVERSATION_TABLES + AGENT_TABLES + COMMERCE_TABLES:
        op.execute(
            "DO $$ BEGIN "
            "IF to_regclass('apparel." + table + "') IS NOT NULL "
            "AND to_regclass('public." + table + "') IS NULL THEN "
            "EXECUTE 'ALTER TABLE apparel." + table + " SET SCHEMA public'; "
            "END IF; END $$;"
        )
