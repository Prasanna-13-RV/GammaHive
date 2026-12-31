-- Manual equivalent of 0008_live_orders. Apply only after 0007_ai_team.
BEGIN;
DO $$
BEGIN
    IF to_regclass('public.alembic_version') IS NULL THEN
        RAISE EXCEPTION 'Missing alembic_version: apply earlier revisions first.';
    END IF;
    IF (SELECT count(*) FROM public.alembic_version) <> 1
       OR NOT EXISTS (SELECT 1 FROM public.alembic_version WHERE version_num = '0007_ai_team') THEN
        RAISE EXCEPTION 'Expected exactly revision 0007_ai_team; inspect alembic_version first.';
    END IF;
END
$$;
CREATE TABLE public.live_orders (
    id UUID NOT NULL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    status VARCHAR(16) NOT NULL,
    ticket JSONB NOT NULL,
    result JSONB,
    created_at TIMESTAMPTZ NOT NULL,
    decided_at TIMESTAMPTZ
);
CREATE INDEX ix_live_orders_user_id ON public.live_orders (user_id);
ALTER TABLE public.live_orders ENABLE ROW LEVEL SECURITY;
UPDATE public.alembic_version SET version_num = '0008_live_orders'
WHERE version_num = '0007_ai_team';
COMMIT;
