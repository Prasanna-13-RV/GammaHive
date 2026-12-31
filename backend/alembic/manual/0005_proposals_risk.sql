-- Manual equivalent of 0005_proposals_risk. Apply only after 0004_strategy_registry.
BEGIN;
DO $$
BEGIN
    IF to_regclass('public.alembic_version') IS NULL THEN
        RAISE EXCEPTION 'Missing alembic_version: apply earlier revisions first.';
    END IF;
    IF (SELECT count(*) FROM public.alembic_version) <> 1
       OR NOT EXISTS (SELECT 1 FROM public.alembic_version WHERE version_num = '0004_strategy_registry') THEN
        RAISE EXCEPTION 'Expected exactly revision 0004_strategy_registry; inspect alembic_version first.';
    END IF;
END
$$;
CREATE TABLE public.risk_settings (
    user_id UUID NOT NULL PRIMARY KEY REFERENCES auth.users (id) ON DELETE CASCADE,
    limits JSONB NOT NULL,
    paused BOOLEAN NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE public.trade_proposals (
    id UUID NOT NULL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    details JSONB NOT NULL,
    status VARCHAR(32) NOT NULL,
    last_assessment JSONB,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT ck_trade_proposals_status CHECK (status IN ('DRAFT', 'USER_CANCELLED'))
);
CREATE INDEX ix_trade_proposals_user_id ON public.trade_proposals (user_id);
ALTER TABLE public.risk_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.trade_proposals ENABLE ROW LEVEL SECURITY;
UPDATE public.alembic_version SET version_num = '0005_proposals_risk'
WHERE version_num = '0004_strategy_registry';
COMMIT;
