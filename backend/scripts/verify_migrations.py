"""Prove the database migrations work on a real PostgreSQL.

Starts a THROWAWAY PostgreSQL server (separate port and data folder, deleted afterwards), then:
  1. runs `alembic upgrade head` on one fresh database,
  2. runs every file in alembic/manual in order (as you would in the Supabase SQL Editor) on another,
  3. compares the two resulting schemas column by column,
  4. smoke-tests the application's storage code against the real database.
Your own databases are never touched.

    cd backend
    .venv\\Scripts\\python.exe scripts\\verify_migrations.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psycopg

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
PORT = int(os.environ.get("VERIFY_PG_PORT", "55432"))
HOME = Path(os.environ.get("LOCAL_POSTGRES_HOME") or Path(os.environ.get("LOCALAPPDATA", "")) / "GammaHive" / "postgres17")
exe = ".exe" if os.name == "nt" else ""
URL = "postgresql://postgres@127.0.0.1:{port}/{db}"


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def schema(db: str) -> dict:
    with psycopg.connect(URL.format(port=PORT, db=db)) as conn:
        cols = conn.execute("""SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns
                               WHERE table_schema = 'public' ORDER BY 1, 2""").fetchall()
        idx = conn.execute("SELECT tablename, indexname FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1, 2").fetchall()
        rls = conn.execute("SELECT relname, relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                           "WHERE n.nspname = 'public' AND relkind = 'r' ORDER BY 1").fetchall()
        version = conn.execute("SELECT version_num FROM public.alembic_version").fetchall()
    return {"columns": cols, "indexes": idx, "rls": rls, "version": version}


def main() -> int:
    for tool in ("initdb", "pg_ctl"):
        if not (HOME / "bin" / (tool + exe)).exists():
            print(f"PostgreSQL tools not found in {HOME}. Set LOCAL_POSTGRES_HOME.")
            return 2
    data = Path(tempfile.mkdtemp(prefix="gh-verify-pg-"))
    ok = False
    started = False
    try:
        r = run([str(HOME / "bin" / ("initdb" + exe)), "-D", str(data / "data"), "-U", "postgres", "-A", "trust", "-E", "UTF8"])
        if r.returncode:
            print(r.stdout, r.stderr)
            return 2
        # No output capture here: the server it starts would keep the pipe open and this call would never return.
        r = subprocess.run([str(HOME / "bin" / ("pg_ctl" + exe)), "-D", str(data / "data"), "-o", f"-p {PORT} -c listen_addresses=127.0.0.1",
                            "-l", str(data / "log.txt"), "-w", "start"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode:
            print("Could not start the scratch server; see", data / "log.txt")
            return 2
        started = True
        with psycopg.connect(URL.format(port=PORT, db="postgres"), autocommit=True) as admin:
            for db in ("gh_alembic", "gh_manual"):
                admin.execute(f"CREATE DATABASE {db}")

        # 1. alembic
        env = {**os.environ, "DATABASE_PROVIDER": "local", "LOCAL_DATABASE_URL": URL.format(port=PORT, db="gh_alembic"),
               "SESSION_RUNNER_ENABLED": "0"}
        r = run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env)
        print("[1] alembic upgrade head:", "OK" if r.returncode == 0 else "FAILED")
        if r.returncode:
            print(r.stdout[-1500:], r.stderr[-2500:])
            return 1

        # 2. the manual SQL files, in order, exactly as pasted into the Supabase SQL Editor
        from app.database.local import SUPABASE_STUBS_SQL
        files = sorted((BACKEND / "alembic" / "manual").glob("0*.sql"))
        with psycopg.connect(URL.format(port=PORT, db="gh_manual"), autocommit=True) as conn:
            conn.execute(SUPABASE_STUBS_SQL)
            for f in files:
                try:
                    conn.execute(f.read_text(encoding="utf-8"))
                    print(f"[2] {f.name}: OK")
                except Exception as error:  # noqa: BLE001
                    print(f"[2] {f.name}: FAILED -> {error}")
                    return 1

        # 3. both routes must give the same database
        a, b = schema("gh_alembic"), schema("gh_manual")
        same = True
        for key in a:
            if a[key] != b[key]:
                same = False
                print(f"[3] DIFFERENCE in {key}:")
                for item in sorted(set(map(str, a[key])) ^ set(map(str, b[key]))):
                    print("     ", item)
        print("[3] alembic schema == manual SQL schema:", "YES" if same else "NO", f"(revision {a['version']})")
        if not same:
            return 1

        # 4. the application's own storage code against the real database
        os.environ.update(env)
        from uuid import uuid4

        from sqlalchemy import create_engine, text

        from app.paper import engine as paper
        from app.paper import store as paper_store
        from app.team import agent_files as af
        from app.team import store
        from app.trading import live, store as live_store
        from app.core.config import Settings

        eng = create_engine(URL.format(port=PORT, db="gh_alembic").replace("postgresql://", "postgresql+psycopg://"))
        user = uuid4()
        with eng.begin() as c:
            c.execute(text("INSERT INTO auth.users (id, email) VALUES (:i, 'x@example.com')"), {"i": user})
        paper_store.save_account(user, paper.new_account(1234), eng)
        assert paper_store.load_account(user, eng).starting_cash == 1234
        store.save_agent(user, af.add_lesson(af.default_file("strategist"), "A real lesson.", __import__("datetime").date.today()), eng)
        assert store.load_agent(user, "strategist", eng).lessons[0].text == "A real lesson."
        pid = store.add_proposal(user, "risk", "max_leverage", 3, 2, "because", eng)
        assert pid and store.add_proposal(user, "risk", "max_leverage", 3, 2, "dup", eng) is None
        store.resolve_proposal(user, pid, True, eng)
        assert store.load_agent(user, "risk", eng).effective()["max_leverage"] == 2
        sid = store.create_session(user, {"interval_minutes": 5}, eng)["id"]
        from uuid import UUID
        for i in range(3):
            store.add_event(UUID(sid), "message", "scout", f"event {i}", {"to": "strategist"}, eng)
        events = store.list_events(UUID(sid), 0, 10, eng)
        assert [e["text"] for e in events] == ["event 0", "event 1", "event 2"] and events[0]["id"] < events[1]["id"]
        assert store.list_events(UUID(sid), events[1]["id"], 10, eng)[0]["text"] == "event 2"
        assert UUID(sid) in store.due_sessions(__import__("datetime").datetime.now(__import__("datetime").timezone.utc), eng)
        cfg = Settings(_env_file=None)

        class Quote:
            pass
        import json
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        ticket = live.Ticket(id=uuid4(), pair="B-SOL_USDT", side="long", margin_currency="USDT", order_type="market", limit_price=None,
                             leverage=2, margin=20, margin_usdt=20, quantity=0.4, notional_usdt=40, quote_price=100, fee_usdt=0.05,
                             slippage_usdt=0.02, cost_pct=0.17, breakeven_price=100.2, created_at=now, expires_at=now + timedelta(minutes=10))
        live_store.save_new(user, ticket, eng)
        assert live_store.claim(user, ticket.id, eng)["status"] == "placing"
        try:
            live_store.claim(user, ticket.id, eng)
            raise AssertionError("a ticket could be claimed twice")
        except ValueError:
            pass
        live_store.finish(ticket.id, "placed", {"state": "filled_protected", "steps": ["ok"]}, eng)
        assert live_store.get(user, ticket.id, eng)["result"]["state"] == "filled_protected"
        print("[4] storage code against real PostgreSQL (paper, agent files, proposals, sessions, events, live tickets): OK")
        ok = True
        return 0
    finally:
        if started:
            run([str(HOME / "bin" / ("pg_ctl" + exe)), "-D", str(data / "data"), "-m", "immediate", "stop"])
            time.sleep(1)
        shutil.rmtree(data, ignore_errors=True)
        print("Scratch server stopped and deleted." if started else "")
        if ok:
            print("ALL MIGRATIONS VERIFIED.")


if __name__ == "__main__":
    sys.exit(main())
