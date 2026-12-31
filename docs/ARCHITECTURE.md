# Architecture

## Principles

- Begin as a modular monolith: one Next.js web application and one FastAPI application.
- Keep market-data, AI, strategy, risk, and trading responsibilities in separate backend modules as they are introduced.
- Treat external data and all AI output as untrusted and timestamped.
- Keep the first deployment local to the user's machine while using the selected Supabase project for hosted PostgreSQL and authentication.
- Proposals are research artifacts; the human performs and confirms any exchange action.

## Milestone 1 components

```text
Browser
  └── Next.js frontend
       ├── Supabase Auth (publishable key; session cookies)
       └── FastAPI API (bearer JWT)
            ├── /healthz (process health)
            ├── /api/v1/me (JWT-verified identity)
            └── SQLAlchemy → PostgreSQL, or HTTPS Data API → Supabase PostgreSQL
```

The browser uses Supabase Auth through `@supabase/ssr`. The backend verifies Supabase JWT signatures and checks issuer, audience, expiry, and subject. Asymmetric signing keys are resolved from the project's JWKS endpoint; legacy HS256 is supported only when a server-side `SUPABASE_JWT_SECRET` is explicitly configured. Never expose that secret to the browser.

In `supabase_https` mode the backend uses a server-only service key and enforces ownership itself; the background runner uses that role without a browser session. Specific database functions preserve atomic multi-row operations. Schema changes are applied separately in Supabase SQL Editor.

`/healthz` reports only that the API process responds. It does not assert database, exchange, or AI-provider health.

## Target backend boundaries

```text
app/
  api/routes/       HTTP endpoints and request/response schemas
  core/             configuration, authentication, logging
  database/         SQLAlchemy models, repositories, Alembic migrations
  integrations/     isolated external adapters (not yet implemented)
  ai/               provider-neutral interface and initial Ollama and Gemini adapters
  agents/           initial technical, news, regime, and orchestration workflow
  market/           validated market data and deterministic analytics (planned)
  strategies/       strategy registry and backtesting (planned)
  risk/             deterministic proposal checks (planned)
  trading/          proposals and manual execution records (planned)
```

No broker credentials are available to agents. The risk service will be deterministic and will veto proposals with stale or missing data. Components that are not yet implemented must not emit production-looking data.

## Frontend boundaries

`frontend/src/app` contains Next.js routes; `src/lib/supabase` owns session-aware Supabase clients; `src/components` contains shared interface pieces. Future features should live under `src/features/<feature>` and call the backend rather than implementing business rules in browser components.

## Deployment topology

Docker Compose runs the frontend and backend containers. PostgreSQL and Auth are in the selected Supabase project. For a local-only PostgreSQL deployment, a separate documented configuration and local auth choice are needed; this setup does not silently fall back to local or demo data.
