"""Alembic async environment.

Uses DATABASE_URL_ADMIN (direct connection) for migrations — never the
transaction-mode pooler, because DDL and advisory locks need a real session.
"""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from migrations.search_path import (
    VERSION_TABLE_SCHEMA,
    apply_migration_search_path,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Complete model metadata (registers every module's models).
from app.core.model_registry import Base  # noqa: E402

target_metadata = Base.metadata


def _database_url() -> str:
    settings = get_settings()
    url = settings.database_url_admin or settings.database_url
    # Alembic runs sync-style over async engine; asyncpg driver is correct here.
    return url


def run_migrations_offline() -> None:
    # Offline mode emits bare SQL and cannot SET a search_path on the
    # connection that will run it: whoever applies the output must run it
    # with the migration search_path (see migrations/search_path.py), or
    # bare names resolve to whatever that connection's path says.
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        version_table_schema=VERSION_TABLE_SCHEMA,
    )
    with context.begin_transaction():
        context.run_migrations()


def _configure_connection(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        version_table_schema=VERSION_TABLE_SCHEMA,
    )


def _do_run_migrations(connection: Connection) -> None:
    # Two-schema reconciliation (2026-12-06): resolve bare names the way
    # the application does before Alembic configures its context.
    apply_migration_search_path(connection)
    _configure_connection(connection)
    with context.begin_transaction():
        context.run_migrations()


async def _run_async_migrations() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _database_url()
    connectable = async_engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)

    async with connectable.connect() as connection:
        await connection.run_sync(_do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(_run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
