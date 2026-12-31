-- Manual equivalent of Alembic revision 0002_research_runs.
-- Run in the Supabase SQL Editor only after revision 0001_user_profiles.
-- This transaction updates alembic_version only after the schema is created.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.alembic_version') IS NULL THEN
        RAISE EXCEPTION 'Missing alembic_version: apply revision 0001_user_profiles first.';
    END IF;

    IF (SELECT count(*) FROM public.alembic_version) <> 1
       OR NOT EXISTS (
           SELECT 1 FROM public.alembic_version WHERE version_num = '0001_user_profiles'
       ) THEN
        RAISE EXCEPTION 'Expected exactly revision 0001_user_profiles; inspect alembic_version before proceeding.';
    END IF;
END
$$;

CREATE TABLE public.research_runs (
    id UUID NOT NULL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    instrument VARCHAR(40) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    result JSONB NOT NULL
);

CREATE INDEX ix_research_runs_user_id ON public.research_runs (user_id);
ALTER TABLE public.research_runs ENABLE ROW LEVEL SECURITY;

UPDATE public.alembic_version
SET version_num = '0002_research_runs'
WHERE version_num = '0001_user_profiles';

COMMIT;
