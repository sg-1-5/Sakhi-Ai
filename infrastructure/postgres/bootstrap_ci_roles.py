"""Create the explicitly scoped PostgreSQL roles used by the CI database tests."""

import os
import re

import psycopg
from psycopg import sql


def environment(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} must be set")
    return value


def identifier(name: str) -> str:
    value = environment(name)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise RuntimeError(f"{name} must be a PostgreSQL identifier")
    return value


admin_dsn = environment("CI_DATABASE_ADMIN_DSN")
database = identifier("CI_DATABASE_NAME")
migration_role = identifier("CI_DATABASE_MIGRATION_ROLE")
migration_password = environment("CI_DATABASE_MIGRATION_PASSWORD")
runtime_role = identifier("CI_DATABASE_RUNTIME_ROLE")
runtime_password = environment("CI_DATABASE_RUNTIME_PASSWORD")

with psycopg.connect(admin_dsn, autocommit=True) as connection:
    connection.execute(
        sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
            sql.Identifier(migration_role), sql.Literal(migration_password)
        )
    )
    connection.execute(
        sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
            sql.Identifier(runtime_role), sql.Literal(runtime_password)
        )
    )
    connection.execute(
        sql.SQL("GRANT CONNECT, CREATE ON DATABASE {} TO {}").format(
            sql.Identifier(database), sql.Identifier(migration_role)
        )
    )
    connection.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
            sql.Identifier(database), sql.Identifier(runtime_role)
        )
    )
    connection.execute(
        sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(migration_role))
    )
    connection.execute(
        sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(
            sql.Identifier(migration_role)
        )
    )
