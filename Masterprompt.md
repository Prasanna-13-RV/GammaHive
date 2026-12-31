# MASTER PROJECT PROMPT: GAMMAHIVE

## 1. Your role

Act as a senior software architect, quantitative developer, AI multi-agent engineer, backend developer, frontend developer and security engineer.

Your task is to design and build **GammaHive**, a complete, modular, multi-agent cryptocurrency options research and trading intelligence platform.

Do not create a basic chatbot or a simple trading dashboard.

Build a serious, extensible application with multiple specialised AI agents that communicate, investigate opportunities, challenge each other's findings, develop trading strategies, backtest them and generate actionable trade proposals for a human to review.

The application is initially for personal use.

The system must be local-first, use free and open-source software wherever possible, and support multiple AI providers through interchangeable adapters.

Work incrementally. First inspect the repository, prepare an implementation plan, establish the architecture and then implement the project in milestones. Do not generate a giant collection of disconnected files in one step.

---

# 2. Project identity

**Product name:** GammaHive

**Tagline:** Collective Intelligence. Smarter Decisions.

**Product category:** Multi-Agent Crypto Options Intelligence Platform.

The application will focus on cryptocurrency markets, particularly options available through CoinDCX.

Do not include Indian stock-market integrations, NSE, BSE, Dhan or Upstox in the initial implementation.

## Core objectives

1. Analyse cryptocurrency market conditions continuously.
2. Analyse cryptocurrency options and available contract information.
3. Integrate CoinDCX market data where supported.
4. Provide a multi-agent AI architecture.
5. Allow agents to communicate and challenge proposed trades.
6. Generate and continuously discover trading strategies.
7. Backtest strategies against historical data.
8. Provide trade proposals with entry, exit and risk information.
9. Provide direct links to CoinDCX for manual trade execution.
10. Let the user record or import executed trades.
11. Monitor registered positions and generate exit recommendations.
12. Provide a comprehensive dashboard showing agent activity, strategies, portfolio information and decisions.

IMPORTANT:

The initial version must use human-approved, manual options execution.

The application must NOT assume that CoinDCX has a publicly documented crypto-options order-placement API.

Do not automate options order placement unless a supported and officially documented API becomes available and is independently verified.

---

# 3. Technology stack

Use the following stack unless a genuine technical limitation requires an alternative.

## Frontend

- Next.js
- React
- TypeScript
- Tailwind CSS
- shadcn/ui
- TradingView Lightweight Charts
- Lucide icons

Build a modern, responsive financial dashboard.

The dashboard should support desktop and mobile screen sizes.

## Backend

- Python 3.12+
- FastAPI
- Pydantic
- SQLAlchemy
- Alembic
- Pandas
- NumPy
- Scikit-learn
- TA-Lib or an equivalent indicator library
- VectorBT Community for backtesting

## Database

Use PostgreSQL.

The application must be compatible with both:

1. Local PostgreSQL.
2. Supabase PostgreSQL.

Prefer local PostgreSQL using Docker Compose for the initial installation.

Keep the database configuration portable using DATABASE_URL.

Do not use Firebase as the primary database.

## Optional infrastructure

- Redis for caching and event processing, only when genuinely required.
- Docker Compose for local infrastructure.
- WebSockets for live dashboard updates.
- Telegram Bot API for notifications.
- Ollama for local inference.

Avoid introducing unnecessary infrastructure and recurring services.

---

# 4. AI provider integrations

GammaHive must use an interchangeable AI provider architecture.

Do not hardcode an AI provider inside individual agents.

Create a common interface for all providers.

Suggested interface:

- generate()
- generate_structured()
- stream()
- health_check()
- get_models()
- get_capabilities()

Create the following providers.

## Provider 1: Ollama

This is the default and preferred local AI provider.

Use the official Ollama HTTP API.

Default endpoint:

http://localhost:11434

Requirements:

- Detect whether Ollama is installed.
- Detect available models.
- Allow model selection from the dashboard.
- Support structured JSON outputs where available.
- Support configurable temperature and context length.
- Handle model-not-found errors.
- Handle timeout and connection failures.
- Allow different models for different agents.
- Keep inference local.

Do not assume the computer has enough RAM for large models. Provide lightweight model recommendations and document their requirements.

## Provider 2: Gemini

Integrate Google's Gemini API through a dedicated provider adapter.

Requirements:

- API-key configuration.
- Model selection.
- Structured responses.
- Function calling where supported.
- Usage tracking.
- Rate-limit handling.
- Error handling.

Never hardcode an API key.

Treat the free tier as optional and subject to Google's current model-specific quotas and pricing.

## Provider 3: GitHub Copilot CLI

Support an optional local GitHub Copilot CLI integration.

Requirements:

- Detect whether Copilot CLI is installed.
- Check its version and authentication state.
- Provide a configuration screen.
- Use documented non-interactive functionality where supported.
- Handle unavailable or expired authentication.
- Apply execution timeouts.
- Never assume all installations support identical CLI options.

This integration must be optional and must not be required for the application to function.

## Provider 4: Claude Code CLI

Support an optional Claude Code CLI integration.

Requirements:

- Detect the Claude CLI installation.
- Check its version.
- Check authentication availability.
- Support documented non-interactive invocation, such as its print mode where appropriate.
- Capture structured outputs.
- Apply execution timeouts.
- Handle authentication and usage errors.

Do not expose Claude credentials or access tokens.

This integration may require a paid subscription or API credits.

## AI provider management

Build an AI Provider Settings page.

The user should be able to:

- Add or remove providers.
- Enable or disable individual providers.
- Select a default provider.
- Assign different models to different agents.
- Test provider connections.
- View errors and usage.
- Configure fallback providers.

Recommended initial configuration:

- Local Ollama: primary.
- Gemini: optional secondary.
- Copilot CLI: optional.
- Claude Code CLI: optional.

IMPORTANT SECURITY REQUIREMENTS:

The AI providers must not receive unrestricted operating-system access.

Do not allow agents to execute arbitrary terminal commands.

Use fixed, documented provider adapters, allowlisted commands, strict timeouts and structured input/output validation.

Treat CLI integrations as optional local capabilities, not indispensable services in the trading runtime.

---

# 5. Broker and market-data integration: CoinDCX

CoinDCX is the primary exchange.

Official references:

- https://coindcx.com/
- https://docs.coindcx.com/
- https://coindcx.com/api/help/

Also inspect:

https://github.com/marketcalls/openalgo

## OpenAlgo integration

Use OpenAlgo as a broker/connectivity abstraction where its CoinDCX integration genuinely supports the required functionality.

Before implementation:

1. Inspect OpenAlgo's repository.
2. Read its documentation.
3. Inspect its CoinDCX connector.
4. Identify its actual supported endpoints.
5. Identify supported instruments.
6. Identify available WebSocket streams.
7. Identify its licensing requirements.

Do not assume that OpenAlgo's generic options functionality automatically supports CoinDCX crypto options.

Build a capability registry that identifies which features are actually supported.

If an existing OpenAlgo feature satisfies our requirement, reuse it rather than duplicating it.

If a required CoinDCX feature is not supported, implement an isolated direct CoinDCX API adapter using official documentation.

Do not modify or fork the OpenAlgo core unnecessarily.

## CoinDCX functionality

Implement supported functionality for:

- Public market data.
- Tickers.
- Historical candles.
- Recent trades.
- Order-book information.
- Supported futures data.
- Account information where documented and authorised.
- Balance information where documented.
- Available order and position information where documented.

For crypto options, investigate available official options data and account APIs separately.

Do not scrape CoinDCX's private website endpoints.

Do not reverse engineer undocumented private API endpoints.

Do not invent endpoint URLs or response formats.

## Options trade workflow

Our initial options execution model is manual.

GammaHive should:

1. Discover potential options opportunities.
2. Display the instrument and available contract information.
3. Calculate available option analytics.
4. Create a trade proposal.
5. Provide a CoinDCX website link.
6. Show the exact information the user should verify.
7. Allow the user to open CoinDCX and place the order.
8. Allow the user to confirm that the order was executed.
9. Register the actual entry price and quantity.
10. Monitor the registered position.

Support:

- Manual position entry.
- Manual execution confirmation.
- CSV/XLSX trade-report imports.
- Import validation.
- Duplicate detection.
- Position reconciliation.

If an official CoinDCX API for fetching options positions becomes available, add it through a separate adapter.

Do not promise automatic options-position synchronisation until the relevant endpoint is verified.

Support deep links only if CoinDCX officially provides a valid contract-specific URL. Otherwise provide its normal trading page and copyable instrument details.

---

# 6. Multi-agent intelligence architecture

Build a central orchestrator and independent specialised agents.

The agents must communicate through structured messages.

Do not create agents that blindly agree with one another.

Each agent must be capable of returning:

- Its analysis summary.
- Relevant evidence.
- Data timestamps.
- Confidence assessment.
- Important assumptions.
- Potential risks.
- Recommendations.
- Reasons for rejecting a proposal.

Do not request or store hidden internal chain-of-thought. Store structured analysis, concise explanations and evidence.

## Agent 1: News Agent

Responsibilities:

- Monitor cryptocurrency-related news.
- Monitor macroeconomic announcements.
- Monitor interest-rate announcements.
- Monitor regulatory updates.
- Monitor exchange and protocol announcements.
- Identify major market events.
- Identify news relevant to BTC, ETH and other supported assets.
- Detect potentially misleading or outdated news.
- Record source URLs and publication timestamps.

Use legitimate RSS feeds and available public APIs.

Do not scrape websites against their terms.

Distinguish event time from publication time.

Identify duplicate news articles.

Return sentiment and relevance scores, but never treat sentiment alone as a trade signal.

## Agent 2: Technical Analysis Agent

Responsibilities:

- Analyse OHLCV candles.
- Analyse price action.
- Identify trends.
- Identify support and resistance.
- Calculate RSI.
- Calculate MACD.
- Calculate EMA and SMA.
- Calculate VWAP where meaningful.
- Calculate ATR.
- Detect volume abnormalities.
- Identify breakouts.
- Detect potential reversals.
- Analyse multiple timeframes.

All numerical indicators must be calculated using actual market data.

Do not allow an LLM to invent technical indicator values.

## Agent 3: Options Specialist Agent

Responsibilities:

- Analyse calls and puts.
- Analyse strikes.
- Analyse expiries.
- Analyse option premiums.
- Analyse implied volatility when available.
- Calculate or validate Greeks when inputs are sufficient.
- Analyse Delta, Gamma, Theta and Vega.
- Assess expiry-related risks.
- Identify potential long-volatility strategies.
- Identify potential short-volatility strategies.
- Investigate spreads, straddles and strangles.
- Evaluate maximum theoretical loss and payoff.

Never fabricate an option-chain value or Greek.

If required options data is unavailable, explicitly report that the analysis cannot be completed.

Clearly distinguish calculated theoretical values from exchange-provided values.

Validate contract specifications and settlement rules before performing calculations.

## Agent 4: Market Regime Agent

Classify the current market into:

- Strong bullish trend.
- Weak bullish trend.
- Strong bearish trend.
- Weak bearish trend.
- Sideways market.
- High-volatility environment.
- Low-volatility environment.
- Unusual or unstable conditions.

Analyse multiple timeframes.

Identify which strategy categories may be suitable for the current regime.

Do not generate an order.

## Agent 5: Strategy Discovery Agent

This agent is one of GammaHive's most important components.

Its responsibility is to identify, develop, investigate and propose new strategies.

It should examine:

- Current market trends.
- Market regime.
- Volatility.
- Historical price behaviour.
- Options pricing.
- Relative strength.
- News events.
- Historical strategy performance.
- Existing strategy weaknesses.

It should generate new hypotheses, not merely repeat RSI and MACD recommendations.

Examples of strategies to investigate:

1. Mean reversion.
2. Momentum continuation.
3. Trend-following.
4. Breakout.
5. Volatility contraction.
6. Volatility expansion.
7. Long straddle.
8. Long strangle.
9. Defined-risk spreads, where supported by contract mechanics.
10. Relative-strength rotation.
11. Event-driven volatility.
12. Weekly underperformer recovery.

### Weekly underperformer recovery strategy

Implement a research strategy that:

1. Identifies a defined universe of liquid crypto assets.
2. Calculates one-week returns.
3. Identifies the worst-performing assets.
4. Calculates four-week returns.
5. Checks the broader market direction.
6. Checks liquidity and volatility.
7. Requests a News Agent analysis.
8. Requests a Technical Agent analysis.
9. Requests the Options Agent to evaluate available opportunities.
10. Investigates whether the decline may represent temporary weakness or a genuine deterioration.
11. Proposes a potential mean-reversion trade if the predefined criteria are met.
12. Sends the candidate to the backtesting engine.

Never assume that the worst-performing asset will recover.

Compare this strategy with a simple buy-and-hold benchmark and other relevant benchmarks.

### Strategy discovery output

Each proposed strategy must include:

- Name.
- Strategy category.
- Market conditions.
- Underlying instrument.
- Required market data.
- Entry rules.
- Exit rules.
- Stop-loss rules.
- Position-sizing assumptions.
- Options contract requirements.
- Maximum theoretical risk.
- Backtesting status.
- Limitations.
- Reason for proposing the strategy.

The Strategy Agent must never activate a strategy automatically.

## Agent 6: Portfolio Agent

Responsibilities:

- Maintain recorded positions.
- Calculate available capital where account data is supported.
- Calculate portfolio exposure.
- Monitor concentration.
- Track unrealised and realised P&L where data permits.
- Identify overlapping risks.
- Identify correlated positions.
- Report position changes.
- Identify missing trade information.

## Agent 7: Validation and Critic Agent

Responsibilities:

- Challenge other agents' conclusions.
- Identify unsupported claims.
- Identify conflicting information.
- Check data freshness.
- Detect possible data leakage.
- Identify statistical overfitting.
- Challenge questionable strategy assumptions.
- Request additional evidence when needed.

This agent should not simply agree with the other agents.

## Agent 8: Risk Officer

This must be primarily a deterministic Python service, not an unrestricted LLM.

It has final veto authority over trade proposals.

Implement configurable:

- Maximum risk per proposed trade.
- Maximum portfolio exposure.
- Maximum daily loss threshold.
- Maximum position count.
- Maximum concentration.
- Maximum leverage assumptions.
- Maximum correlated exposure.
- Minimum liquidity.
- Maximum acceptable spread.
- Minimum risk/reward criteria.
- Stale market-data rejection.
- Missing-data rejection.
- Duplicate-trade rejection.

For options proposals, estimate maximum possible loss using actual contract characteristics.

Do not treat a short option's theoretical loss as limited unless the contract and strategy structure establish that fact.

A failed safety check must reject the proposal.

Agents and users must not be able to bypass deterministic risk restrictions.

## Agent 9: Orchestrator

The Orchestrator receives user questions and requests.

It is responsible for:

- Understanding user intent.
- Selecting relevant agents.
- Sending structured tasks.
- Collecting responses.
- Resolving disagreements.
- Requesting further analysis.
- Creating trade proposals.
- Sending proposals to the Risk Officer.
- Presenting a final explanation.

The Orchestrator must not have direct broker credentials.

---

# 7. Agent communication architecture

Implement structured agent communication.

Use Pydantic models.

Every message must have:

- message_id
- conversation_id
- task_id
- sender_agent
- receiver_agent
- instrument
- message_type
- timestamp
- evidence
- data_source
- confidence
- payload
- status

Use PostgreSQL to persist agent runs and important messages.

Support asynchronous execution for independent agents.

The Orchestrator should be able to start several agents concurrently.

Example:

News Agent discovers positive news about BTC.

The Orchestrator requests:

- Technical Agent: Analyse BTC's technical condition.
- Options Agent: Analyse available relevant options information.
- Market Regime Agent: Determine the current regime.
- Portfolio Agent: Check existing portfolio exposure.
- Critic Agent: Identify weaknesses in the proposed setup.

The Risk Officer then evaluates the final structured proposal.

If there is disagreement, show the disagreement.

Do not use simple majority voting as a substitute for risk analysis.

Every final proposal must retain links to its source evidence and agent assessments.

---

# 8. Human-approved trade proposals

This is a core requirement.

The application must initially use manual options execution.

The normal process:

1. Agents identify an opportunity.
2. The Orchestrator creates a proposal.
3. The Risk Officer validates it.
4. The application displays the complete proposal.
5. The user opens CoinDCX.
6. The user manually executes the order.
7. The user confirms the actual execution.
8. GammaHive records the actual position.
9. Agents monitor the position.

Create trade-proposal statuses:

- DRAFT
- UNDER_ANALYSIS
- REJECTED
- READY_FOR_REVIEW
- APPROVED_FOR_MANUAL_EXECUTION
- EXPIRED
- USER_EXECUTED
- USER_CANCELLED
- RECONCILIATION_REQUIRED

The application must distinguish approval of a proposal from actual execution.

An approval does not mean an order has been placed.

Do not create a fake order record when a user merely approves a recommendation.

When the user confirms execution, capture:

- Exchange.
- Instrument.
- Contract identifier.
- Underlying asset.
- Call or put.
- Strike.
- Expiry.
- Buy or sell.
- Actual premium.
- Quantity.
- Execution time.
- Entry fees.
- Source of the execution data.

Allow the user to update and correct the manually recorded position.

---

# 9. Strategy Lab and backtesting

Create a dedicated Strategy Lab in the dashboard.

It should allow:

- Viewing discovered strategies.
- Comparing strategies.
- Creating strategies.
- Editing parameters.
- Saving strategy versions.
- Running backtests.
- Viewing equity curves.
- Viewing maximum drawdown.
- Viewing win rate.
- Viewing profit factor.
- Viewing average profit and loss.
- Viewing transaction costs.
- Viewing risk-adjusted metrics.
- Comparing with benchmarks.
- Running out-of-sample tests.
- Running walk-forward validation.

Use VectorBT Community and Python-based research tools.

Never use future information in backtests.

Account for realistic spreads, fees, slippage, contract expiries and market liquidity.

Options backtesting requires actual historical option data.

If this data is not available, do not substitute the underlying asset's historical price and pretend it represents an options backtest.

Label all incomplete tests appropriately.

Require out-of-sample validation before a strategy can be marked as eligible for paper evaluation.

---

# 10. Database design

Create a structured relational PostgreSQL database.

At minimum, implement the following entities:

### Users and configuration
- users
- user_settings
- agent_settings
- provider_settings
- risk_settings
- watchlists
- watchlist_instruments

### Market information
- instruments
- market_snapshots
- market_candles
- orderbook_snapshots
- option_contracts
- option_quotes
- option_greeks
- market_regimes

Only create and populate option-specific tables when the relevant data is actually available.

### News
- news_articles
- news_sources
- news_instrument_relations
- news_analysis

### Agent framework
- agents
- agent_runs
- agent_messages
- agent_evidence
- agent_errors

### Strategies
- strategies
- strategy_versions
- strategy_parameters
- strategy_runs
- backtest_results
- strategy_validation

### Trading
- trade_signals
- trade_proposals
- trade_approvals
- manual_executions
- positions
- fills
- trade_import_batches

### Portfolio
- portfolio_snapshots
- portfolio_exposures
- pnl_snapshots

### Risk and auditing
- risk_checks
- risk_events
- audit_logs
- system_health
- api_sync_checkpoints

Use UUID primary keys where appropriate.

Add indexes to commonly queried columns, particularly timestamps, instrument identifiers, proposal status and agent run identifiers.

Persist all timestamps in UTC and display them in Asia/Kolkata by default.

Use migrations for all schema changes.

Do not store every incoming tick permanently.

Store only the market data required by configured strategies and the user's research requirements.

Avoid keeping unbounded historical data without a retention policy.

---

# 11. News and market intelligence

Build a news aggregation service.

Requirements:

- RSS support.
- Configurable public sources.
- News deduplication.
- Publication-date tracking.
- Source attribution.
- Relevance classification.
- Sentiment analysis.
- Instrument association.
- Event impact assessment.

Keep source URLs.

Distinguish between rumours, opinions, official announcements and verified news.

Do not fabricate news.

Do not treat an old article republished today as a new event.

When news information cannot be verified, clearly label its status.

---

# 12. User dashboard

Create a premium-looking financial application.

Suggested visual direction:

- Dark financial dashboard.
- Professional typography.
- Clean spacing.
- Neutral backgrounds.
- Restrained accent colours.
- Clear charts.
- High information density without visual clutter.

Main navigation:

1. Overview
2. Market Intelligence
3. Options Explorer
4. Agent Council
5. Strategy Lab
6. Trade Proposals
7. Portfolio
8. Decision History
9. Risk Management
10. AI Providers
11. Integrations
12. System Settings

### Overview dashboard

Show:

- BTC and ETH market information.
- Available supported asset prices.
- Market regime.
- Volatility.
- Active agent tasks.
- Recent trade proposals.
- Registered positions.
- Realised and unrealised P&L.
- Risk status.
- System health.

Do not display invented live values.

Show last-updated timestamps.

### Agent Council

Show:

- All agents.
- Agent health.
- Current tasks.
- Agent activity.
- Messages exchanged.
- Evidence summaries.
- Disagreements.
- Final conclusions.

### Trade Proposal interface

Display:

- Instrument.
- Contract.
- Direction.
- Entry conditions.
- Suggested entry premium.
- Stop conditions.
- Target conditions.
- Expiry.
- Estimated risk.
- Maximum loss.
- Greeks where available.
- Agent summaries.
- Risk Officer decision.
- CoinDCX link.
- Manual execution confirmation.

Make missing information visually clear.

### Strategy Lab

Show newly discovered strategies and their validation status.

Allow the user to compare backtesting results.

Do not mark an untested strategy as profitable.

---

# 13. System architecture and folder structure

Use a modular monolithic architecture initially.

Do not introduce microservices until there is a demonstrated reason.

Suggested structure:

gammahive/
    frontend/
        app/
        components/
        features/
        hooks/
        lib/
        services/
        types/

    backend/
        app/
            main.py

            api/
                routes/

            core/
                config.py
                security.py
                logging.py

            database/
                models/
                repositories/
                migrations/

            integrations/
                coindcx/
                openalgo/

            ai/
                providers/
                    base.py
                    ollama.py
                    gemini.py
                    copilot_cli.py
                    claude_cli.py

            agents/
                base_agent.py
                orchestrator.py
                news_agent.py
                technical_agent.py
                options_agent.py
                regime_agent.py
                strategy_agent.py
                portfolio_agent.py
                critic_agent.py
                risk_agent.py

            market/
                data_service.py
                indicators.py
                volatility.py
                options_analytics.py

            strategies/
                registry.py
                discovery.py
                backtesting.py
                validation.py

            trading/
                proposals.py
                manual_execution.py
                position_reconciliation.py

            risk/
                engine.py
                rules.py

            notifications/
                telegram.py

            workers/
                scheduler.py
                tasks.py

            schemas/
            tests/

    docker/
    scripts/
    docs/
    .env.example
    docker-compose.yml
    README.md

You may improve this structure when necessary, but preserve separation of responsibilities.

---

# 14. Local deployment and runtime

The first deployment target is the user's local computer.

The user will manage the machine and keep the backend running continuously.

Do not make Render, Vercel or cron-job.org mandatory.

Requirements:

- Local frontend.
- Local FastAPI backend.
- Local PostgreSQL.
- Optional Redis.
- Local Ollama.
- Continuous backend worker.
- Automatic restart after failure.
- Persistent logs.
- Health checks.
- Database backups.
- Graceful shutdown.
- WebSocket reconnection.
- Exchange API rate-limit handling.

Provide:

- Docker Compose.
- Local installation instructions.
- Windows instructions.
- Linux instructions.
- macOS instructions.
- Backend start and stop commands.
- Frontend start and stop commands.
- Database migration commands.
- Backup and restore commands.

The application must recover gracefully if a connection is lost.

Do not assume that a local computer has a fixed public IP.

CoinDCX requires IP binding for API keys under its current security requirements. Document that the user's outbound public IP must be stable and registered for authenticated API requests.

Never silently bypass IP restrictions.

---

# 15. Security requirements

Security is mandatory.

Implement:

- Environment-variable-based secret management.
- Encrypted storage for any credentials that must be persisted.
- Strict authentication.
- Input validation.
- API rate limiting.
- CSRF protection where applicable.
- CORS restrictions.
- Secure session handling.
- Audit logs.
- Dependency management.
- Structured logging.
- Error sanitisation.

Never:

- Commit API keys.
- Print API secrets in logs.
- Send broker credentials to AI providers.
- Give AI agents direct access to broker secrets.
- Give AI agents unrestricted shell access.
- Allow browser code to access private credentials.
- Allow the Orchestrator to bypass the Risk Officer.
- Execute unsupported or undocumented exchange operations.
- Scrape private authenticated exchange APIs.

All AI outputs must be treated as untrusted input.

Validate outputs using strict Pydantic schemas.

A market-data failure, stale price or missing contract specification must block the relevant proposal.

---

# 16. Risk and trading safety

The application must initially run in research and manual-execution mode.

Support these system modes:

1. RESEARCH_ONLY
2. PAPER_TRADING
3. MANUAL_EXECUTION
4. LIVE_EXECUTION_DISABLED_FOR_OPTIONS

The fourth mode must remain enforced until an officially supported options execution API is verified and explicitly implemented in a future version.

The risk engine must always have veto authority.

Implement:

- Maximum proposed risk per trade.
- Maximum portfolio exposure.
- Maximum daily loss.
- Maximum number of positions.
- Maximum concentration.
- Liquidity requirements.
- Spread requirements.
- Data-freshness requirements.
- Expiry and settlement checks.
- Duplicate proposal protection.
- Emergency pause.

Provide an emergency global kill switch that stops automated analysis-to-proposal workflows and prevents new proposals until the user explicitly resumes the system.

Do not represent projected or theoretical profits as guaranteed.

---

# 17. Testing requirements

Create a proper test suite.

## Unit tests

Test:

- Technical indicators.
- Options calculations.
- Strategy logic.
- Risk rules.
- Proposal validation.
- Agent message validation.
- Database operations.

## Integration tests

Test:

- CoinDCX public API.
- CoinDCX authenticated API using safe account-read operations.
- OpenAlgo integration.
- Ollama.
- Gemini.
- CLI provider availability.
- PostgreSQL.
- WebSocket reconnection.

Use mocks for exchange order operations unless explicitly testing a documented safe endpoint.

## Simulation

Implement:

- Historical market-data replay.
- Paper positions.
- Simulated entry and exit prices.
- Fees.
- Slippage.
- Trade lifecycle.
- Position reconciliation.

Clearly distinguish simulated fills from actual exchange fills.

## Multi-agent tests

Test scenarios where:

- Agents agree.
- Agents disagree.
- An agent returns missing information.
- An agent produces malformed JSON.
- A news article is outdated.
- Technical signals conflict with market regime.
- Risk Officer rejects an otherwise attractive trade.
- A provider becomes unavailable.
- Market data becomes stale.

The system must fail safely.

---

# 18. Implementation milestones

Do not attempt to implement every component in one pass.

Develop the project in the following stages.

## Milestone 1: Foundation

- Inspect the repository.
- Establish the backend and frontend.
- Configure supabase.
- Configure Docker Compose.
- Create database migrations.
- Add authentication.
- Create the initial dashboard.
- Prepare environment configuration.

Deliver a working local application.

## Milestone 2: CoinDCX and OpenAlgo

- Inspect current official documentation.
- Install/configure OpenAlgo locally.
- Implement the CoinDCX adapter.
- Implement market-data retrieval.
- Implement WebSocket streaming where supported.
- Add capability detection.
- Add connection testing.

Deliver a working read-only market-data integration.

## Milestone 3: AI provider framework

- Implement the common AI provider interface.
- Implement Ollama.
- Implement Gemini.
- Implement optional Copilot CLI adapter.
- Implement optional Claude CLI adapter.
- Implement provider configuration.
- Add health checks.

Deliver a working AI provider management page.

## Milestone 4: First agents

Implement:

- News Agent.
- Technical Agent.
- Market Regime Agent.
- Orchestrator.

Deliver structured agent communication and visible decisions.

## Milestone 5: Options intelligence

Implement:

- Options contract data model.
- Options analytics.
- Greeks calculations where valid data is available.
- Expiry handling.
- Options trade proposals.
- CoinDCX links.
- Manual trade confirmation.

If the exchange API does not provide required options data, support documented trade-report import and manual data entry.

## Milestone 6: Strategy Lab

Implement:

- Strategy Agent.
- Strategy registry.
- Weekly underperformer scanning.
- Mean-reversion strategy.
- Momentum strategy.
- Volatility research strategies.
- VectorBT integration.
- Backtest reports.
- Walk-forward validation.

## Milestone 7: Complete agent council

Implement:

- Options Specialist.
- Portfolio Agent.
- Critic Agent.
- Risk Officer.
- Agent activity dashboard.
- Debate log.
- Evidence tracking.

## Milestone 8: Trading workflow

Implement:

- Trade proposal management.
- Risk validation.
- Human approval.
- CoinDCX trade links.
- Manual execution confirmation.
- CSV/XLSX import.
- Position reconciliation.
- P&L tracking.

## Milestone 9: Final polish

- Complete dashboard.
- Notifications.
- Security audit.
- Performance optimisation.
- Documentation.
- Local deployment guide.
- Backup and restore.
- Full regression testing.

---

# 19. Development rules

Follow these instructions throughout development.

1. Inspect all relevant official documentation before implementing integrations.
2. Never assume an API endpoint exists.
3. Never create fake sample values in production views.
4. Use mock data only in explicitly labelled demo mode.
5. Write clean, typed and maintainable code.
6. Add docstrings for important public functions.
7. Use structured logging.
8. Use migrations for database modifications.
9. Write tests for critical business logic.
10. Keep frontend and backend responsibilities separate.
11. Keep each agent independently testable.
12. Avoid unnecessary microservices.
13. Prefer free and open-source dependencies.
14. Avoid paid services as hard dependencies.
15. Never hardcode secrets.
16. Document every unsupported integration.
17. Never claim a feature is complete when it has only been mocked.
18. Provide a README for every major subsystem.
19. Keep a running implementation checklist.
20. Work incrementally and verify each milestone before continuing.

When a feature cannot be completed because the exchange does not provide an official API, implement the appropriate fallback workflow rather than inventing functionality.

---

# 20. Expected final deliverables

At the end of development, the project should include:

1. Complete source code.
2. Modern GammaHive web dashboard.
3. FastAPI backend.
4. PostgreSQL database schema and migrations.
5. CoinDCX market-data adapter.
6. OpenAlgo integration where supported.
7. AI provider adapters.
8. Multi-agent orchestration.
9. Agent Council interface.
10. Options analytics.
11. Strategy Discovery Lab.
12. Backtesting engine.
13. Risk management system.
14. Trade proposal workflow.
15. Manual execution confirmation.
16. Trade-report import.
17. Portfolio monitoring.
18. Automated tests.
19. Docker Compose.
20. Complete installation documentation.

Create these documentation files:

- README.md
- ARCHITECTURE.md
- DATABASE_SCHEMA.md
- AGENT_SYSTEM.md
- AI_PROVIDERS.md
- COINDCX_INTEGRATION.md
- OPENALGO_INTEGRATION.md
- STRATEGY_ENGINE.md
- RISK_MANAGEMENT.md
- TESTING.md
- LOCAL_DEPLOYMENT.md
- SECURITY.md
- IMPLEMENTATION_STATUS.md

---

# 21. Your first task

Before writing a large amount of code:

1. Inspect the existing repository.
2. Identify the available runtime and development tools.
3. Review current OpenAlgo and CoinDCX integration capabilities.
4. Identify unsupported options functionality.
5. Prepare a detailed technical architecture.
6. Prepare the database entity relationship design.
7. Prepare the agent communication protocol.
8. Prepare the project folder structure.
9. Create an implementation checklist.
10. Identify external dependencies and risks.

Then begin Milestone 1.

Do not stop at producing documentation or architecture diagrams. Actually implement the working software.

At the completion of every milestone:

- Run tests.
- Report completed functionality.
- Report incomplete functionality.
- Report known limitations.
- Update IMPLEMENTATION_STATUS.md.
- Provide exact commands to run the application.

Build GammaHive as a real, maintainable and testable financial intelligence platform.

**The guiding principle:**

Agents analyse. Agents challenge. Strategies are tested. Risk controls validate. The human decides. The system records and monitors.

Do not sacrifice reliability, security or factual accuracy for the appearance of intelligence.

Start by inspecting the repository and preparing the implementation plan.