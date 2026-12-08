"""Database drift reconciliation: search_path, dead columns, tenant indexes.

Revision ID: fe2026120802
Revises: fe2026120801
Create Date: 2026-12-08

Four small, guarded repairs from the 2026-12-08 database review (read-only
census of Supabase ``sales``). Every step is idempotent and existence-
guarded, because this runs in the API start command on deploy: a step that
cannot apply on a given database (fresh build, production, anything
between) must skip, never crash-loop the release.

1. ``sales_app`` search_path gains ``extensions`` (last). Production reads
   ``apparel, platform, public``; pgvector lives in ``extensions`` on
   Supabase, so the bare ``vector`` type and the ``<=>`` operator in the
   vision-retrieval query do not resolve for the app role — the exact
   failure provision.py's comment records from Oct 19, reintroduced when
   the two-schema path was set without it. ``extensions`` last so it can
   never shadow an application table; Postgres skips path schemas that do
   not exist, so fresh databases are unaffected. provision.py now sets the
   same value (it previously reset the role to ``"$user", public,
   extensions``, which would have un-done the two-schema path entirely).

2. ``notification_preferences`` loses the six columns bb22cc33dd44 added
   and nothing ever mapped or wrote (``channel``, ``enabled``,
   ``quiet_hours_start``, ``quiet_hours_end``, ``workspace_id``,
   ``location_id``). Production never actually got them (the migration is
   recorded applied, the adds are missing — the drift behind the Dec-7
   notification-preferences 500), a fresh build has them, and the model
   deliberately maps none of them (fe2026112611 left the drop as "a
   separate, noisier change"; this is it). Dropping aligns fresh and
   production. A column a view depends on is left in place with a NOTICE
   instead of aborting the deploy (the platform.v_subscriptions lesson,
   fe2026120527).

3. Tenant-leading composite indexes for ``security_events``
   (tenant_id, created_at) and ``webhook_events`` (tenant_id,
   received_at), replacing the tenant-only indexes fe2026120801 created
   for those two tables (the composite's leading column serves the same
   tenant predicates; keeping both would be pure write overhead). The
   tenant-only index is dropped only once its composite exists, so a
   database missing the time column keeps the fe2026120801 index.
   ``security_notices`` keeps its fe2026120801 tenant-only index. The
   table's live schema is resolved from the catalog (apparel on
   production for commerce tables, public on a fresh build), never
   assumed — the public-only guard shape is what silently skipped index
   creation in earlier migrations. This migration was renumbered from
   fe2026120801 at integration: review team 1's migration of that ID
   (tenant indexes + stock checks) landed first, so this file chains
   after it and carries only the non-duplicate content.

4. Redundant indexes dropped: ``ix_webhook_events_provider_ext`` duplicates
   the unique ``uq_webhook_events_provider_external`` column-for-column,
   ``ix_notif_prefs_tenant_user`` duplicates the unique
   ``uq_notif_prefs_tenant_user_one`` the same way,
   and the per-partition ``ix_ai_usage_*_agent_id`` indexes duplicate the
   partitioned index the parent propagates (``ai_usage_*_agent_id_idx``).
   Each drop is IF EXISTS; future partitions never get the duplicate
   because the ensure-partition function only propagates parent indexes.

5. The two ``retention_policies`` CHECK constraints added NOT VALID are
   validated. NOT VALID still checks every new write, and the census
   found zero violating rows (the table is empty), so validation cannot
   fail on data that arrives between census and deploy.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120802"
down_revision: str | None = "fe2026120801"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_APP_SEARCH_PATH = "apparel, platform, public, extensions"
_OLD_SEARCH_PATH = "apparel, platform, public"

_DEAD_PREF_COLUMNS: tuple[str, ...] = (
    "channel",
    "enabled",
    "quiet_hours_start",
    "quiet_hours_end",
    "workspace_id",
    "location_id",
)

# (index_name, table, columns) — tenant first, then the table's own
# time/order column where its readers filter on one.
_TENANT_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("ix_security_events_tenant_created", "security_events", "tenant_id, created_at"),
    ("ix_webhook_events_tenant_received", "webhook_events", "tenant_id, received_at"),
)

#: Tenant-only indexes fe2026120801 created that the composites above
#: supersede (same leading column). Dropped in upgrade only when the
#: composite exists; recreated in downgrade.
_SUPERSEDED_INDEXES: dict[str, str] = {
    "ix_security_events_tenant_created": "ix_security_events_tenant_id",
    "ix_webhook_events_tenant_received": "ix_webhook_events_tenant_id",
}

_REDUNDANT_INDEXES: tuple[str, ...] = (
    "public.ix_webhook_events_provider_ext",
    "public.ix_notif_prefs_tenant_user",
    "public.ix_ai_usage_2026_09_agent_id",
    "public.ix_ai_usage_2026_10_agent_id",
    "public.ix_ai_usage_2026_11_agent_id",
    "public.ix_ai_usage_2026_12_agent_id",
    "public.ix_ai_usage_2027_01_agent_id",
    "public.ix_ai_usage_default_agent_id",
)

_RETENTION_CHECKS: tuple[str, ...] = (
    "retention_policies_status_allowed",
    "retention_policies_days_bounded",
)


def _set_app_search_path(path: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                ALTER ROLE sales_app SET search_path = {path};
            END IF;
        END $$;
        """
    )


def _drop_dead_pref_columns() -> None:
    cols = ", ".join(f"'{c}'" for c in _DEAD_PREF_COLUMNS)
    op.execute(
        f"""
        DO $$
        DECLARE
            col text;
            dependents int;
        BEGIN
            IF to_regclass('public.notification_preferences') IS NULL THEN
                RETURN;
            END IF;
            FOREACH col IN ARRAY ARRAY[{cols}] LOOP
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'notification_preferences'
                      AND column_name = col
                ) THEN
                    CONTINUE;
                END IF;
                -- Only views/rules and other tables' FKs block DROP COLUMN;
                -- indexes, constraints and defaults on the column itself
                -- are dropped with it by Postgres, so they must not count
                -- (counting them kept `enabled` alive via its default).
                SELECT count(*) INTO dependents
                FROM pg_depend d
                JOIN pg_attribute a
                  ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
                JOIN pg_class dep ON dep.oid = d.objid
                WHERE d.refobjid = 'public.notification_preferences'::regclass
                  AND a.attname = col
                  AND dep.relkind IN ('v', 'm');
                IF dependents > 0 THEN
                    RAISE NOTICE 'fe2026120802: keeping notification_preferences.% '
                                 '(% dependent objects)', col, dependents;
                    CONTINUE;
                END IF;
                EXECUTE format(
                    'ALTER TABLE public.notification_preferences DROP COLUMN %I', col
                );
            END LOOP;
        END $$;
        """
    )


def _create_tenant_indexes() -> None:
    for index_name, table, columns in _TENANT_INDEXES:
        wanted = ", ".join(f"'{c.strip()}'" for c in columns.split(","))
        op.execute(
            f"""
            DO $$
            DECLARE
                live_schema text;
            BEGIN
                SELECT table_schema INTO live_schema
                FROM information_schema.tables
                WHERE table_name = '{table}'
                  AND table_schema IN ('apparel', 'public')
                  AND table_type = 'BASE TABLE'
                ORDER BY CASE table_schema WHEN 'apparel' THEN 0 ELSE 1 END
                LIMIT 1;
                IF live_schema IS NULL THEN
                    RETURN;
                END IF;
                IF EXISTS (
                    SELECT 1 FROM (VALUES {", ".join(f"({w})" for w in wanted.split(", "))})
                        AS want(col)
                    WHERE NOT EXISTS (
                        SELECT 1 FROM information_schema.columns c
                        WHERE c.table_schema = live_schema
                          AND c.table_name = '{table}'
                          AND c.column_name = want.col
                    )
                ) THEN
                    RETURN;
                END IF;
                EXECUTE format(
                    'CREATE INDEX IF NOT EXISTS %I ON %I.%I ({columns})',
                    '{index_name}', live_schema, '{table}'
                );
                -- The composite supersedes fe2026120801's tenant-only
                -- index (same leading column); drop it only now that the
                -- composite provably exists in this schema.
                IF EXISTS (
                    SELECT 1 FROM pg_indexes
                    WHERE schemaname = live_schema
                      AND indexname = '{index_name}'
                ) THEN
                    EXECUTE format(
                        'DROP INDEX IF EXISTS %I.%I',
                        live_schema, '{_SUPERSEDED_INDEXES[index_name]}'
                    );
                END IF;
            END $$;
            """
        )


def _validate_retention_checks() -> None:
    for constraint in _RETENTION_CHECKS:
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conrelid = 'public.retention_policies'::regclass
                      AND conname = '{constraint}'
                      AND NOT convalidated
                ) THEN
                    ALTER TABLE public.retention_policies
                        VALIDATE CONSTRAINT {constraint};
                END IF;
            EXCEPTION WHEN undefined_table THEN
                RETURN;
            END $$;
            """
        )


def upgrade() -> None:
    _set_app_search_path(_APP_SEARCH_PATH)
    _drop_dead_pref_columns()
    _create_tenant_indexes()
    for index in _REDUNDANT_INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {index}")
    _validate_retention_checks()


def downgrade() -> None:
    # Re-add the NOT VALID shape: drop + re-add is the only way back, and
    # it is guarded the same way. Data written while validated satisfies
    # the checks, so the re-add cannot fail on existing rows either.
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.retention_policies') IS NULL THEN
                RETURN;
            END IF;
            ALTER TABLE public.retention_policies
                DROP CONSTRAINT IF EXISTS retention_policies_status_allowed;
            ALTER TABLE public.retention_policies
                ADD CONSTRAINT retention_policies_status_allowed
                CHECK (status IN ('active', 'paused')) NOT VALID;
            ALTER TABLE public.retention_policies
                DROP CONSTRAINT IF EXISTS retention_policies_days_bounded;
            ALTER TABLE public.retention_policies
                ADD CONSTRAINT retention_policies_days_bounded
                CHECK (retention_days >= 1 AND retention_days <= 3650) NOT VALID;
        END $$;
        """
    )
    # The redundant indexes are not recreated: they duplicated a unique /
    # partitioned index column-for-column, and nothing targets them by
    # name. Recreating them would only restore write overhead.
    for index_name, table, _columns in _TENANT_INDEXES:
        # Restore fe2026120801's tenant-only index before dropping the
        # composite, so the table never loses its tenant-leading index.
        op.execute(
            f"""
            DO $$
            DECLARE
                live_schema text;
            BEGIN
                SELECT schemaname INTO live_schema FROM pg_indexes
                WHERE indexname = '{index_name}'
                  AND tablename = '{table}'
                LIMIT 1;
                IF live_schema IS NOT NULL THEN
                    EXECUTE format(
                        'CREATE INDEX IF NOT EXISTS %I ON %I.%I (tenant_id)',
                        '{_SUPERSEDED_INDEXES[index_name]}', live_schema, '{table}'
                    );
                    EXECUTE format('DROP INDEX IF EXISTS %I.%I', live_schema, '{index_name}');
                END IF;
            END $$;
            """
        )
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.notification_preferences') IS NULL THEN
                RETURN;
            END IF;
            ALTER TABLE public.notification_preferences
                ADD COLUMN IF NOT EXISTS channel varchar(15);
            ALTER TABLE public.notification_preferences
                ADD COLUMN IF NOT EXISTS enabled boolean DEFAULT true;
            ALTER TABLE public.notification_preferences
                ADD COLUMN IF NOT EXISTS quiet_hours_start timestamptz;
            ALTER TABLE public.notification_preferences
                ADD COLUMN IF NOT EXISTS quiet_hours_end timestamptz;
            ALTER TABLE public.notification_preferences
                ADD COLUMN IF NOT EXISTS workspace_id uuid;
            ALTER TABLE public.notification_preferences
                ADD COLUMN IF NOT EXISTS location_id uuid;
        END $$;
        """
    )
    _set_app_search_path(_OLD_SEARCH_PATH)
