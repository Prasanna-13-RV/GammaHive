# Testing

## Current checks

Backend tests cover health/authentication, read-only exchange adapters, mocked AI providers, technical/regime/news analysis, orchestration, and user-scoped research storage. They do not establish live Supabase connectivity or validate a migration against the hosted project. Run from `backend`:

```powershell
pip install -r requirements.txt
pytest
```

Frontend scripts include `npm run lint` and `npm run build` from `frontend`.

## Planned test coverage

Add focused unit tests for indicators, options math with known inputs, strategy rules, proposal schemas, agent messages, and deterministic risk checks. Add PostgreSQL migration/repository tests and provider/market integration tests using mocks or safe read-only endpoints. Do not test order placement against a live account.

Multi-agent cases must include disagreement, malformed or missing responses, outdated news, conflicting signals, stale market data, provider failure, and risk veto. Simulations must distinguish paper fills from actual executions and include costs/slippage.

## Data integrity

Fixtures must be explicitly test data and must never appear in production-facing dashboard states as current prices, performance, or recommendations.
