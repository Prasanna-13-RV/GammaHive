from contextlib import asynccontextmanager
from functools import partial

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai.claude_cli import ClaudeCLIProvider
from app.ai.copilot_cli import CopilotCLIProvider
from app.ai.router import AIRouter
from app.ai.ollama import OllamaProvider
from app.agents.news import NewsClient
from app.api.routes import advisor as advisor_routes, agents, ai, coindcx, executions, health, live, options, paper, settings as settings_routes, strategies, team, telemetry, trading, users
from app.core.config import get_settings
from app.core.telemetry import InboundMiddleware, TelemetryTransport
from app.integrations.coindcx import CoinDCXError, CoinDCXPublicClient
from app.integrations.coindcx_credentials import account_for_user
from app.team.runner import SessionRunner
from app.team.session import Deps

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    timeout = httpx.Timeout(8.0, connect=3.0)
    limits = httpx.Limits(max_connections=10, max_keepalive_connections=5)
    async with (
        httpx.AsyncClient(timeout=timeout, transport=TelemetryTransport(httpx.AsyncHTTPTransport(limits=limits))) as http_client,
        httpx.AsyncClient(trust_env=False, transport=TelemetryTransport(httpx.AsyncHTTPTransport())) as ollama_http,
    ):
        app.state.coindcx = CoinDCXPublicClient(http_client)
        app.state.news = NewsClient(http_client)
        app.state.http_client = http_client
        app.state.ollama = OllamaProvider(ollama_http)
        app.state.claude = ClaudeCLIProvider()
        app.state.copilot = CopilotCLIProvider()
        app.state.ai = AIRouter(app.state.claude, app.state.copilot)
        runner = None
        app.state.runner = None
        if settings.session_runner_enabled:
            runner = SessionRunner(Deps(market=app.state.coindcx, news=app.state.news, ai=app.state.ai,
                                     account_loader=partial(account_for_user, http_client), config=settings))
            app.state.runner = runner
            runner.start()
        try:
            yield
        finally:
            if runner:
                await runner.stop()


app = FastAPI(
    title="GammaHive API",
    version="0.1.0",
    description="Research platform API with read-only CoinDCX market data.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.add_middleware(InboundMiddleware)
app.include_router(telemetry.router)
app.include_router(health.router)
app.include_router(users.router)
app.include_router(coindcx.router)
app.include_router(ai.router)
app.include_router(agents.router)
app.include_router(options.router)
app.include_router(executions.router)
app.include_router(strategies.router)
app.include_router(trading.router)
app.include_router(paper.router)
app.include_router(team.router)
app.include_router(live.router)
app.include_router(advisor_routes.router)
app.include_router(settings_routes.router)
app.add_exception_handler(CoinDCXError, coindcx.coindcx_error_handler)
