-- Manual equivalent of Alembic revision 0003_manual_executions.
-- Run only when public.alembic_version contains exactly 0002_research_runs.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.alembic_version') IS NULL THEN
        RAISE EXCEPTION 'Missing alembic_version: apply earlier revisions first.';
    END IF;
    IF (SELECT count(*) FROM public.alembic_version) <> 1
       OR NOT EXISTS (
           SELECT 1 FROM public.alembic_version WHERE version_num = '0002_research_runs'
       ) THEN
        RAISE EXCEPTION 'Expected exactly revision 0002_research_runs; inspect alembic_version first.';
    END IF;
END
$$;

CREATE TABLE public.manual_executions (
    id UUID NOT NULL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    exchange VARCHAR(60) NOT NULL,
    instrument VARCHAR(80) NOT NULL,
    underlying VARCHAR(30) NOT NULL,
    option_type VARCHAR(4) NOT NULL,
    side VARCHAR(4) NOT NULL,
    strike NUMERIC(38, 18) NOT NULL,
    expiry TIMESTAMPTZ NOT NULL,
    premium NUMERIC(38, 18) NOT NULL,
    quantity NUMERIC(38, 18) NOT NULL,
    multiplier NUMERIC(38, 18) NOT NULL,
    fees NUMERIC(38, 18) NOT NULL,
    quote_currency VARCHAR(20) NOT NULL,
    fee_currency VARCHAR(20) NOT NULL,
    executed_at TIMESTAMPTZ NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX ix_manual_executions_user_id ON public.manual_executions (user_id);
ALTER TABLE public.manual_executions ENABLE ROW LEVEL SECURITY;

UPDATE public.alembic_version
SET version_num = '0003_manual_executions'
WHERE version_num = '0002_research_runs';

COMMIT;
