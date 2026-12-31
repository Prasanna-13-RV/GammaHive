-- Manual equivalent of 0007_ai_team. Apply only after 0006_paper_trading.
BEGIN;
DO $$
BEGIN
    IF to_regclass('public.alembic_version') IS NULL THEN
        RAISE EXCEPTION 'Missing alembic_version: apply earlier revisions first.';
    END IF;
    IF (SELECT count(*) FROM public.alembic_version) <> 1
       OR NOT EXISTS (SELECT 1 FROM public.alembic_version WHERE version_num = '0006_paper_trading') THEN
        RAISE EXCEPTION 'Expected exactly revision 0006_paper_trading; inspect alembic_version first.';
    END IF;
END
$$;
CREATE TABLE public.agent_files (
    user_id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    agent_id VARCHAR(32) NOT NULL,
    content TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (user_id, agent_id)
);
CREATE TABLE public.agent_proposals (
    id UUID NOT NULL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    agent_id VARCHAR(32) NOT NULL,
    param VARCHAR(40) NOT NULL,
    old_value NUMERIC(18, 6),
    new_value NUMERIC(18, 6) NOT NULL,
    reason VARCHAR(500) NOT NULL,
    status VARCHAR(16) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX ix_agent_proposals_user_id ON public.agent_proposals (user_id);
CREATE TABLE public.trading_sessions (
    id UUID NOT NULL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    status VARCHAR(16) NOT NULL,
    config JSONB NOT NULL,
    usage JSONB NOT NULL,
    cycles INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    last_cycle_at TIMESTAMPTZ,
    next_cycle_at TIMESTAMPTZ,
    note VARCHAR(300)
);
CREATE INDEX ix_trading_sessions_user_id ON public.trading_sessions (user_id);
CREATE TABLE public.session_events (
    id BIGSERIAL PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES public.trading_sessions (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL,
    kind VARCHAR(24) NOT NULL,
    agent VARCHAR(32),
    text VARCHAR(1200) NOT NULL,
    data JSONB
);
CREATE INDEX ix_session_events_session_id ON public.session_events (session_id);
ALTER TABLE public.agent_files ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_proposals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.trading_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.session_events ENABLE ROW LEVEL SECURITY;
UPDATE public.alembic_version SET version_num = '0007_ai_team'
WHERE version_num = '0006_paper_trading';
COMMIT;
