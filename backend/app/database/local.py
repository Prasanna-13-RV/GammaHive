"""Helpers for running against a plain local PostgreSQL instead of Supabase.

Supabase provides the ``auth`` schema, ``auth.uid()`` and the ``anon`` /
``authenticated`` / ``service_role`` roles. Migrations reference them, so local
mode creates minimal stand-ins. Authentication itself still goes through Supabase.
"""
from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.engine import Connection, make_url

from app.core.config import get_settings

logger = logging.getLogger(__name__)

SUPABASE_STUBS_SQL = """
CREATE SCHEMA IF NOT EXISTS auth;
CREATE TABLE IF NOT EXISTS auth.users (id uuid PRIMARY KEY, email text);
CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
$$;
DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE 'CREATE ROLE ' || quote_ident(r) || ' NOLOGIN';
        END IF;
    END LOOP;
END $$;
"""

_known_users: set[UUID] = set()


def ensure_local_database(url: str) -> None:
    target = make_url(url)
    database = target.database
    if not database:
        raise RuntimeError("LOCAL_DATABASE_URL must include a database name.")
    admin = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            exists = connection.exec_driver_sql(
                "SELECT 1 FROM pg_database WHERE datname = %s", (database,)
            ).scalar()
            if not exists:
                connection.exec_driver_sql('CREATE DATABASE "' + database.replace('"', '""') + '"')
                logger.info("Created local database %s", database)
    finally:
        admin.dispose()


def install_supabase_stubs(connection: Connection) -> None:
    connection.exec_driver_sql(SUPABASE_STUBS_SQL)
    connection.commit()


def ensure_local_user(user_id: UUID, email: str | None) -> None:
    """Mirror a Supabase-authenticated user into the local auth.users stub so foreign keys hold."""
    settings = get_settings()
    if settings.uses_supabase_database or user_id in _known_users:
        return
    from app.database.research import get_engine

    try:
        with get_engine().begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO auth.users (id, email) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
                (user_id, email),
            )
        _known_users.add(user_id)
    except Exception:  # noqa: BLE001 - never block authentication on the local mirror
        logger.warning("Could not mirror user into local database.", exc_info=True)
