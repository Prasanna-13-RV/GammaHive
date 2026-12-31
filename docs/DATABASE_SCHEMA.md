# Database schema

## Current migration

Alembic revision `0001_user_profiles` creates `public.user_profiles`:

| Column | Type | Notes |
| --- | --- | --- |
| `id` | UUID | Primary key and cascading foreign key to Supabase `auth.users.id` |
| `created_at` | `timestamptz` | UTC server timestamp |

Row-level security is enabled. Authenticated clients may select or insert only the row whose ID matches `auth.uid()`. No profile creation trigger is installed; account registration does not depend on a profile row.

Revision `0002_research_runs` creates `public.research_runs` with a UUID run ID, owning `auth.users` ID, instrument, creation timestamp, and JSON result. RLS is enabled and no direct client grants or policies are added. The backend must use the table owner or a role allowed to bypass RLS, and it filters history explicitly by the verified user ID. Deleting a Supabase user cascades to their runs. No automatic retention or deletion endpoint exists yet.

Revision `0003_manual_executions` creates standalone user-reported execution records, including user-entered contract terms, execution time, quantity, premium and fees. Amounts use `NUMERIC(38,18)`, timestamps use `timestamptz`, and deleting the user cascades to the records. RLS and backend ownership filtering follow the research table's model. CSV batches are saved atomically, with deterministic IDs rejecting exact repeat batches for the same user. Records are not exchange-verified, proposal-linked, or automatically reconciled; duplicates across different batches or individual entries are not detected, and editing and deletion are unavailable.

Revision `0004_strategy_registry` creates `strategies` and immutable application-level `strategy_versions`. Each draft belongs to a Supabase user; versions store the user-supplied hypothesis and backtest parameters. A database uniqueness constraint and parent-row lock serialize version numbers. Both tables have RLS enabled without direct client policies; privileged backend queries filter by the verified owner. Deleting a user cascades through drafts to versions. Runs and results are not stored. The API lists the latest 50 drafts and permits up to 100 versions per draft.

Revision `0005_proposals_risk` creates user-owned `risk_settings` and `trade_proposals`. Proposal status is constrained to `DRAFT` or `USER_CANCELLED`; only the latest assessment and its settings snapshot are stored. Both tables have RLS enabled without direct client policies, so the backend must own them or bypass RLS and filter by the verified user ID. User deletion cascades to these records. Assessments are currently always blocked and do not approve trades.

Apply or inspect migrations from `backend`:

```powershell
alembic upgrade head
alembic current
alembic downgrade -1
```

## Planned schema areas

The future relational model groups entities around identity/configuration, instruments and timestamped market data, sourced news, agent runs/messages/evidence, versioned strategies/backtests, trade proposals/manual executions/positions, and risk/audit events. Options tables are added only after data and contract semantics are verified.

Primary keys should be UUIDs where appropriate. Use UTC `timestamptz`, foreign keys, uniqueness constraints for exchange/instrument identifiers, and indexes on instrument/time, proposal status/time, and run identifiers. Apply each change through Alembic.

## Data retention and access

Do not persist every incoming tick. Retain only strategy-relevant candles/snapshots, with a defined retention policy before continuous collection is introduced. Keep source timestamps and provider provenance.

Database migrations connect through `DATABASE_URL`; use Supabase's supported SSL connection string. The migration account must be allowed to create the application's schema objects. If the backend later uses a privileged PostgreSQL connection, application-level tenant/user filtering remains mandatory: PostgreSQL superuser/service connections bypass RLS.

## ERD direction

```text
auth.users ── 1:1 ── user_profiles

users/settings ── watchlists ── instruments
instruments ── market_snapshots / candles / option_contracts / quotes
agent_runs ── agent_messages ── agent_evidence
strategies ── strategy_versions ── backtest_results
trade_proposals ── risk_checks ── manual_executions ── positions ── fills
```

Only `user_profiles`, `research_runs`, standalone `manual_executions`, `strategies`, `strategy_versions`, `risk_settings` and draft `trade_proposals` are currently defined; the remaining entities and relationships are design targets.
