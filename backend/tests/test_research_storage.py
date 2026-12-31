from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import create_engine, text

from app.agents.orchestrator import ResearchRun
from app.database.research import list_runs, save_run


def test_research_history_is_scoped_to_its_owner() -> None:
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE research_runs ("
            "id CHAR(32) PRIMARY KEY, user_id CHAR(32) NOT NULL, instrument VARCHAR(40) NOT NULL, "
            "created_at DATETIME NOT NULL, result JSON NOT NULL)"
        ))
    user_a, user_b = uuid4(), uuid4()
    run = ResearchRun(
        conversation_id=uuid4(), instrument="B-BTC_USDT", timestamp=datetime.now(timezone.utc),
        status="partial", messages=[], errors={"news": "unavailable"}, limitations=["test"],
    )
    save_run(user_a, run, engine)
    assert list_runs(user_a, engine) == [run]
    assert list_runs(user_b, engine) == []
