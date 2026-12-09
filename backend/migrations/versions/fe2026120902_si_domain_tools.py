"""Sales Intelligence: three mega-tools become seventeen domain tools.

Revision ID: fe2026120902
Revises: fe2026120901
Create Date: 2026-12-09 10:45:00.000000

The owner assistant was offered three tools with 32 selector values between
them (mode/view/report); the model had to discriminate dozens of reads
inside three long descriptions, with conditional requirements it could not
see in the schema. The code now offers seventeen domain read tools with
small enums and typed arguments, dispatching to the same leaf reads.

A shop's agent still HAS the old rows in ``agent_tools``, and the self-heal
that attaches missing tools never removes extra ones, so without this the
model would be offered the dead names beside the new ones. Each new row is
built from the mega-tool it was split from, per agent:

* ``is_active`` carries over exactly: a shop that switched ``si_finance``
  off keeps ``si_expenses_profit`` and ``si_purchasing`` off. Nothing a
  shop turned off is turned on.
* ``si_audience`` has two parents (the activity reads lived in
  ``si_metric``, top_customers in ``si_shop``), so it is on only when BOTH
  parents were on.
* ``policy`` carries over, except a ``denied`` entry naming the parent
  itself: that denial becomes ``is_active = false`` on the children (the
  same effect, never wider) and the stale name leaves the list.
* An agent with no parent row gets no child row; the self-heal attaches
  the tools later, exactly as it would have attached the parent.

The permission of each read is unchanged (declared per tool and checked
again inside the read), so no role gains access through this.

Idempotent: a second run finds no old rows. The downgrade collapses the
children back to the three parents (active if any child was, first
non-empty policy) and removes the children.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120902"
down_revision: str | None = "fe2026120901"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# child -> the mega-tool(s) it was split from. Mirrors SI_TOOL_CATALOG in
# app/modules/ai/agents/sales_intelligence/tools.py; a test pins the two.
_CHILDREN: dict[str, tuple[str, ...]] = {
    "si_sales_metrics": ("si_metric",),
    "si_sales_analysis": ("si_metric",),
    "si_audience": ("si_metric", "si_shop"),
    "si_data_status": ("si_metric",),
    "si_best_sellers": ("si_shop",),
    "si_inventory": ("si_shop",),
    "si_order_lookup": ("si_shop",),
    "si_customer_lookup": ("si_shop",),
    "si_product_lookup": ("si_shop",),
    "si_cashier": ("si_shop",),
    "si_shop_money": ("si_shop",),
    "si_conversations": ("si_shop",),
    "si_conversation": ("si_shop",),
    "si_reply_agent": ("si_shop",),
    "si_shop_admin": ("si_shop",),
    "si_expenses_profit": ("si_finance",),
    "si_purchasing": ("si_finance",),
}
_PARENTS = ("si_metric", "si_shop", "si_finance")


def _quoted(names: Sequence[str]) -> str:
    return ", ".join(f"'{n}'" for n in names)


def _clean_policy(expr: str) -> str:
    """The policy with stale denied names (the three parents) removed."""
    return (
        f"CASE WHEN {expr} ? 'denied' THEN jsonb_set({expr}, '{{denied}}', "
        f"COALESCE((SELECT jsonb_agg(x) FROM jsonb_array_elements_text({expr}->'denied') x "
        f"WHERE x NOT IN ({_quoted(_PARENTS)})), '[]'::jsonb)) "
        f"ELSE {expr} END"
    )


def _not_denied(alias: str, parent: str) -> str:
    return f"NOT (COALESCE({alias}.policy->'denied', '[]'::jsonb) ? '{parent}')"


def upgrade() -> None:
    for child, parents in _CHILDREN.items():
        if len(parents) == 1:
            parent = parents[0]
            op.execute(
                f"""
                INSERT INTO agent_tools (id, agent_id, name, policy, is_active, tenant_id,
                                         workspace_id, location_id)
                SELECT gen_random_uuid(), o.agent_id, '{child}',
                       {_clean_policy("o.policy")},
                       o.is_active AND {_not_denied("o", parent)},
                       o.tenant_id, o.workspace_id, o.location_id
                  FROM agent_tools o
                 WHERE o.name = '{parent}'
                ON CONFLICT (tenant_id, agent_id, name) DO NOTHING
                """
            )
        else:
            first, second = parents
            op.execute(
                f"""
                INSERT INTO agent_tools (id, agent_id, name, policy, is_active, tenant_id,
                                         workspace_id, location_id)
                SELECT gen_random_uuid(), a.agent_id, '{child}',
                       {_clean_policy("(a.policy || b.policy)")},
                       a.is_active AND b.is_active
                           AND {_not_denied("a", first)} AND {_not_denied("b", second)},
                       a.tenant_id, a.workspace_id, a.location_id
                  FROM agent_tools a
                  JOIN agent_tools b
                    ON b.agent_id = a.agent_id AND b.tenant_id = a.tenant_id
                 WHERE a.name = '{first}' AND b.name = '{second}'
                ON CONFLICT (tenant_id, agent_id, name) DO NOTHING
                """
            )
    op.execute(f"DELETE FROM agent_tools WHERE name IN ({_quoted(_PARENTS)})")


def downgrade() -> None:
    for parent in _PARENTS:
        children = [c for c, ps in _CHILDREN.items() if parent in ps]
        op.execute(
            f"""
            INSERT INTO agent_tools (id, agent_id, name, policy, is_active, tenant_id,
                                     workspace_id, location_id)
            SELECT gen_random_uuid(), o.agent_id, '{parent}',
                   COALESCE((array_agg(o.policy ORDER BY o.name)
                             FILTER (WHERE o.policy IS NOT NULL
                                     AND o.policy <> '{{}}'::jsonb))[1],
                            '{{}}'::jsonb),
                   bool_or(o.is_active), o.tenant_id,
                   (array_agg(o.workspace_id))[1], (array_agg(o.location_id))[1]
              FROM agent_tools o
             WHERE o.name IN ({_quoted(children)})
             GROUP BY o.agent_id, o.tenant_id
            ON CONFLICT (tenant_id, agent_id, name) DO NOTHING
            """
        )
    op.execute(f"DELETE FROM agent_tools WHERE name IN ({_quoted(tuple(_CHILDREN))})")
