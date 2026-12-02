"""An inclusion belongs to one account, so two accounts can hold the same plan's app.

`plan_application_inclusions` carries a tenant_id and RLS binds it, but the unique
constraint that shipped with it was (plan_id, application_key) — account-free. The
first account to seed a plan's applications therefore took the slot for every other
account on that plan, and the second one to subscribe hit a unique violation. The
production database had already been given the three-column constraint by hand, which
is how this migration found the drift: a backfill written against the shipped
constraint died on the live schema with "no unique or exclusion constraint matching
the ON CONFLICT specification", and the API crash-looped at boot.

This migration makes the two agree. It is idempotent and safe on both shapes: the
account-free constraint is dropped only if it is really account-free, and the
three-column one is created only if it is missing.
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112709"
down_revision = "fe2026112708"
branch_labels = None
depends_on = None

CONSTRAINT = "uq_plan_app_inclusion"


def upgrade() -> None:
    # Drop the account-free constraint only when its definition really lacks the
    # tenant: a blind DROP would take the correct production constraint with it.
    op.execute(
        f"""
        DO $$
        DECLARE
            definition text;
        BEGIN
            SELECT pg_get_constraintdef(oid) INTO definition
            FROM pg_constraint
            WHERE conname = '{CONSTRAINT}'
              AND conrelid = 'plan_application_inclusions'::regclass;

            IF definition IS NOT NULL AND position('tenant_id' in definition) = 0 THEN
                ALTER TABLE plan_application_inclusions DROP CONSTRAINT {CONSTRAINT};
            END IF;
        END
        $$;
        """
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = '{CONSTRAINT}'
                  AND conrelid = 'plan_application_inclusions'::regclass
            ) THEN
                ALTER TABLE plan_application_inclusions
                ADD CONSTRAINT {CONSTRAINT} UNIQUE (tenant_id, plan_id, application_key);
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    """Kept as-is: the account-free shape let one account take another's rights."""
    pass
