-- Manual equivalent of revision 0004_strategy_registry. Apply only after 0003_manual_executions.
BEGIN;
DO $$
BEGIN
    IF to_regclass('public.alembic_version') IS NULL THEN
        RAISE EXCEPTION 'Missing alembic_version: apply earlier revisions first.';
    END IF;
    IF (SELECT count(*) FROM public.alembic_version) <> 1
       OR NOT EXISTS (SELECT 1 FROM public.alembic_version WHERE version_num = '0003_manual_executions') THEN
        RAISE EXCEPTION 'Expected exactly revision 0003_manual_executions; inspect alembic_version first.';
    END IF;
END
$$;

CREATE TABLE public.strategies (
    id UUID NOT NULL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX ix_strategies_user_id ON public.strategies (user_id);
CREATE TABLE public.strategy_versions (
    id UUID NOT NULL PRIMARY KEY,
    strategy_id UUID NOT NULL REFERENCES public.strategies (id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    hypothesis TEXT NOT NULL,
    parameters JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_strategy_versions_number UNIQUE (strategy_id, version)
);
CREATE INDEX ix_strategy_versions_strategy_id ON public.strategy_versions (strategy_id);
ALTER TABLE public.strategies ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.strategy_versions ENABLE ROW LEVEL SECURITY;
UPDATE public.alembic_version SET version_num = '0004_strategy_registry'
WHERE version_num = '0003_manual_executions';
COMMIT;
