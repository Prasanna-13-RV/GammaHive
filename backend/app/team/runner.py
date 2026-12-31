import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID

from starlette.concurrency import run_in_threadpool

from app.team import store
from app.team.session import Deps, run_cycle

logger = logging.getLogger(__name__)


class SessionRunner:
    """Background loop: starts a cycle for every running session whose next cycle is due."""

    def __init__(self, deps: Deps, poll_seconds: float = 10) -> None:
        self.deps, self.poll, self.active, self._task = deps, poll_seconds, set(), None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _one(self, session_id: UUID) -> None:
        try:
            await run_cycle(self.deps, session_id)
        except Exception:  # noqa: BLE001
            logger.exception("Session cycle failed")
        finally:
            self.active.discard(session_id)

    async def _loop(self) -> None:
        while True:
            try:
                for sid in await run_in_threadpool(store.due_sessions, datetime.now(timezone.utc), self.deps.engine):
                    if sid not in self.active:
                        self.active.add(sid)
                        asyncio.create_task(self._one(sid))
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - e.g. database temporarily unreachable
                logger.warning("Session runner could not poll (%s).", type(error).__name__)
            await asyncio.sleep(self.poll)
