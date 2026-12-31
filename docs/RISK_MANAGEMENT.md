# Risk management

## Safety policy

The product begins in research-only mode. Manual options execution is the only intended initial execution path. Options order placement remains disabled unless an official supported API is verified and separately implemented in a future milestone.

## Deterministic veto

Before a proposal could be shown as ready for review, a deterministic risk service must check configured limits including risk/trade, portfolio exposure, daily loss, position count, concentration/correlation, liquidity, spread, data age, expiry/settlement, duplicates, and minimum risk/reward. Missing contract terms or stale market data cause rejection. LLM confidence is not a safety control and users/agents cannot bypass the veto.

For options, calculate maximum loss only from actual contract specifications and strategy structure. Never assume a short option has limited loss without proof. A future complete emergency pause must stop automated analysis-to-proposal workflows.

## Current implementation

The deterministic risk engine supports user-configured limits and per-check pass, fail or unknown results. Risk settings include a pause flag. The API constructs facts internally and has no verified account, options, liquidity or portfolio data, so every proposal assessment remains blocked, even when unpaused. A user can still create or cancel drafts while paused; this is not a complete emergency kill switch.

Proposal states are restricted to `DRAFT` and `USER_CANCELLED`. Assessments store the latest result and settings snapshot, not an audit history. There is no approval, ready-for-review or order-placement endpoint. Settings and proposal records require revision `0005_proposals_risk` and a working database connection.

The manual options calculator uses unverified user-supplied inputs. Its Black–Scholes–Merton estimates assume European exercise, cash-linear settlement, constant rates and volatility, and a 365-day year. Values are theoretical, not executable quotes or risk approval. It reports per-unit Greeks, with vega per one percentage point of volatility and theta per calendar day; the contract price uses the supplied multiplier. An input snapshot older than five minutes is marked stale. Expired contracts and unsupported terms are rejected. Standalone calculations are not stored; if the user attaches an input snapshot to a research run, the inputs and resulting estimate are stored with that run. No trade proposals or positions are created.

The separate manual execution form records only trades the user confirms have already occurred outside GammaHive. Entries are unverified and do not imply a risk approval or an order placed by the app. CSV batches reject an exact repeated normalized batch for the same user, but duplicates across different batches or individual entries are not detected. No reconciliation is implemented; after an uncertain save, check history before retrying.
