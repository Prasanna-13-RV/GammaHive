-- Manual equivalent of 0006_paper_trading. Apply only after 0005_proposals_risk.
BEGIN;
DO $$
BEGIN
    IF to_regclass('public.alembic_version') IS NULL THEN
        RAISE EXCEPTION 'Missing alembic_version: apply earlier revisions first.';
    END IF;
    IF (SELECT count(*) FROM public.alembic_version) <> 1
       OR NOT EXISTS (SELECT 1 FROM public.alembic_version WHERE version_num = '0005_proposals_risk') THEN
        RAISE EXCEPTION 'Expected exactly revision 0005_proposals_risk; inspect alembic_version first.';
    END IF;
END
$$;
CREATE TABLE public.paper_accounts (
    user_id UUID NOT NULL PRIMARY KEY REFERENCES auth.users (id) ON DELETE CASCADE,
    state JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
ALTER TABLE public.paper_accounts ENABLE ROW LEVEL SECURITY;
UPDATE public.alembic_version SET version_num = '0006_paper_trading'
WHERE version_num = '0005_proposals_risk';
COMMIT;
