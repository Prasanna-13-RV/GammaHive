# GammaHive documentation

This folder contains the technical design, operational guidance, limitations, and implementation checklist for GammaHive. Documentation is written against the shipped state: planned features are explicitly marked as planned rather than described as working.

## Documents

- [Architecture](ARCHITECTURE.md) — system boundaries and component layout
- [Database schema](DATABASE_SCHEMA.md) — current schema and planned entities
- [Agent system](AGENT_SYSTEM.md) — agent roles and structured message contract
- [AI providers](AI_PROVIDERS.md) — provider interface plan and security boundary
- [CoinDCX integration](COINDCX_INTEGRATION.md) — verification requirements and current status
- [OpenAlgo integration](OPENALGO_INTEGRATION.md) — evaluation gate and current status
- [Strategy engine](STRATEGY_ENGINE.md) — research and validation design
- [Risk management](RISK_MANAGEMENT.md) — deterministic safeguards and manual execution policy
- [Testing](TESTING.md) — verification strategy and current checks
- [Local deployment](LOCAL_DEPLOYMENT.md) — Windows, Linux, macOS, Compose, backup notes
- [Security](SECURITY.md) — trust boundaries and security controls
- [Implementation status](IMPLEMENTATION_STATUS.md) — milestone checklist and known gaps

## Current milestone

Milestone 2 provides read-only CoinDCX market data. Milestones 3 and 4 provide initial Ollama and Gemini adapters and an on-demand research workflow with technical, regime, and sourced-headline agents. Milestone 5 has an initial manual-input theoretical options calculator. Important provider, agent, and options capabilities remain incomplete; see [implementation status](IMPLEMENTATION_STATUS.md).
