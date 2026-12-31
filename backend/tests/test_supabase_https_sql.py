"""Opt-in integration tests for the disposable local PostgreSQL database."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from app.database.base import Base
from app.database import models  # noqa: F401


@pytest.fixture(scope="module")
def pg():
    url = os.getenv("GAMMAHIVE_HTTPS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set GAMMAHIVE_HTTPS_TEST_DATABASE_URL to an empty disposable local test database.")
    parsed = make_url(url)
    if parsed.host not in ("127.0.0.1", "localhost", "::1") or parsed.database != "gammahive_https_validation":
        pytest.fail("HTTPS SQL tests require the approved disposable local database.")
    engine = create_engine(parsed)
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE SCHEMA auth")
        conn.exec_driver_sql("CREATE TABLE auth.users (id uuid PRIMARY KEY)")
    Base.metadata.create_all(engine)
    script = (Path(__file__).resolve().parents[1] / "alembic" / "manual" / "supabase_https_functions.sql").read_text()
    with engine.raw_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(script)
    yield engine
    engine.dispose()


def test_functions_are_private_and_readiness_checks_grants(pg):
    with pg.begin() as conn:
        assert not conn.scalar(text("SELECT has_function_privilege('authenticated',"
                                    "'public.gammahive_https_ready()', 'EXECUTE')"))
        assert conn.scalar(text("SELECT has_function_privilege('service_role',"
                                "'public.gammahive_https_ready()', 'EXECUTE')"))
        conn.exec_driver_sql("GRANT USAGE ON SCHEMA public TO service_role")
        conn.exec_driver_sql("SET LOCAL ROLE service_role")
        assert conn.scalar(text("SELECT public.gammahive_https_ready()")) is False
        conn.exec_driver_sql("RESET ROLE")
        conn.exec_driver_sql("GRANT SELECT, INSERT ON public.research_runs, public.manual_executions, public.strategies, public.strategy_versions TO service_role")
        conn.exec_driver_sql("GRANT SELECT, INSERT, UPDATE ON public.paper_accounts, public.agent_proposals, public.risk_settings, public.trade_proposals, public.live_orders TO service_role")
        conn.exec_driver_sql("GRANT SELECT, INSERT, UPDATE, DELETE ON public.agent_files, public.trading_sessions TO service_role")
        conn.exec_driver_sql("GRANT SELECT, INSERT, DELETE ON public.session_events TO service_role")
        conn.exec_driver_sql("GRANT USAGE, SELECT ON SEQUENCE public.session_events_id_seq TO service_role")
        conn.exec_driver_sql("SET LOCAL ROLE service_role")
        assert conn.scalar(text("SELECT public.gammahive_https_ready()")) is True


def _user(conn):
    user = uuid4()
    conn.execute(text("INSERT INTO auth.users (id) VALUES (:id)"), {"id": user})
    return user


def test_strategy_creation_is_atomic_and_versions_are_serialized(pg):
    now = datetime.now(timezone.utc)
    strategy, first_version = uuid4(), uuid4()
    with pg.begin() as conn:
        owner = _user(conn)
        other = _user(conn)
        conn.execute(text("SELECT public.gammahive_create_strategy(:owner,:strategy,:version,'name','hypothesis','{}',:at)"),
                     {"owner": owner, "strategy": strategy, "version": first_version, "at": now})
    bad_strategy = uuid4()
    with pytest.raises(IntegrityError):
        with pg.begin() as conn:
            conn.execute(text("SELECT public.gammahive_create_strategy(:owner,:strategy,:version,'bad','h','{}',:at)"),
                         {"owner": owner, "strategy": bad_strategy, "version": first_version, "at": now})
    with pg.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM public.strategies WHERE id=:id"), {"id": bad_strategy}) == 0
        denied = conn.scalar(text("SELECT public.gammahive_add_strategy_version(:owner,:strategy,:version,'h','{}',:at)"),
                             {"owner": other, "strategy": strategy, "version": uuid4(), "at": now})
        assert denied == {"error": "not_found"}

    def add(_):
        with pg.begin() as conn:
            return conn.scalar(text("SELECT public.gammahive_add_strategy_version(:owner,:strategy,:version,'h','{}',:at)"),
                               {"owner": owner, "strategy": strategy, "version": uuid4(), "at": now})["version"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(add, range(2))) == [2, 3]


def test_strategy_version_limit_is_enforced(pg):
    strategy, now = uuid4(), datetime.now(timezone.utc)
    with pg.begin() as conn:
        owner = _user(conn)
        conn.execute(text("SELECT public.gammahive_create_strategy(:owner,:strategy,:version,'name','h','{}',:at)"),
                     {"owner": owner, "strategy": strategy, "version": uuid4(), "at": now})
        conn.execute(text("""INSERT INTO public.strategy_versions
            (id,strategy_id,version,hypothesis,parameters,created_at)
            SELECT gen_random_uuid(),:strategy,n,'h','{}',:at FROM generate_series(2,100) n"""),
                     {"strategy": strategy, "at": now})
        result = conn.scalar(text("SELECT public.gammahive_add_strategy_version(:owner,:strategy,:version,'h','{}',:at)"),
                             {"owner": owner, "strategy": strategy, "version": uuid4(), "at": now})
        assert result == {"error": "limit"}
        assert conn.scalar(text("SELECT count(*) FROM public.strategy_versions WHERE strategy_id=:id"),
                           {"id": strategy}) == 100


def test_agent_proposal_compare_and_swap_is_atomic(pg):
    proposal = uuid4()
    with pg.begin() as conn:
        owner = _user(conn)
        conn.execute(text("INSERT INTO public.agent_files VALUES (:owner,'risk','current',now())"), {"owner": owner})
        conn.execute(text("""INSERT INTO public.agent_proposals
            (id,user_id,agent_id,param,new_value,reason,status,created_at)
            VALUES (:id,:owner,'risk','x',1,'reason','pending',now())"""), {"id": proposal, "owner": owner})
        fn = text("SELECT public.gammahive_resolve_agent_proposal(:owner,:id,true,:expected,'changed')")
        assert conn.scalar(fn, {"owner": owner, "id": proposal, "expected": "stale"}) == "retry"
        assert conn.scalar(text("SELECT status FROM public.agent_proposals WHERE id=:id"), {"id": proposal}) == "pending"
        assert conn.scalar(fn, {"owner": owner, "id": proposal, "expected": "current"}) == "ok"
        assert conn.scalar(text("SELECT content FROM public.agent_files WHERE user_id=:owner"), {"owner": owner}) == "changed"
        assert conn.scalar(fn, {"owner": owner, "id": proposal, "expected": "changed"}) == "handled"


def test_risk_assessment_rechecks_settings_and_status(pg):
    proposal = uuid4()
    with pg.begin() as conn:
        owner = _user(conn)
        conn.execute(text("INSERT INTO public.risk_settings VALUES (:owner,'{}',false,now())"), {"owner": owner})
        conn.execute(text("""INSERT INTO public.trade_proposals
            (id,user_id,details,status,created_at,updated_at)
            VALUES (:id,:owner,'{}','DRAFT',now(),now())"""), {"id": proposal, "owner": owner})
        call = text("""SELECT public.gammahive_record_risk_assessment(
            :owner,:id,CAST(:settings AS jsonb),CAST(:assessment AS jsonb),now())""")
        args = {"owner": owner, "id": proposal, "settings": json.dumps({"limits": {}, "paused": True}),
                "assessment": json.dumps({"decision": "blocked"})}
        assert conn.scalar(call, args) == "retry"
        assert conn.scalar(text("SELECT last_assessment FROM public.trade_proposals WHERE id=:id"), {"id": proposal}) is None
        args["settings"] = json.dumps({"limits": {}, "paused": False})
        assert conn.scalar(call, args)["last_assessment"] == {"decision": "blocked"}
        conn.execute(text("UPDATE public.trade_proposals SET status='USER_CANCELLED' WHERE id=:id"), {"id": proposal})
        assert conn.scalar(call, args) == "cancelled"
