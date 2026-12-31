-- Manual equivalent of 0009_run_paper_accounts. Apply only after 0008_live_orders.
BEGIN;
DO $$
BEGIN
    IF to_regclass('public.alembic_version') IS NULL THEN
        RAISE EXCEPTION 'Missing alembic_version: apply earlier revisions first.';
    END IF;
    IF (SELECT count(*) FROM public.alembic_version) <> 1
       OR NOT EXISTS (SELECT 1 FROM public.alembic_version WHERE version_num = '0008_live_orders') THEN
        RAISE EXCEPTION 'Expected exactly revision 0008_live_orders; inspect alembic_version first.';
    END IF;
END
$$;
ALTER TABLE public.trading_sessions ADD COLUMN paper_state JSONB;
UPDATE public.alembic_version SET version_num = '0009_run_paper_accounts'
WHERE version_num = '0008_live_orders';
COMMIT;
