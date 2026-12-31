# Local deployment

## Configuration

Create a Supabase project and enable Email authentication. Copy the repository-root `.env.example` to `.env`, set the project URL and publishable key, and configure the server-side JWT verifier. Choose either `DATABASE_URL` for direct PostgreSQL access or the HTTPS setup in the README. The frontend reads only its `NEXT_PUBLIC_SUPABASE_*` settings from that root file; it can use the legacy anon key as a fallback. Do not commit `.env`.

For IPv4-only networks, use the Supabase session-pooler connection string for `DATABASE_URL`. GammaHive does not read `DIRECT_URL`, and `?pgbouncer=true` is not a valid psycopg connection option. The session pooler must be reachable on its configured port. The backend role must own `research_runs`, `manual_executions`, `strategies`, `strategy_versions`, `risk_settings` and `trade_proposals` or have permission to bypass their RLS; backend queries enforce the authenticated user's ownership.

Add `http://localhost:3000` to the Supabase Auth site's local Site URL and allowed redirect URLs as needed by project settings. Use asymmetric JWT signing keys for JWKS verification; if the project still issues legacy HS256 tokens, configure its JWT secret only in the backend environment.

Claude and Copilot CLI use the backend host's login and are disabled by default. Set `ALLOW_SHARED_CLI_PROVIDERS=1` only for a trusted single-user installation. Otherwise configure each AI agent to use a personal Gemini key as described below. See the README for Vercel deployment limitations.

## Windows: separate processes

```powershell
cd backend
py -3.12 -m venv .venv-research
.\.venv-research\Scripts\Activate.ps1
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

In another terminal:

```powershell
cd frontend
npm install
npm run dev
```

Stop either process with `Ctrl+C`. Open `http://localhost:3000`.

## Linux and macOS

Use Python 3.12–3.14, Node.js 20+, and npm. In `backend`, create/activate a virtual environment with `python3.12 -m venv .venv-research` and `source .venv-research/bin/activate`, install requirements, run `alembic upgrade head`, and start Uvicorn. In another terminal, run `npm install` and `npm run dev` from `frontend`. Stop with `Ctrl+C`.

## Start both services

After configuring `.env`, from the repository root:

```bash
bash start.sh
```

Run this in Git Bash on Windows, or in WSL, Linux, or macOS, with Python 3.12–3.14, Node.js 20+, npm and curl installed. The script creates `backend/.venv-research` separately from any existing `.venv`, installs missing dependencies when needed, checks the configured database, starts FastAPI and Next.js, and waits for their HTTP endpoints. HTTPS mode checks the SQL setup instead of running Alembic. Keep the terminal open; press `Ctrl+C` to stop both. Docker is not required.

## Docker Compose (optional)

To run the containerized services instead, use `docker compose run --build --rm backend python -m alembic upgrade head`, then `docker compose up --build --detach`. Stop them with `docker compose down`. Supabase hosts the database and authentication in either setup.

## Migrations, backups, recovery

Run `alembic upgrade head` from `backend` for migrations. Use the Supabase project's documented backup/export and restore facilities for hosted database backups; no automated backup script is included yet. Before restoring, verify the target project and migration state.

If direct PostgreSQL access is blocked but the Supabase SQL Editor is available, the numbered manual equivalents in `backend/alembic/manual` run through `0010_live_limits.sql`. Apply them in order only when the corresponding revisions have not already been applied. Each script after the first requires exactly the preceding revision and advances the revision in the same transaction as the schema change. Do not rerun earlier scripts on a database already at a later revision. Inspect the migration state before running a script.

Applying SQL through the dashboard does not make the PostgreSQL port reachable. Follow the README's HTTPS setup and select `DATABASE_PROVIDER=supabase_https` to use the Data API instead; future schema migrations still require manual application.

## Import user-reported executions

The options page accepts UTF-8 CSVs or single-sheet XLSX files prepared in GammaHive's format, not unmodified CoinDCX or other exchange exports. The exact headers are `exchange,instrument,underlying,option_type,side,strike,expiry,premium,quantity,multiplier,fees,quote_currency,fee_currency,executed_at`. Order is flexible; no columns may be omitted or added. `option_type` is `call` or `put`, `side` is `buy` or `sell`, decimal quantities are plain decimal strings, and times must include an offset (for example `2026-01-01T10:00:00Z`). Expiry must follow execution, which cannot be in the future.

Select a file of at most 128 KB and 100 records, review every field, check for duplicates, and confirm the trades already occurred. XLSX files are limited to 2 MB uncompressed; formulas, macros, multiple sheets and out-of-table cells are rejected. Timestamps must be ISO strings stored as text. Numeric spreadsheet cells may already have been rounded; use text cells for precise decimal values. The batch is all-or-nothing. Exact repeated normalized batches for the same user are rejected, but duplicates in differently ordered or changed batches or individual records are not detected. History shows only the latest 50 records. No exchange verification, approval, position reconciliation, or order placement is performed.

## CoinDCX credentials and settings

The Settings page provides profile and password changes and per-user CoinDCX credential management. CoinDCX secrets must be recoverable to sign requests, so bcrypt is not suitable. The backend encrypts credentials using Fernet before sending ciphertext to Supabase over HTTPS; it does not read `COINDCX_API_KEY` or `COINDCX_API_SECRET` from `.env`. The Supabase server key and the separate `COINDCX_ENCRYPTION_KEY` must remain backend-only.

The integration requires `backend/alembic/manual/supabase_coindcx_credentials.sql` in the intended Supabase project. Review it before applying: it creates a per-user ciphertext table and service-role-only functions. The server role bypasses RLS, so GammaHive must validate the signed-in user and protect its server key. Review application, proxy, and browser logging before entering real credentials: plaintext passes through the browser and backend even though Supabase receives only ciphertext. Use TLS between components outside the local machine. Verify permissions and authenticated flows with disposable values before using real keys.

Generate a Fernet key securely on the backend host and set `COINDCX_ENCRYPTION_KEY` in its private environment; never put it in a `NEXT_PUBLIC_*` variable or in Supabase. This key also encrypts per-user Gemini credentials. Back it up separately from the database. Losing or replacing it makes both kinds of credentials unreadable; reconnect them and invalidate outstanding CoinDCX tickets rather than assuming old credentials remain accessible. Anyone with both the encryption key and ciphertext can recover the credentials. Do not copy the key into logs, chat, source code, or database backups.

Enter credentials yourself in Settings; do not paste them into chat. The UI asks for your password before loading saved values for viewing or editing; the API accepts a verified password authentication from the past five minutes. Loaded values reside in the browser until locked, saved, or the page is closed. Avoid untrusted browser extensions, shared screens, and request/response-body logging. Use read-only keys unless real trading is intentionally enabled and never permit withdrawals. Removing or replacing credentials invalidates outstanding GammaHive order tickets; revoke compromised keys at CoinDCX as an already in-flight request may still complete. Check CoinDCX's current IP-binding requirements and register an appropriate outbound IP. Password and credential changes require password reauthentication. GammaHive does not currently enforce Supabase MFA across its API or implement an MFA challenge; do not rely on Supabase MFA to protect GammaHive. Supabase secure-password-change policies may also require additional steps.

Public market metadata is cached in backend memory for 30–300 seconds depending on the endpoint. Concurrent ticker requests are coalesced without retaining ticker prices; live futures prices used for real orders are not cached. Caches are per backend process and do not persist across restarts.

New research responses and run activity are not saved to Supabase. Research lasts for the current page; recent activity is bounded, process-local memory and disappears when the backend restarts or evicts it. The live feed assumes a single backend process; multiple workers do not share activity. Existing saved research and activity remain available. Live account balances are used during a cycle but no longer saved as run equity. Run configuration, paper positions, order tickets and essential trade outcomes remain persisted, including prices and quantities necessary to represent those records.

After applying `0010_live_limits.sql`, each user may set live margin and leverage limits in Settings after password reauthentication. Server configuration remains the hard maximum and supplies defaults when no user limits are saved; exchange limits can be lower. Live order preparation and approval recheck the effective limits. If limit storage is unavailable, new live orders fail closed. AI order reviews send ticket details to the user's configured strategist provider and may incur costs; their ratings are not predictions. The UI requires review and a final confirmation before submission, while the API continues to require explicit typed confirmation.

The run planner's optional 1x–100x sensitivity is historical analysis only: it does not raise run limits or change start eligibility. Daily candles and simplified liquidation cannot reliably model high leverage, intraday order, maintenance tiers, funding, or fills. Equal capital splits and quantities are illustrations based on available USDT futures trades; INR amounts use a USDT/INR estimate, not an INR futures quote. The combined portfolio is not backtested, so single-strategy hit rates do not describe it. Missing prices or conversion rates are shown as unavailable rather than substituted.

Market Watch charts use recent CoinDCX spot hourly closes; spot coins may not be available as futures. The research office produces its chart and signal-pie analysis with code, not an AI model. “AI review only” or “Charts + AI review” sends public spot indicators to the strategist's selected provider and may consume provider quota. The AI review does not submit orders or send account data. To use Gemini, apply `backend/alembic/manual/supabase_gemini_credentials.sql` once in the intended Supabase project, restart the updated backend, and add your personal key in Settings. Choose the provider and model on Providers. Trading and advisor prompts may include account information. Gemini charges are not reported in or controlled by the run's dollar cap; see [AI providers](AI_PROVIDERS.md).
