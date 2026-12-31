-- Apply once after revision 0009_run_paper_accounts.
BEGIN;
DO $$
BEGIN
    IF to_regclass('public.alembic_version') IS NULL OR
       (SELECT count(*) FROM public.alembic_version) <> 1 OR
       NOT EXISTS (SELECT 1 FROM public.alembic_version WHERE version_num = '0009_run_paper_accounts') THEN
        RAISE EXCEPTION 'Expected exactly revision 0009_run_paper_accounts; inspect migration state first.';
    END IF;
END $$;
CREATE TABLE public.live_limits (
    user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    max_margin_usdt numeric(20, 6) NOT NULL,
    max_leverage numeric(8, 2) NOT NULL,
    CONSTRAINT ck_live_limits_values CHECK (max_margin_usdt > 0 AND max_leverage >= 1 AND max_leverage <= 20)
);
ALTER TABLE public.live_limits ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.live_limits TO service_role;
UPDATE public.alembic_version SET version_num = '0010_live_limits';
COMMIT;
