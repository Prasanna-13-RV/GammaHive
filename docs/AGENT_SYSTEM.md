# Agent system

## Status

Milestone 4 is in progress. The authenticated `GET /api/v1/agents/technical/{pair}` endpoint returns a structured technical message calculated from CoinDCX spot candles. It supports `1m`, `15m`, `1h`, or `1d` intervals and calculates SMA, EMA, MACD, Wilder RSI-14, Wilder ATR-14, previous-20-candle support/resistance, volume ratio, and a simple breakout flag from closed candles. When a complete intraday UTC session is available, it also reports a volume-weighted typical-price proxy, not a trade-level VWAP. It rejects insufficient, stale, discontinuous, or invalid data rather than inventing results. The latest source timestamp denotes the candle's opening time.

The initial news agent reads recent headlines from Cointelegraph and the Federal Reserve Board's public RSS feeds, rejects malformed or unsafe XML, and records publication and retrieval times. It deduplicates titles and URLs; asset relevance is only a keyword match. A small keyword lexicon gives some headlines a positive or negative tone, but mixed, negated, or unmatched headlines are unassessed. This is not a validated sentiment model or a trade signal. Event times are unassessed, and two feeds are not comprehensive news or macro coverage. Partial feed failures are reported.

The market-regime agent compares one-hour and one-day technical data using explicit, unvalidated thresholds and marks opposing trends unstable. The on-demand orchestrator runs those data requests and news concurrently, retains source-specific errors and disagreement, and stores successful or partial runs for the authenticated user. The dashboard can run research and load recent runs. The backend database role must own `research_runs` or otherwise be permitted to bypass its RLS; the API explicitly filters history by authenticated user ID. Direct client access to the table is not granted.

New research runs include fixed, untested strategy templates linked to the regime message, and a deterministic critic linking to reviewed message IDs. It flags unavailable sources, missing headlines, unstable timeframes and known evidence limitations. The dashboard activity log is not an interactive debate. Existing stored runs remain readable without these messages.

The manual options specialist wraps the existing theoretical calculator with user-supplied evidence and limitations. The portfolio activity endpoint summarizes user-reported execution quantities by contract; it is not a verified balance, reconciled position, exposure or P&L. Users may opt in to include their reported activity and/or attach a calculated manual-options input snapshot to a research run. Those inputs and activity are saved with the run, remain unverified, and are reviewed by the critic; an attached option's underlying must match the research instrument. Existing research runs remain readable. The deterministic risk service is separate from the research council and currently blocks every proposal assessment because verified facts are unavailable.

News sentiment, wider sourced coverage, remaining technical indicators, richer regime validation, provider-backed agent analysis, and the full message contract are not complete. These agents do not generate trade recommendations or orders.

## Target roles

News, Technical Analysis, Options Specialist, Market Regime, Strategy Discovery, Portfolio, Validation/Critic, deterministic Risk Officer, and Orchestrator. The first agent milestone is News, Technical Analysis, Market Regime, and Orchestrator. The Risk Officer is a deterministic service rather than an authority delegated to an LLM.

## Message contract

All inter-agent communication will use versioned Pydantic schemas with:

`message_id`, `conversation_id`, `task_id`, `sender_agent`, `receiver_agent`, `instrument`, `message_type`, `timestamp`, `evidence`, `data_source`, `confidence`, `payload`, and `status`.

Evidence records include source identifiers/URLs, observed or publication timestamps, retrieval timestamps, and the claims they support. Messages store concise conclusions and assumptions, not hidden chain-of-thought.

## Execution and disagreement

Independent analysis may execute concurrently. The orchestrator routes only the relevant, minimum input to each agent, preserves disagreement, and asks the critic to identify unsupported claims, stale data, leakage, and overfitting. A majority vote cannot override the risk service. Every proposal must retain links to its evidence and assessments.

## Safety

Validate model responses against strict schemas and explicit size/time limits. Treat malformed output as a failed analysis. Agents receive no broker secrets, arbitrary shell access, or ability to place orders. Missing/stale data blocks a relevant proposal instead of triggering a guess.
