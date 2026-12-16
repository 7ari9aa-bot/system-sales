"""Alembic migration invariants.

These are static checks over the migration scripts — no database required.
They exist because two classes of defect here are invisible to the unit suite
and only surface at deploy time, when `alembic upgrade head` is the FIRST step
of the release and its failure blocks everything behind it:

1. A guard expression spliced into a `format()` string instead of being passed
   as an argument puts a raw single quote inside a single-quoted literal, so
   the plpgsql block fails to parse.
2. An index dropped in `downgrade()` but never created in `upgrade()` — the
   `ON CONFLICT` clause that targets it then fails at runtime.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

VERSIONS_DIR = Path(__file__).resolve().parent.parent / "migrations" / "versions"
HARDENING_MIGRATION = VERSIONS_DIR / "b2c3d4e5f6a7_hardening_rls_segments_worker_columns.py"
CHANNEL_IDENTITY_MIGRATION = VERSIONS_DIR / "db6022a13691_secure_channel_identity_routing.py"
TELEGRAM_BOT_IDENTITY_MIGRATION = VERSIONS_DIR / "fbc2a817d901_telegram_bot_identity_uniqueness.py"
TELEGRAM_LEGACY_PAUSE_MIGRATION = (
    VERSIONS_DIR / "a8f41c9d07e2_pause_unverified_telegram_channels.py"
)
CHANNEL_TENANT_ROUTING_MIGRATION = (
    VERSIONS_DIR / "c0a2026f0199_provider_specific_channel_tenant_routing.py"
)
FACEBOOK_PAGE_IDENTITY_MIGRATION = VERSIONS_DIR / "fe2026112302_facebook_page_identity.py"
PAGE_TWO_CAPABILITIES_MIGRATION = VERSIONS_DIR / "fe2026112308_page_one_tenant_two_capabilities.py"


class _RecordingOp:
    """Permissive Alembic `op` stand-in: records execute(), no-ops everything else.

    `upgrade()` of every migration is invoked, so any op method a migration
    happens to use must resolve — otherwise the test fails for an unrelated
    reason and stops being a reliable guard.
    """

    def __init__(self, captured: list[str]) -> None:
        self._captured = captured

    def execute(self, sql, *args, **kwargs) -> None:
        # Plain strings and sa.text(...) alike: a migration that binds
        # parameters goes through op.get_bind().execute(sa.text(...), {...})
        # and its SQL must be captured for the same checks.
        self._captured.append(sql if isinstance(sql, str) else str(sql))

    def get_bind(self):
        # The tree-wide convention: a data migration guards
        # `if bind is None: return` because the recorder has no live
        # catalog/rows. fe2026121602/1604 now follow it too.
        return None

    def f(self, name: str) -> str:
        return name

    def __getattr__(self, name: str):
        return lambda *a, **k: None


def _load_migration(path: Path):
    """Import a migration module and capture everything it sends to op.execute."""
    captured: list[str] = []
    spec = importlib.util.spec_from_file_location("migration_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    module.op = _RecordingOp(captured)
    return module, captured


_DOLLAR_TAG = re.compile(r"\$([A-Za-z_]*)\$")


def _strip_dollar_quoted(sql: str) -> str:
    """Remove dollar-quoted regions, honouring the tag.

    A naive non-greedy regex pairs the opening `$$` of a DO block with the next
    `$g$` inside it, which exposes the body and makes the statement count wrong.
    """
    out: list[str] = []
    i = 0
    while i < len(sql):
        if sql[i] == "'":
            # A single-quoted literal ('' is an escaped quote): a prompt
            # stored by a data migration may contain semicolons that are
            # text, not statement separators.
            i += 1
            while i < len(sql):
                if sql[i] == "'":
                    if sql[i + 1 : i + 2] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            out.append("''")
            continue
        match = _DOLLAR_TAG.match(sql, i)
        if match:
            tag = match.group(0)
            end = sql.find(tag, match.end())
            if end == -1:
                out.append(sql[i:])
                break
            i = end + len(tag)
            continue
        out.append(sql[i])
        i += 1
    return "".join(out)


def _statement_count(sql: str) -> int:
    """Count statements in `sql`, ignoring dollar-quoted function bodies."""
    stripped = _strip_dollar_quoted(sql)
    return len([part for part in stripped.split(";") if part.strip()])


def _all_migrations() -> list[Path]:
    return sorted(p for p in VERSIONS_DIR.glob("*.py") if not p.name.startswith("__"))


def test_no_migration_issues_multiple_statements_per_execute() -> None:
    """asyncpg rejects multiple commands in a single execute().

    Migrations run through asyncpg, whose extended-query protocol accepts one
    statement per call: passing "CREATE INDEX ...; ALTER TABLE ...;" fails with
    `cannot insert multiple commands into a prepared statement`, aborting
    `alembic upgrade head` — the first step of every deploy. This must be
    checked across EVERY migration, not just the newest one: a revision that
    already exists in history still runs on every fresh database and in CI.
    """
    offenders: list[str] = []
    for path in _all_migrations():
        module, captured = _load_migration(path)
        if hasattr(module, "upgrade"):
            module.upgrade()
        for sql in captured:
            count = _statement_count(sql)
            if count > 1:
                offenders.append(f"{path.name} ({count} statements): {sql.strip()[:60]}")
    assert not offenders, "op.execute() called with multiple statements:\n" + "\n".join(offenders)


def test_every_executed_sql_string_parses() -> None:
    """Every string sent to op.execute() must be valid SQL exactly as written.

    The recording harness captures SQL but nothing parses it, so a malformed
    string — e.g. a `DO $$…$$` block whose body itself contains `$$` — sails
    through every local test (fe2026100804 did exactly that) and explodes only
    at `alembic upgrade head` on the first real database, aborting the deploy.
    pglast wraps the same libpg_query grammar Postgres uses, so if it cannot
    parse the string, neither can the migration.
    """
    pglast = pytest.importorskip("pglast", reason="pglast is a dev-only parser")
    offenders: list[str] = []
    for path in _all_migrations():
        module, captured = _load_migration(path)
        if hasattr(module, "upgrade"):
            module.upgrade()
        for sql in captured:
            if "%s" in sql or "%(" in sql or re.search(r"(?<!:):[a-zA-Z_]\w*", sql):
                continue  # parametrized template; the args are bound at runtime
            try:
                pglast.parser.parse_sql(sql)
            except Exception as exc:  # report every parse failure, not just ParseError
                offenders.append(f"{path.name}: {exc}\n  {sql.strip()[:90]}")
    assert not offenders, "SQL that Postgres cannot parse:\n" + "\n".join(offenders)


def test_migration_files_are_importable() -> None:
    """Every migration must at least import — a syntax error blocks the deploy."""
    paths = sorted(p for p in VERSIONS_DIR.glob("*.py") if not p.name.startswith("__"))
    assert paths, "no migrations found"
    for path in paths:
        _load_migration(path)


def test_rls_guards_are_format_arguments_not_spliced() -> None:
    """The guard must reach format() as an argument, never inside the template.

    The original version interpolated the guard into the format string, which
    put `current_setting('app.tenant_id', ...)` inside a single-quoted literal.
    The inner quotes terminate the outer literal, so Postgres rejected the
    whole DO block with `syntax error at or near "app"` and every
    `alembic upgrade head` aborted before applying a single change.
    """
    module, captured = _load_migration(HARDENING_MIGRATION)
    module._rls_do_block()
    assert captured, "_rls_do_block produced no SQL"

    do_block = captured[0]
    # Everything after BEGIN is the loop: it must reference the guards by
    # variable, and must never re-inline a current_setting() call.
    loop_body = do_block.split("BEGIN", 1)[1]
    assert "current_setting" not in loop_body, (
        "guard expression is spliced into the loop body — pass it to format() "
        "as a %s argument instead"
    )
    assert "tenant_guard" in loop_body and "user_guard" in loop_body
    # Dollar-quoted declarations, so the inner quotes need no escaping.
    assert do_block.count("$g$") == 4
    assert "USING (tenant_id = %s" in loop_body


def test_rls_policy_statements_parse() -> None:
    """The CREATE POLICY text the loop generates must be valid SQL."""
    pglast = pytest.importorskip("pglast", reason="pglast is a dev-only parser")
    module, _ = _load_migration(HARDENING_MIGRATION)

    tenant_guard = module._TENANT_GUARD
    user_guard = module._USER_GUARD
    statements = [
        f'CREATE POLICY tenant_isolation ON public."orders" '
        f"USING (tenant_id = {tenant_guard}) WITH CHECK (tenant_id = {tenant_guard})",
        f'CREATE POLICY tenant_isolation ON public."tenant_users" '
        f"USING (tenant_id = {tenant_guard} OR user_id = {user_guard}) "
        f"WITH CHECK (tenant_id = {tenant_guard} OR user_id = {user_guard})",
    ]
    for statement in statements:
        pglast.parser.parse_sql(statement)


def test_tenant_users_keeps_the_user_guard() -> None:
    """`tenant_users` must NOT get the strict tenant-only policy.

    Membership discovery at login runs BEFORE any tenant GUC exists, so the
    strict policy would hide every row and break sign-in. This must agree with
    scripts/provision.py.
    """
    module, _ = _load_migration(HARDENING_MIGRATION)
    assert "tenant_users" in module._USER_GUARDED
    assert "tenant_users" not in module._RLS_EXEMPT


def test_every_dropped_index_was_created() -> None:
    """`downgrade()` must not drop an index `upgrade()` never created.

    Indexes are created both inline in `upgrade()` and inside helper functions
    (e.g. `_segments_table`), so the "created" set is scanned across the whole
    module rather than only the `upgrade()` body.
    """
    source = HARDENING_MIGRATION.read_text(encoding="utf-8")
    downgrade_body = source.split("def downgrade()", 1)[1]
    upgrade_source = source.split("def downgrade()", 1)[0]

    created = set(re.findall(r'create_index\(\s*"([^"]+)"', upgrade_source))
    dropped = set(re.findall(r'drop_index\(\s*"([^"]+)"', downgrade_body))

    missing = dropped - created
    assert not missing, f"downgrade drops indexes never created in upgrade: {missing}"


def test_webhook_replay_index_is_unique() -> None:
    """ON CONFLICT (provider, external_event_id) needs a UNIQUE index.

    The model declares a NON-unique index of the same columns, so without this
    the conflict target cannot be inferred and every inbound webhook fails.
    """
    source = HARDENING_MIGRATION.read_text(encoding="utf-8")
    upgrade_body = source.split("def upgrade()", 1)[1].split("def downgrade()", 1)[0]
    match = re.search(
        r'create_index\(\s*"uq_webhook_events_provider_external"(.*?)\n    \)',
        upgrade_body,
        re.DOTALL,
    )
    assert match, "uq_webhook_events_provider_external is never created in upgrade()"
    assert "unique=True" in match.group(1)


def test_channel_tenant_resolver_is_security_definer() -> None:
    """Pre-tenant tenant resolution must not depend on the RLS GUC.

    `integrations` is FORCE-RLS, so a plain SELECT before the tenant is known
    returns zero rows — every inbound webhook was acknowledged while ingesting
    nothing. The resolver must be SECURITY DEFINER with a pinned search_path
    (the mandatory hardening for SECURITY DEFINER functions).
    """
    pglast = pytest.importorskip("pglast", reason="pglast is a dev-only parser")
    module, _ = _load_migration(CHANNEL_TENANT_ROUTING_MIGRATION)

    sql = module._CHANNEL_TENANT_FN
    assert "SECURITY DEFINER" in sql
    assert "SET search_path = public, pg_temp" in sql
    # Only the tenant id may leave the function — never integrations.config.
    assert "SELECT i.tenant_id" in sql
    assert "credentials" not in sql
    # Both the current lifecycle value and the legacy one must resolve.
    assert "'active', 'connected'" in sql
    assert "WHEN 'telegram' THEN i.config->>'public_key'" in sql
    assert "NOT EXISTS" in sql
    assert "ORDER BY i.created_at" not in sql
    pglast.parser.parse_sql(sql)


def _effective_sql(sql: str) -> str:
    """Normalise for comparison: drop comment lines, collapse whitespace.

    The two copies are allowed to carry different explanatory comments — what
    must not diverge is the SQL that actually runs.
    """
    lines = [line for line in sql.splitlines() if not line.strip().startswith("--")]
    text = " ".join(" ".join(lines).split())
    # Two spellings Postgres treats as the same thing (the dollar-quote tag, and how a function's
    # search_path is written); anything else that differs is a real divergence.
    text = text.replace("$function$", "$fn$")
    text = re.sub(
        r"SET search_path (?:=|TO) '?public'?, '?pg_temp'?",
        "SET search_path = public, pg_temp",
        text,
    )
    # Line wrapping inside parentheses leaves stray spaces; they change nothing.
    return text.replace("( ", "(").replace(" )", ")")


def _latest_resolver_migration() -> Path:
    """The newest migration, by revision order, that redefines resolve_channel_tenant.

    Walks alembic's own revision graph from the head instead of naming a file, so the next
    migration that touches the function is the one provision.py is held to.
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(VERSIONS_DIR.parent))
    script = ScriptDirectory.from_config(config)
    for revision in script.walk_revisions():  # head first, then each ancestor
        path = Path(revision.path)
        if "CREATE OR REPLACE FUNCTION public.resolve_channel_tenant" in path.read_text(
            encoding="utf-8"
        ):
            return path
    raise AssertionError("no migration defines resolve_channel_tenant")


def _defined_resolver_sql(path: Path) -> str:
    """The resolve_channel_tenant statement a migration sends to the database."""
    module, captured = _load_migration(path)
    module.upgrade()
    matches = [
        sql for sql in captured if "CREATE OR REPLACE FUNCTION public.resolve_channel_tenant" in sql
    ]
    assert len(matches) == 1, f"{path.name} defines the resolver {len(matches)} times"
    return matches[0]


def test_resolver_sql_matches_between_migration_and_provision() -> None:
    """The newest migration and scripts/provision.py must converge on one definition.

    They run in either order (CI runs the migrations and THEN provision.py), so a divergence
    would leave the function dependent on which ran last. Held to the NEWEST migration that
    redefines it: pinning an old one let provision.py lag behind and drop Facebook routing.
    """
    import ast

    provision_source = (VERSIONS_DIR.parent.parent / "scripts" / "provision.py").read_text(
        encoding="utf-8"
    )
    provision_sql = None
    for node in ast.walk(ast.parse(provision_source)):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if getattr(target, "id", None) == "CHANNEL_TENANT_FN_SQL":
                    provision_sql = ast.literal_eval(node.value)
    assert provision_sql is not None, "CHANNEL_TENANT_FN_SQL not found in provision.py"
    latest = _defined_resolver_sql(_latest_resolver_migration())
    assert _effective_sql(provision_sql) == _effective_sql(latest)


def test_the_resolver_drift_check_follows_the_newest_definition() -> None:
    """Guards the guard: the newest definition is the Facebook one, not the original."""
    assert _latest_resolver_migration().name.startswith("fe2026101711")


def test_channel_identity_migration_parses_and_fails_closed_on_duplicates() -> None:
    pglast = pytest.importorskip("pglast", reason="pglast is a dev-only parser")
    module, captured = _load_migration(CHANNEL_IDENTITY_MIGRATION)
    module.upgrade()

    assert len(captured) == 3
    for sql in captured:
        pglast.parser.parse_sql(sql)
    assert "CREATE UNIQUE INDEX uq_integrations_active_channel_identity" in captured[1]
    assert "HAVING count(*) > 1" in captured[0]
    assert "reconcile integrations before deploying" in captured[0]
    assert "NOT EXISTS" in captured[2]
    assert "ORDER BY i.created_at" not in captured[2]


def test_telegram_bot_identity_migration_preflights_and_indexes_bot_id() -> None:
    pglast = pytest.importorskip("pglast", reason="pglast is a dev-only parser")
    module, captured = _load_migration(TELEGRAM_BOT_IDENTITY_MIGRATION)
    module.upgrade()

    assert len(captured) == 3
    for sql in captured:
        pglast.parser.parse_sql(sql)
    assert "config->>'bot_id'" in captured[0]
    assert "HAVING count(*) > 1" in captured[0]
    assert "DROP INDEX IF EXISTS public.uq_integrations_active_channel_identity" in captured[1]
    assert "CREATE UNIQUE INDEX uq_integrations_active_channel_identity" in captured[2]
    assert "WHEN provider = 'telegram' THEN config->>'bot_id'" in captured[2]
    assert "provider = 'telegram' AND config->>'bot_id' IS NOT NULL" in captured[2]

    from app.modules.platform.models import Integration

    model_index = next(
        index
        for index in Integration.__table__.indexes
        if index.name == "uq_integrations_active_channel_identity"
    )
    assert "WHEN provider = 'telegram' THEN config->>'bot_id'" in str(model_index.expressions[1])
    assert "provider = 'telegram' AND config->>'bot_id' IS NOT NULL" in str(
        model_index.dialect_options["postgresql"]["where"]
    )


def test_unverified_legacy_telegram_channels_are_paused_until_identity_check() -> None:
    pglast = pytest.importorskip("pglast", reason="pglast is a dev-only parser")
    module, captured = _load_migration(TELEGRAM_LEGACY_PAUSE_MIGRATION)
    module.upgrade()

    assert len(captured) == 1
    pglast.parser.parse_sql(captured[0])
    assert "status = 'reauth_required'" in captured[0]
    assert "status IN ('active', 'connected')" in captured[0]
    assert "config->>'bot_id' IS NULL" in captured[0]


def _declared_columns() -> dict[str, set[str]]:
    """Columns every migration creates, via create_table or add_column."""
    import ast as _ast

    declared: dict[str, set[str]] = {}

    def _add(table: str, col: str) -> None:
        declared.setdefault(table, set()).add(col)

    def _column_name(arg) -> str | None:
        if (
            isinstance(arg, _ast.Call)
            and isinstance(arg.func, _ast.Attribute)
            and arg.func.attr == "Column"
            and arg.args
            and isinstance(arg.args[0], _ast.Constant)
        ):
            return str(arg.args[0].value)
        return None

    for path in _all_migrations():
        tree = _ast.parse(path.read_text(encoding="utf-8"))
        # A migration may share columns between tables through a local helper that
        # returns a list of sa.Column(...) and splat it into create_table(*helper()).
        helpers: dict[str, set[str]] = {}
        for fn in tree.body:
            if isinstance(fn, _ast.FunctionDef):
                cols = {
                    name
                    for sub in _ast.walk(fn)
                    if isinstance(sub, _ast.Call)
                    for name in [_column_name(sub)]
                    if name
                }
                if cols:
                    helpers[fn.name] = cols
        # `for table in ("order_items", "pos_return_lines"): op.add_column(table, ...)`
        loop_tables: dict[str, list[str]] = {}
        for node in _ast.walk(tree):
            if (
                isinstance(node, _ast.For)
                and isinstance(node.target, _ast.Name)
                and isinstance(node.iter, (_ast.Tuple, _ast.List))
            ):
                names = [
                    str(elt.value)
                    for elt in node.iter.elts
                    if isinstance(elt, _ast.Constant) and isinstance(elt.value, str)
                ]
                if names:
                    loop_tables[node.target.id] = names
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call) or not node.args:
                continue
            func = node.func
            if not isinstance(func, _ast.Attribute):
                continue
            if isinstance(node.args[0], _ast.Constant):
                tables = [str(node.args[0].value)]
            elif isinstance(node.args[0], _ast.Name) and node.args[0].id in loop_tables:
                tables = loop_tables[node.args[0].id]
            else:
                continue
            table = tables[0]
            if func.attr == "create_table":
                for arg in node.args[1:]:
                    col = _column_name(arg)
                    if col:
                        _add(table, col)
                    elif (
                        isinstance(arg, _ast.Starred)
                        and isinstance(arg.value, _ast.Call)
                        and isinstance(arg.value.func, _ast.Name)
                    ):
                        for shared in helpers.get(arg.value.func.id, ()):
                            _add(table, shared)
                    elif isinstance(arg, _ast.Call) and isinstance(arg.func, _ast.Name):
                        # A helper returning ONE column: _tenant_fk(), _id().
                        for shared in helpers.get(arg.func.id, ()):
                            _add(table, shared)
            elif func.attr == "add_column" and len(node.args) > 1:
                col = _column_name(node.args[1])
                if col:
                    for each in tables:
                        _add(each, col)
            elif func.attr == "execute":
                # Some migrations add a column with raw DDL (ADD COLUMN IF NOT EXISTS, which
                # alembic's add_column cannot express). The AST saw no add_column and reported the
                # model's column as drift: tenant_settings_history.source, added by fe2026112505.
                for m in re.finditer(
                    r"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?([a-z_][a-z0-9_]*)"
                    r"\s+ADD\s+COLUMN\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-z_][a-z0-9_]*)",
                    table,
                    re.I,
                ):
                    _add(m.group(1), m.group(2))
    return declared


# Tables whose DDL lives inside a plpgsql DO block, so the AST cannot see their
# columns: e1f2a3b4c5d6 creates/alters `notifications` conditionally
# (CREATE TABLE ... ELSE ALTER TABLE ... ADD COLUMN IF NOT EXISTS). Listed
# explicitly rather than weakening the check for every table.
_DYNAMIC_DDL_TABLES = frozenset({"notifications"})


def test_every_model_column_is_created_by_a_migration() -> None:
    """Model/migration drift fails at RUNTIME, not at import.

    A column on the model that no migration creates surfaces as
    `UndefinedColumnError` on the first INSERT — which is exactly how the
    ai_budget_reservations model came to declare workspace_id/location_id
    (from a mixin) that its migration never created. This catches that class of
    drift statically, before a deploy.
    """
    from app.core.model_registry import Base

    declared = _declared_columns()
    assert declared, "no create_table/add_column found — the parser is broken"

    problems: list[str] = []
    for table, columns in declared.items():
        model = Base.metadata.tables.get(table)
        if model is None or table in _DYNAMIC_DDL_TABLES:
            continue
        missing = sorted(set(model.c.keys()) - columns)
        if missing:
            problems.append(f"{table}: model declares {missing} that no migration creates")

    assert not problems, "model/migration column drift: " + "; ".join(problems)


async def test_not_null_server_defaults_exist_in_the_database(db) -> None:
    """A model that declares a server_default for a NOT NULL column the database
    created without one makes SQLAlchemy omit that column from the INSERT, so
    every insert fails with NotNullViolationError.

    This is exactly how `notifications.channel` was broken: the model declared
    `server_default="inapp"`, the table was created `NOT NULL` with no default,
    and `NotificationService.create()` could never insert a row. The AST guard
    above cannot see it because `notifications`' DDL lives in a plpgsql DO
    block, so this one checks the live schema instead.

    Only NOT NULL columns are checked. A missing default on a nullable column is
    harmless (the INSERT just writes NULL), so flagging those would be noise.
    """
    from sqlalchemy import text

    from app.core.model_registry import Base

    rows = (
        await db.execute(
            text(
                "SELECT table_name, column_name, column_default "
                "FROM information_schema.columns WHERE table_schema = 'public'"
            )
        )
    ).all()
    db_columns = {(table, column): default for table, column, default in rows}
    db_tables = {table for table, _ in db_columns}
    assert db_columns, "information_schema returned no columns — migrations not applied?"

    problems: list[str] = []
    for table_name, table in Base.metadata.tables.items():
        if table_name not in db_tables:
            continue
        for column in table.c:
            # A Python-side default supplies the value client-side, so a missing
            # database default cannot break the INSERT.
            if column.server_default is None or column.default is not None:
                continue
            if column.nullable:
                continue
            # An IDENTITY column is database-supplied by construction: the
            # INSERT may omit it exactly like a server default, and
            # information_schema's column_default is NULL for it because
            # identity generation is a separate mechanism. Exempting it does
            # not weaken the guard — the AST check above still requires the
            # migration to have created the column.
            if column.identity is not None:
                continue
            key = (table_name, column.name)
            if key in db_columns and db_columns[key] is None:
                problems.append(f"{table_name}.{column.name}")

    assert not problems, (
        "model declares server_default for NOT NULL column(s) that the database "
        "has no default for; SQLAlchemy omits them on INSERT: " + ", ".join(sorted(problems))
    )


# ------------------------------------------------------ Supabase anon leak --
#
# Supabase grants `anon` and `authenticated` full DML on every table in
# `public`, and `pg_default_acl` grants the same on every FUTURE table. `anon`
# is the key that ships in public client bundles, so it is not a secret.
#
# RLS absorbed most of it — 93 tables are FORCE RLS with a tenant policy that
# yields no rows without the GUC — but the tables WITHOUT RLS had no backstop.
# Verified against production before f1a2b3c4d5e6: the public anon key could
# read `users` (password hashes), `refresh_tokens` (live session tokens) and
# `tenants`. These two tests keep that closed.

_ANON_ROLES = ("anon", "authenticated")


async def test_anon_and_authenticated_hold_no_public_privileges(db) -> None:
    """No privilege of any kind for the public anon roles on `public`."""
    from sqlalchemy import text

    present = {
        name
        for (name,) in (
            await db.execute(
                text("SELECT rolname FROM pg_roles WHERE rolname = ANY(:roles)"),
                {"roles": list(_ANON_ROLES)},
            )
        ).all()
    }
    if not present:
        pytest.skip("anon/authenticated do not exist here (plain Postgres, not Supabase)")

    rows = (
        await db.execute(
            text(
                "SELECT grantee, privilege_type, count(DISTINCT table_name) AS tables "
                "FROM information_schema.role_table_grants "
                "WHERE table_schema = 'public' AND grantee = ANY(:roles) "
                "GROUP BY 1, 2 ORDER BY 1, 2"
            ),
            {"roles": list(present)},
        )
    ).all()

    assert not rows, (
        "anon/authenticated still hold privileges on public tables "
        f"(the anon key is public, so this is a data leak): {rows}"
    )


async def test_new_public_tables_are_not_granted_to_anon(db) -> None:
    """Default privileges must not hand future tables to the public anon roles.

    This is the mechanism that made all 105 tables world-readable: every table
    created by the migration role inherited `anon=arwdDxtm`. Fixing only the
    existing grants would let the very next migration reopen the hole.
    """
    from sqlalchemy import text

    rows = (
        await db.execute(
            text(
                "SELECT defaclobjtype, defaclacl::text AS acl "
                "FROM pg_default_acl "
                "WHERE pg_get_userbyid(defaclrole) = current_user "
                "AND defaclnamespace = 'public'::regnamespace"
            )
        )
    ).all()
    if not rows:
        pytest.skip("no default ACLs for the current role in public")

    leaked = [
        f"{objtype}: {acl}" for objtype, acl in rows if "anon=" in acl or "authenticated=" in acl
    ]
    assert not leaked, (
        f"default privileges still grant the public anon roles on new public objects: {leaked}"
    )


# ------------------------------------------- timestamp timezone drift ------
#
# A model that declares a bare `mapped_column()` for a datetime infers a NAIVE
# DateTime, while the migration may have created `timestamptz`. SQLAlchemy then
# sends a naive bind for a column asyncpg expects to be aware (or the reverse),
# and the failure surfaces only when something finally WRITES the column:
#
#   asyncpg.exceptions.DataError: invalid input for query argument $1:
#   datetime.datetime(2026, 9, 20, 13, 7, 23...)
#   (can't subtract offset-naive and offset-aware datetimes)
#
# That is how `segments.last_evaluated_at` was broken: the migration created
# `sa.DateTime(timezone=True)`, the model declared `mapped_column(nullable=True)`,
# and nothing called `SegmentService.evaluate` until the job runner existed — so
# the defect sat latent for the whole life of the table.
#
# The column-parity guard above compares NAMES only, which is why it missed it.

_TS_MIGRATION_CACHE: dict[tuple[str, str], bool] | None = None


def _migration_datetime_timezone() -> dict[tuple[str, str], bool]:
    """(table, column) -> is timezone-aware, from every migration's DDL."""
    global _TS_MIGRATION_CACHE
    if _TS_MIGRATION_CACHE is not None:
        return _TS_MIGRATION_CACHE

    import ast as _ast

    found: dict[tuple[str, str], bool] = {}

    def _is_datetime_call(node) -> bool | None:
        """True/False for a sa.DateTime(...) call, None when it is not one."""
        if not isinstance(node, _ast.Call):
            return None
        fn = node.func
        name = getattr(fn, "attr", None) or getattr(fn, "id", None)
        if name != "DateTime":
            return None
        for kw in node.keywords:
            if kw.arg == "timezone":
                return bool(getattr(kw.value, "value", True))
        return False  # sa.DateTime() with no timezone= is naive

    def _column(node) -> tuple[str, bool] | None:
        if not (
            isinstance(node, _ast.Call)
            and getattr(node.func, "attr", None) == "Column"
            and node.args
            and isinstance(node.args[0], _ast.Constant)
        ):
            return None
        for arg in node.args[1:]:
            tz = _is_datetime_call(arg)
            if tz is not None:
                return str(node.args[0].value), tz
        return None

    for path in _all_migrations():
        tree = _ast.parse(path.read_text(encoding="utf-8"))
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            attr = getattr(node.func, "attr", None)
            if attr == "create_table" and node.args:
                table = getattr(node.args[0], "value", None)
                if not isinstance(table, str):
                    continue
                for arg in node.args[1:]:
                    parsed = _column(arg)
                    if parsed:
                        found[(table, parsed[0])] = parsed[1]
            elif attr == "add_column" and len(node.args) > 1:
                table = getattr(node.args[0], "value", None)
                parsed = _column(node.args[1])
                if isinstance(table, str) and parsed:
                    found[(table, parsed[0])] = parsed[1]

    _TS_MIGRATION_CACHE = found
    return found


def _import_all_model_modules() -> None:
    """Base.metadata fills LAZILY: a table only appears once its defining
    module is imported. Without this walk the timezone guard below passed
    vacuously for every model file no test happened to import — the exact
    mechanism that let tenant_restore_jobs / notification_digests /
    dr_policy / source_of_truth_policies drift unnoticed."""
    import importlib
    import pkgutil

    import app.modules as pkg

    for _finder, name, _ispkg in pkgutil.walk_packages(pkg.__path__, "app.modules."):
        importlib.import_module(name)


def test_model_and_migration_agree_on_timestamp_timezone() -> None:
    """A naive/aware mismatch here fails only when the column is first written."""
    from sqlalchemy import DateTime

    from app.core.model_registry import Base

    _import_all_model_modules()
    declared = _migration_datetime_timezone()
    assert declared, "no DateTime columns found in the migrations — parser broken"
    assert len(Base.metadata.tables) >= 100, (
        "model metadata looks only partially loaded — this guard would pass "
        "vacuously; investigate the module walk"
    )

    problems: list[str] = []
    for table_name, table in Base.metadata.tables.items():
        for column in table.c:
            if not isinstance(column.type, DateTime):
                continue
            key = (table_name, column.name)
            if key not in declared:
                continue  # created inside a DO block; the name guard covers it
            model_tz = bool(column.type.timezone)
            if model_tz != declared[key]:
                problems.append(
                    f"{table_name}.{column.name}: model says "
                    f"timezone={model_tz}, migration created timezone={declared[key]}"
                )

    assert not problems, (
        "model/migration timestamp timezone drift — the write will fail at "
        "runtime with 'can't subtract offset-naive and offset-aware datetimes': "
        + "; ".join(problems)
    )


def test_the_timezone_guard_can_actually_fail() -> None:
    """Guard against a vacuous pass.

    The migrations happen to use `timezone=True` for every datetime column, so
    there is no naive one to point at — that is the desired state, not a broken
    parser. What must hold is that the parser sees a meaningful number of them,
    otherwise the guard above would pass by finding nothing.
    """
    declared = _migration_datetime_timezone()
    assert len(declared) >= 10, (
        f"the parser found only {len(declared)} DateTime columns in the "
        "migrations — it is probably broken, which would make the guard vacuous"
    )
    assert any(tz for tz in declared.values()), (
        "the parser found no timezone-aware DateTime columns at all"
    )


def test_facebook_page_identity_migration_keys_the_page_not_just_the_provider() -> None:
    pglast = pytest.importorskip("pglast", reason="pglast is a dev-only parser")
    module, captured = _load_migration(FACEBOOK_PAGE_IDENTITY_MIGRATION)
    module.upgrade()

    assert len(captured) == 4
    for sql in captured:
        pglast.parser.parse_sql(sql)

    preflight = captured[0]
    # Both duplicates are reported before anything is dropped: a Facebook Page twice, and the
    # same Page split across Facebook and Messenger.
    assert "HAVING count(*) > 1" in preflight
    assert "duplicate active Facebook Page identities" in preflight
    assert "across Facebook and Messenger" in preflight

    identity = captured[2]
    assert "WHEN provider = 'facebook' THEN config->>'page_id'" in identity
    assert "provider = 'facebook' AND config->>'page_id' IS NOT NULL" in identity

    page_index = captured[3]
    assert "CREATE UNIQUE INDEX uq_integrations_active_page_identity" in page_index
    assert "provider IN ('messenger', 'facebook')" in page_index
    assert "COALESCE(config->>'page_id', config->>'account_id')" in page_index


def test_one_workspace_may_run_facebook_and_messenger_on_the_same_page() -> None:
    pglast = pytest.importorskip("pglast", reason="pglast is a dev-only parser")
    module, captured = _load_migration(PAGE_TWO_CAPABILITIES_MIGRATION)
    module.upgrade()
    for sql in captured:
        pglast.parser.parse_sql(sql)

    joined = "\n".join(captured)
    # The Page-alone index is what made the second capability impossible: it is gone.
    assert "DROP INDEX IF EXISTS public.uq_integrations_active_page_identity" in joined
    index = next(sql for sql in captured if "CREATE UNIQUE INDEX" in sql)
    # Keyed on (provider, Page): a Page cannot carry the same function twice, but may carry two.
    assert "uq_integrations_active_page_provider" in index
    assert "ON public.integrations (provider," in index
    assert "COALESCE(config->>'page_id', config->>'account_id')" in index


def test_a_page_still_belongs_to_one_workspace_only() -> None:
    """The index no longer says it, so the trigger must: a SECOND workspace is refused."""
    module, captured = _load_migration(PAGE_TWO_CAPABILITIES_MIGRATION)
    module.upgrade()
    function = next(sql for sql in captured if "RETURNS trigger" in sql)
    assert "other.tenant_id <> NEW.tenant_id" in function
    assert "ERRCODE = '23505'" in function
    # Two workspaces linking at once must serialise on the Page, or both would pass the check.
    assert "pg_advisory_xact_lock" in function
    trigger = next(sql for sql in captured if "CREATE TRIGGER" in sql)
    assert "BEFORE INSERT OR UPDATE" in trigger


def test_the_model_declares_the_page_provider_index_not_the_page_alone_index() -> None:
    from app.modules.platform.models import Integration

    by_name = {index.name: index for index in Integration.__table__.indexes}
    assert "uq_integrations_active_page_identity" not in by_name
    identity = str(by_name["uq_integrations_active_channel_identity"].expressions[1])
    assert "WHEN provider = 'facebook' THEN config->>'page_id'" in identity

    page = by_name["uq_integrations_active_page_provider"]
    assert str(page.expressions[0]).endswith("provider")
    assert "COALESCE(config->>'page_id', config->>'account_id')" in str(page.expressions[1])


def test_the_migration_chain_has_one_head_and_no_duplicate_revision_ids() -> None:
    """Two files sharing a revision id make Alembic silently run only one of them.

    That is how a migration that creates a table could be skipped on a fresh database while every
    test stayed green. One head, and every revision id declared exactly once.
    """
    import re

    declared: dict[str, list[str]] = {}
    for path in sorted(VERSIONS_DIR.glob("*.py")):
        match = re.search(r'^revision\s*(?::[^=]+)?=\s*"([^"]+)"', path.read_text(), re.M)
        if match:
            declared.setdefault(match.group(1), []).append(path.name)
    duplicated = {rev: files for rev, files in declared.items() if len(files) > 1}
    assert not duplicated, f"revision ids declared more than once: {duplicated}"

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(VERSIONS_DIR.parent.parent / "alembic.ini"))
    config.set_main_option("script_location", str(VERSIONS_DIR.parent))
    heads = ScriptDirectory.from_config(config).get_heads()
    assert len(heads) == 1, f"the migration chain has several heads: {heads}"
