"""Opt-in SQL tests against the approved disposable local database."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


@pytest.fixture(scope="module")
def pg():
    url = os.getenv("GAMMAHIVE_CREDENTIALS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set GAMMAHIVE_CREDENTIALS_TEST_DATABASE_URL to the disposable local test database.")
    parsed = make_url(url)
    if parsed.host not in ("127.0.0.1", "localhost", "::1") or parsed.database != "gammahive_vault_validation":
        pytest.fail("Credential SQL tests require the approved disposable local database.")
    engine = create_engine(parsed)
    script = (Path(__file__).resolve().parents[1] / "alembic" / "manual" / "supabase_coindcx_credentials.sql").read_text()
    with engine.raw_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute("CREATE SCHEMA auth; CREATE TABLE auth.users (id uuid PRIMARY KEY)")
            cursor.execute(script)
    yield engine
    engine.dispose()


def test_server_only_per_user_storage_and_user_deletion(pg):
    owner, other, rev_a, rev_b = uuid4(), uuid4(), uuid4(), uuid4()
    with pg.begin() as conn:
        conn.execute(text("INSERT INTO auth.users(id) VALUES (:a),(:b)"), {"a": owner, "b": other})
        assert not conn.scalar(text("SELECT has_table_privilege('service_role',"
                                    "'public.gammahive_coindcx_credentials','SELECT')"))
        assert not conn.scalar(text("SELECT has_function_privilege('authenticated',"
                                    "'public.gammahive_coindcx_load(uuid)','EXECUTE')"))
        assert conn.scalar(text("SELECT has_function_privilege('service_role',"
                                "'public.gammahive_coindcx_load(uuid)','EXECUTE')"))
        conn.exec_driver_sql("SET LOCAL ROLE service_role")
        for user, blob, revision in ((owner, "cipher-a", rev_a), (other, "cipher-b", rev_b)):
            conn.execute(text("SELECT public.gammahive_coindcx_store(:u,:blob,:rev)"),
                         {"u": user, "blob": blob, "rev": revision})
        assert conn.scalar(text("SELECT public.gammahive_coindcx_load(:u)"), {"u": owner}) == {
            "ciphertext": "cipher-a", "revision": str(rev_a)}
        assert conn.scalar(text("SELECT public.gammahive_coindcx_load(:u)"), {"u": other}) == {
            "ciphertext": "cipher-b", "revision": str(rev_b)}
        assert conn.scalar(text("SELECT public.gammahive_coindcx_status(:u)"), {"u": uuid4()}) is False
        conn.execute(text("SELECT public.gammahive_coindcx_delete(:u)"), {"u": owner})
        assert conn.scalar(text("SELECT public.gammahive_coindcx_load(:u)"), {"u": owner}) is None
        conn.exec_driver_sql("RESET ROLE")
        conn.execute(text("DELETE FROM auth.users WHERE id=:u"), {"u": other})
        assert conn.scalar(text("SELECT public.gammahive_coindcx_load(:u)"), {"u": other}) is None


def test_concurrent_updates_keep_revision_and_ciphertext_together(pg):
    user = uuid4()
    with pg.begin() as conn:
        conn.execute(text("INSERT INTO auth.users(id) VALUES (:u)"), {"u": user})
    pairs = [("cipher-a", uuid4()), ("cipher-b", uuid4())]

    def store(pair):
        with pg.begin() as conn:
            conn.execute(text("SELECT public.gammahive_coindcx_store(:u,:blob,:rev)"),
                         {"u": user, "blob": pair[0], "rev": pair[1]})

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(store, pairs))
    with pg.begin() as conn:
        result = conn.scalar(text("SELECT public.gammahive_coindcx_load(:u)"), {"u": user})
        assert (result["ciphertext"], result["revision"]) in [(blob, str(rev)) for blob, rev in pairs]
