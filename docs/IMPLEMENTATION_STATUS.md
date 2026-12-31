# Implementation status

Last updated: 2026-12-28

## Milestone 1 — Foundation

- [x] Inspect repository: clean starter workspace with only `Masterprompt.md` and IDE metadata.
- [x] Select Supabase-hosted PostgreSQL and Supabase Auth for initial setup.
- [x] Establish Next.js / React / TypeScript frontend foundation.
- [x] Add responsive pastel dashboard with persistent light/dark themes, reduced-motion support, and honest unavailable/not-connected states.
- [x] Add Supabase email/password sign-up and sign-in with cookie-backed SSR sessions.
- [x] Establish FastAPI backend, process health endpoint, and JWT-protected identity endpoint.
- [x] Add Supabase PostgreSQL SQLAlchemy model and Alembic profile/RLS migration.
- [x] Add environment template and Docker Compose for frontend/backend.
- [x] Add architecture, schema, agent, provider, integration, strategy, risk, test, deployment, security, and status documents.
- [ ] Verify migrations against the user's Supabase project (the session-pooler port was unreachable from this machine).
- [x] Install dependencies and pass backend tests, frontend lint, and production build.
- [x] Render the initial migration to SQL for offline verification.
- [x] Resolve the reported PostCSS dependency advisories with a compatible version override (npm audit: zero vulnerabilities).

## Milestone 1 limitations

No production authentication configuration or current migrations have been verified against the user's Supabase project. Public CoinDCX spot and perpetual-futures REST endpoints, manual-input options analytics, and an initial blocked-risk draft workflow exist; futures streaming, verified account and options data, executable orders, and backup automation do not. OpenAlgo is assessed but not bundled or provisioned. The application remains manual-execution-only.

## Milestone 2 — CoinDCX and OpenAlgo (in progress)

- [x] Verify documented public CoinDCX spot and perpetual-futures endpoints.
- [x] Inspect the OpenAlgo CoinDCX connector and AGPL-3.0 license; keep OpenAlgo as an unbundled, optional separate application.
- [x] Implement authenticated GammaHive REST routes for documented public spot/futures markets, tickers, candles, trades, order books, and futures instruments.
- [x] Validate upstream response schemas, pair/interval/depth inputs, request concurrency, and timeouts.
- [x] Add authenticated capability discovery and public connection testing.
- [x] Load BTC/USDT and ETH/USDT snapshots in the dashboard and subscribe to the documented public 10-second spot price channel.
- [x] Verify adapter schemas against live public endpoints without exchange credentials.
- [ ] Implement CoinDCX futures streaming and additional documented spot stream types.
- [ ] Verify the full app flow using the user's configured Supabase project.
- [ ] Decide whether a separate OpenAlgo service should be provisioned for future normalized broker capabilities.

## Milestones 3 and 4 — AI providers and first agents (in progress)

- [x] Add an initial provider abstraction and local Ollama model discovery, text generation, and validated structured generation.
- [x] Add a Gemini adapter and authenticated model-discovery endpoints; add a provider connection-check page.
- [x] Add deterministic technical analysis, an initial two-timeframe regime classifier, and sourced headline retrieval.
- [x] Add concurrent research orchestration, user-scoped run storage, and a dashboard view.
- [ ] Verify the new migration and complete research flow against the user's live Supabase project and sources.
- [ ] Complete provider settings, optional CLI adapters, streaming, usage, fallback, and agent model selection.
- [ ] Complete news coverage and sentiment, technical indicators, richer regime analysis, provider-backed agents, and the full message contract.

Copilot CLI and Claude CLI inference remain disabled at the user's request until an isolated runtime is available.

## Milestone 5 — Options intelligence (in progress)

- [x] Add an authenticated manual-input calculator for European, cash-linear options with theoretical prices and Greeks.
- [x] Add a dashboard entry point that labels inputs unverified and results theoretical.
- [x] Add standalone, user-reported execution records; these do not place orders or imply risk approval.
- [x] Add a previewed, confirmed, atomic import for user-prepared GammaHive-format CSV and XLSX execution records.
- [ ] Verify revision `0003_manual_executions` and execution recording against the user's live database.
- [ ] Verify exchange contract specifications and any officially supported options data.
- [ ] Add persistent contract data, proposal and manual-confirmation workflows, verified exchange links, and documented trade-report import.

## Milestones 6 and 7 — Strategy Lab and agent council (in progress)

- [x] Add an evidence-linked deterministic critic to newly generated research runs.
- [x] Add experimental VectorBT spot backtests for three rules, including chronological splits, fixed-parameter rolling folds, bounded walk-forward grid optimization and assumed costs.
- [x] Add an on-demand BTC/ETH weekly-return ranking with explicit missing-data limitations.
- [x] Add user-owned strategy drafts with immutable versions.
- [x] Add fixed, untested strategy templates linked to regime evidence and reviewed by the critic.
- [x] Add a manual-input options specialist message and user-reported execution activity summary, with opt-in inclusion and critic review in research runs.
- [x] Add a deterministic fail-closed risk service and a draft-only proposal workflow.
- [ ] Verify revision `0004_strategy_registry` and registry operations against the user's live database.
- [ ] Implement the full weekly-underperformer workflow, novel strategy discovery and realistic liquidity modeling.
- [ ] Complete council integration, verified portfolio assessment, interactive debate and risk assessments based on verified facts.

VectorBT 1.2.3 requires Python below 3.15. `start.sh` uses a separate compatible backend environment, preserving the existing Python 3.15 `.venv`.

## Milestones 8 and 9 — started, not complete

- [x] Add user-owned proposal drafts, cancellation, settings and blocked risk assessments.
- [x] Add user-confirmed CSV/XLSX execution import with exact repeated-batch conflict protection.
- [ ] Verify revision `0005_proposals_risk` and proposal flows against the user's live database.
- [ ] Add verified evidence, approvals, exchange links, imports and position reconciliation.
- [ ] Complete hardening, operations, backups and regression coverage.

All current proposal evaluations are blocked; there is no approval or order-placement API. Manual execution records remain independent reports of trades already executed elsewhere.

## Commands

See [LOCAL_DEPLOYMENT.md](LOCAL_DEPLOYMENT.md) for exact Windows, Linux/macOS, and Compose commands. Run `pytest` in `backend`; run `npm run lint` and `npm run build` in `frontend`.


## 2026-12-29 — AI office, verdict, options desk, CoinDCX account

- [x] AI office UI: agents shown as people at desks; they work, talk (speech bubbles + team chat) from a live NDJSON stream (`POST /api/v1/agents/research-stream/{pair}`).
- [x] Verdict agent: transparent weighted score -> STRONG BUY / BUY / WAIT / SELL / STRONG SELL with entry zone, stop, target. Heuristic, not backtested.
- [x] Options desk agent: user-set budget -> model-priced (Black-Scholes, realized vol) call/put ideas. CoinDCX still exposes no options chain, so premiums are estimates, not quotes.
- [x] CoinDCX account connection: per-user backend-encrypted credentials and signed balances, valued in USDT. Real orders require explicit approval and trading permission; withdrawals should remain disabled.
- [x] Removed the manual options calculator UI (backend endpoint retained).

## 2026-12-29 (later) — weekly timeframe, strategy tournament, paper trading, account history

- [x] Weekly (1w) timeframe built from daily candles, price charts for 1h/1d/1w, pie charts.
- [x] Quant agent: ~42 strategy/leverage combinations stress-tested (fees/slippage x3, worst chronological period, liquidation). Skips CoinDCX's real 327-day hole in daily history.
- [x] Paper trading (migration `0006_paper_trading`, manual SQL in `backend/alembic/manual`): fees, slippage, funding, leverage, liquidation. Never contacts the exchange. Apply the migration before using it.
- [x] Account history: spot trades, futures positions per margin currency (INR / USDT), futures trades. Endpoints follow CoinDCX docs but are unverified without a live key.
- Note: CoinDCX INR and USDT futures are the same contract with different margin, so INR-short + USDT-long on one pair nets to zero price exposure and loses fees.
- Not built: placing real orders (futures order-create exists in the CoinDCX API; deliberately not wired).

## 2026-12-29 (latest) — all futures coins, futures prices

- [x] Any active CoinDCX USDT futures coin (507 at last check) can be researched; the UI offers a searchable coin list.
- [x] Charts, indicators, strategy tests, options volatility and paper-trading prices now come from CoinDCX perpetual-futures candles/trades instead of spot. (Live check: BTC futures traded ~27 USDT below spot; futures daily history has no gap, unlike spot.)
- [x] News matching: major coins matched by ticker or name; other tickers need exact capitals so words like HOME/CAP/STAR are not mistaken for coins.
- Limits: news only knows ~30 coin names; very new coins may lack the 35 daily candles needed; paper trading still ignores per-coin min order size and max leverage; the account-history button still queries BTC futures.

## 2026-12-29 (AI team) — Claude CLI provider, autonomous paper-trading sessions, agent .md files

- [x] Claude CLI provider (`backend/app/ai/claude_cli.py`): runs `claude -p` with every tool disabled, no session persistence, in an empty scratch directory, prompt on stdin, bounded output, per-call budget. Shown on the Providers page. Copilot CLI is not supported.
- [x] Agents as Markdown files (`backend/app/team/agent_files.py`): YAML front matter (settings) + instructions + lessons. Import/export per agent and as a zip. Imports are validated (known agent ids and settings only, ranges enforced, 40 KB limit); hard limits are enforced in code regardless of file content.
- [x] AI paper-trading session (`backend/app/team/session.py`, runner started with the backend, `SESSION_RUNNER_ENABLED=0` disables it): every 1/5/10 min the team ticks open positions, scouts top-moving futures coins, researches them, one Haiku call decides, a deterministic risk manager vetoes/sizes, the paper engine executes with real prices and costs, Sonnet reviews closed trades. AI failure = no trades. A quiet market skips the AI call. Per-session AI budget pauses the session.
- [x] Learning: lessons from closed trades are written into the agent files automatically; changes to settings are proposals that need approval.
- [x] UI: Start session button (opens `/session/<id>` in a new tab), live office with walking agents and chat, WIN/LOSS result per closed trade, lessons/proposals, `/agents` page for import/export.
- Apply migration `0007_ai_team` (manual SQL in `backend/alembic/manual`) before use. Needs `claude` on the backend's PATH and logged in.
- Limits: the scout ranks coins using spot tickers, so futures-only coins are only included when pinned; positions are managed by stops/targets/AI close only (no trailing stops); one active session per user; costs shown are what the CLI reports.

## 2026-12-29 (real orders, goals, Copilot)

- [x] GitHub Copilot CLI provider (`backend/app/ai/copilot_cli.py`): prompt piped on stdin (Windows `.cmd` shims mangle arguments, so the Node loader is run directly), all tools disabled, JSONL output parsed. Chosen per agent with `provider: copilot_cli` in its .md file; `AIRouter` dispatches.
- [x] Cost-aware risk manager: a trade must have a target of at least N times the round-trip cost (fees + slippage + funding), positive reward:risk after costs, and may not fight both the daily and weekly trend. Hard code, not a prompt.
- [x] Goal planner (`backend/app/team/goal.py`): replays strategies x coins x leverage over every rolling window of the goal's length (~1000 days), headline hit rate halved for selection bias; scenarios for more principal / more time; advice. Paper goals need acknowledgement if rated very risky/unrealistic; live-assist is refused for those.
- [x] Live trading (`backend/app/trading/live.py`, `/live` page): order tickets computed from live data (size from instrument rules, fees, break-even, liquidation estimate, worst/best case), approval requires a tick box and typing the coin, one approval per ticket, caps from `.env`, price-drift check, stop-loss and take-profit attached via CoinDCX `create_tpsl`, an explicit "unknown" outcome when a request times out. OFF unless `LIVE_TRADING_ENABLED=1`. Apply migration `0008_live_orders`.
- [x] Live-assist sessions: the AI team reads the real balance/positions and only creates tickets; nothing is sent without approval.
- Never exercised against the real exchange in development (mocked HTTP only). First real use: use a tiny margin.
- Not built: AI learning from real (live) trades, trailing stops, cross margin.

## 2026-12-29 (advisor, learning from real trades, trailing stops, cross margin, INR)

- [x] Migrations 0001-0008 verified on a real PostgreSQL 17 (`backend/scripts/verify_migrations.py`): all manual SQL files run in order, the result equals `alembic upgrade head`, and the storage code works against it. Re-run it after adding any migration.
- [x] Account advisor (`backend/app/team/advisor.py`, `POST /api/v1/advisor/review`): audits each open futures position (no stop, near liquidation, extreme leverage, fights daily+weekly trend, deep loss, concentration, cross margin) as keep / look at it / looks wrong, reviews coin holdings, and suggests close, rotate, set/trail stop, hedge, or a new idea. Runs automatically when the account is linked and is reused for a few minutes. The AI (advisor agent file) only rewrites and orders suggestions; numbers and actions come from rules, so it cannot invent an order. Falls back to rules if the AI is unavailable.
- [x] Learning from real trades (`backend/app/team/live_learning.py`): positions opened through approved tickets are detected when they close; the result comes from CoinDCX fill history ("verified") or is estimated and labelled; the reviewer then writes lessons (same approval rule for setting changes). Runs every live-assist cycle and via `POST /api/v1/advisor/learn`.
- [x] Trailing stops: paper positions ratchet the stop behind the best price automatically (strategist may ask via `trail_pct`). Real positions: "adjust" tickets that only ever tighten the stop (CoinDCX `create_tpsl`); live-assist proposes them, advisor suggests them, you can also use "Move stop...". Each needs approval.
- [x] Cross margin: USDT futures only, off unless `LIVE_ALLOW_CROSS_MARGIN=1`; the ticket drops the fake liquidation price and warns that the whole wallet backs the trade.
- [x] INR margin: tickets show the USDT/INR rate used and the exchange-rate sensitivity; live-assist can trade from the INR wallet (sizing converted both ways); INR position margins are labelled as USDT, as CoinDCX reports them.
- Unverified against the real exchange: `create_tpsl` replacing an existing stop/target, cross-margin order acceptance, the shape of INR position fields. Failures leave existing stops unchanged and are reported.
