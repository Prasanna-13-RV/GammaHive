# GammaHive

**Collective Intelligence. Smarter Decisions.**

GammaHive is a cryptocurrency research and trading workspace. It combines CoinDCX market data, AI-assisted research, simulated futures trading and optional human-approved live futures tickets. It is experimental; unavailable data must not be presented as live.

## Current status

The application has a Next.js frontend, FastAPI backend, Supabase Auth, PostgreSQL, per-user agent settings, AI sessions, paper accounts and an experimental live-assist workflow. Some exchange features and integrations remain unverified. Options prices are theoretical; live futures orders are disabled by default and require explicit approval when enabled.

## Requirements

- Node.js 20 or newer and npm
- Python 3.12–3.14 (VectorBT does not support Python 3.15)
- A Supabase project with Email authentication enabled
- Bash and curl (Git Bash on Windows)

## Local setup

1. Copy `.env.example` to `.env` and fill in the Supabase project URL, publishable key, database connection string, and JWT settings. The older anon key is also supported as a fallback. Never put `SUPABASE_SECRET_KEY` in a `NEXT_PUBLIC_*` variable.
2. In separate terminals, start the backend and frontend:

   ```powershell
   cd backend
   py -3.12 -m venv .venv-research
   .\.venv-research\Scripts\Activate.ps1
   pip install -r requirements.txt
   alembic upgrade head
   uvicorn app.main:app --reload
   ```

   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

3. Open `http://localhost:3000`, create an account, and sign in. Supabase email confirmation settings control whether registration requires email verification.
4. Backend health is available at `http://localhost:8000/healthz`; the authenticated identity endpoint is `http://localhost:8000/api/v1/me`.

For per-user Gemini and CoinDCX credentials, also configure `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `COINDCX_ENCRYPTION_KEY` and the credential SQL scripts described in [local deployment](docs/LOCAL_DEPLOYMENT.md), including when application data uses local PostgreSQL. Enter personal keys in Settings, then select Gemini and a model for the AI agents on Providers. The default agent files select Claude CLI; update them before starting a Gemini-backed run.

To run both services directly, configure `.env`, then run `bash start.sh` from Git Bash, WSL, Linux, or macOS. It creates a separate `backend/.venv-research` environment without modifying an existing `backend/.venv`, installs missing dependencies as needed, checks the configured database, and starts FastAPI and Next.js. In direct database modes it applies migrations; HTTPS mode requires the SQL setup below. Keep the terminal open; press `Ctrl+C` to stop both. Docker is not required.

If your network blocks outbound Postgres (ports 5432/6543), use the HTTPS mode below. `SKIP_MIGRATIONS=1` alone does not make direct PostgreSQL access work.

### Choosing the database

Set `DATABASE_PROVIDER` in `.env`:

- `supabase` (default): the backend and Alembic use `DATABASE_URL`.
- `supabase_https`: the backend uses the Supabase Data API over HTTPS; see setup below.
- anything else, e.g. `local`: they use `LOCAL_DATABASE_URL` (for example `postgresql://postgres:<password>@127.0.0.1:5432/gammahive`).

Authentication always goes through Supabase. In local mode, Alembic creates the database if it is missing and adds stand-ins for the Supabase-only objects the migrations use (`auth.users`, `auth.uid()`, the `anon`/`authenticated`/`service_role` roles). Each authenticated user is mirrored into the local `auth.users` on their first request. `start.sh` starts a local PostgreSQL from `%LOCALAPPDATA%\GammaHive\postgres17` (override with `LOCAL_POSTGRES_HOME` / `LOCAL_POSTGRES_DATA`) if one is installed and not already running.

### Supabase HTTPS setup

1. In Supabase SQL Editor, check the `public.alembic_version` revision. Apply only the missing numbered scripts through `0010_live_limits.sql` in `backend/alembic/manual`, in order. These are schema migrations, not data imports.
2. Review and run the following grants in SQL Editor. They authorize the server-only `service_role`, not browser users:

   ```sql
   GRANT SELECT, INSERT ON public.research_runs, public.manual_executions, public.strategies, public.strategy_versions TO service_role;
   GRANT SELECT, INSERT, UPDATE ON public.paper_accounts, public.agent_proposals, public.risk_settings, public.trade_proposals, public.live_orders, public.live_limits TO service_role;
   GRANT SELECT, INSERT, UPDATE, DELETE ON public.agent_files, public.trading_sessions TO service_role;
   GRANT SELECT, INSERT, DELETE ON public.session_events TO service_role;
   GRANT USAGE, SELECT ON SEQUENCE public.session_events_id_seq TO service_role;
   ```

3. Review and run `backend/alembic/manual/supabase_https_functions.sql` in SQL Editor. It creates server-only functions for atomic operations and readiness; it does not change application records.
4. Set `DATABASE_PROVIDER=supabase_https`, `SUPABASE_URL`, and `SUPABASE_SECRET_KEY` in the root `.env`. Use the Supabase server-side secret key, never a `NEXT_PUBLIC_*` variable. Restart with `bash start.sh`; no `SKIP_MIGRATIONS` is needed. The startup check verifies HTTPS setup, but future schema migrations must still be applied separately through SQL Editor.

The secret key bypasses row-level security and can access all users' application records. Keep it private, restrict access to the backend host, and rotate it if exposed. The backend verifies user JWTs and enforces ownership; the background runner uses the same server-only role without a user session. Do not expose the Data API service key or the privileged functions to browser users.

### Preparing a local-to-Supabase data migration

Changing `DATABASE_PROVIDER` does **not** copy existing data. The profile display name is saved separately in Supabase Auth; application data is stored in the selected database.

1. Stop GammaHive and any other writers. Verify that the configured Supabase project and database are the intended destination and that the database is reachable.
2. Make and independently verify restorable backups of both databases, using appropriately secured backup storage. Do not copy passwords or database URLs into logs or documentation.
3. Inventory the public application tables, their Alembic revisions, row counts, foreign keys, sequences, and existing destination data. Verify that each source user UUID exists in the destination Supabase Auth project. Do not copy local `auth` stubs, roles, schemas, policies, or `alembic_version` into Supabase.
4. Apply the required application schema migrations to the destination after reviewing its current revision. Rehearse a dependency-ordered, data-only migration in an isolated destination, preserving IDs and sequence values. Resolve duplicate IDs and conflicts explicitly; do not overwrite or silently skip records.
5. Compare source and destination row counts and relationships, test sign-in and representative records, and obtain approval before copying to the actual project. After a successful cutover, set `DATABASE_PROVIDER=supabase`, restart, and verify. Keep the local database and backups until the results have been checked.

Do not store CoinDCX keys, AI provider keys, database passwords, JWT secrets, or service credentials in Supabase Auth user metadata. The per-user CoinDCX encrypted-storage setup is described in [local deployment](docs/LOCAL_DEPLOYMENT.md); verify its deployment prerequisites before entering real credentials.

### Trading workspace

The navigation separates the goal planner, AI sessions, paper account, and real-account review. The AI sessions page shows the 20 most recent saved sessions; a session can also run without a goal.

Up to five active runs per user are supported, with at most one live-assist run per futures wallet. New paper runs have their own paper accounts; older runs can use the legacy shared paper account. Goal research reports are not saved independently of sessions.

On **New run**, add up to six active CoinDCX USDT futures tickers, such as `BTC, ETH, SOL`. Selected coins restrict new trade ideas to those coins; existing positions outside the selection can still be managed. Leave the selection empty to scout market movers. Older runs retain their previous pinned-coin behavior. Coin availability and sufficient history are not guaranteed.

### Cycle logs and storage

The session page polls the backend for events. New cycle activity is held in bounded **backend process memory**, not cookies or Supabase: up to 300 events per session and 100 sessions per process. It disappears on backend restart or eviction and may not be visible across backend instances. The page also holds displayed events in browser memory. Older events already in the selected database's `session_events` table can still be read; those are in Supabase only when a Supabase database is selected. Session configuration, usage and paper account state are persisted in the selected database. This activity feed is not a durable audit log.

### Account isolation and credentials

CoinDCX and Gemini keys are encrypted and stored per authenticated user in Supabase, using a backend-only encryption key. Agent files and settings are user-scoped. Deployment environment variables, the backend encryption key, and service credentials belong to the deployment, not individual app users. Never publish secrets as `NEXT_PUBLIC_*`.

Claude and Copilot CLI use the backend host's login, not the signed-in user's account. They are disabled by default; `ALLOW_SHARED_CLI_PROVIDERS=1` opts in only for a trusted single-user installation. Do not enable them on a shared deployment. Each user should configure their own Gemini key and agent provider/model instead. The backend has privileged database access and must be secured; per-user storage does not protect secrets from the deployment operator.

## Vercel deployment

Vercel supports [FastAPI on its Python runtime](https://vercel.com/docs/functions/runtimes/python), so a Python backend can be deployed there in general. **This backend is not ready to run entirely on Vercel Functions as-is.** Its in-process session runner expects a continuously running process; functions can stop or scale independently, so scheduled cycles and process-local logs are not reliable. Multiple backend workers also have no distributed cycle lock and could run a session twice. Long research jobs and Python dependencies must fit the current [function limits](https://vercel.com/docs/functions/limitations). Deploying this backend on Vercel would require redesigning the runner and event storage and validating the deployment.

Recommended topology: deploy `frontend` as a Next.js Vercel project, and run the FastAPI backend as **one continuously running process** on a suitable container or VM host, with HTTPS and access to Supabase and CoinDCX. Do not scale it to multiple workers until runner coordination is implemented. Set `BACKEND_API_URL` in the Vercel project to that backend's HTTPS origin; set `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` for the same Supabase project. Set the backend-only values from `.env.example` in the backend host's secret manager, including database/JWT settings and credential encryption key; use `APP_ENV=production`, the deployed frontend origin in `CORS_ORIGINS`, and leave live trading and shared CLI providers disabled unless deliberately configured. Configure Supabase Auth site URL and redirect allowlist for the deployed domain and approved preview URLs.

Apply and verify the database migrations and credential functions separately before deploying. Test sign-in, user isolation, backend reachability and a paper run before considering real credentials or orders. The Vercel setup and live exchange behavior have not been verified for this deployment.

## Documentation

Start at [docs/README.md](docs/README.md) for the technical architecture, data model, agent protocol, security, integration limitations, deployment, and milestone checklist.

## Safety

GammaHive is research software, not financial advice. Options execution is manual-only. Experimental CoinDCX futures order placement is disabled by default and requires explicit approval for each order when enabled.
