-- Manual equivalent of alembic revision 0001_user_profiles.
-- Paste into the Supabase dashboard SQL Editor (works over HTTPS when port 5432 is blocked).
-- Includes the alembic_version stamp for this revision.
-- Do not run this script after a later revision has already been applied.

BEGIN;

CREATE TABLE IF NOT EXISTS public.user_profiles (
    id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id)
);

ALTER TABLE public.user_profiles ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS user_profiles_select_own ON public.user_profiles;
CREATE POLICY user_profiles_select_own ON public.user_profiles
    FOR SELECT TO authenticated USING (auth.uid() = id);

DROP POLICY IF EXISTS user_profiles_insert_own ON public.user_profiles;
CREATE POLICY user_profiles_insert_own ON public.user_profiles
    FOR INSERT TO authenticated WITH CHECK (auth.uid() = id);

GRANT SELECT, INSERT ON public.user_profiles TO authenticated;

CREATE TABLE IF NOT EXISTS public.alembic_version (
    version_num VARCHAR(32) NOT NULL,
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);
INSERT INTO public.alembic_version (version_num) VALUES ('0001_user_profiles')
ON CONFLICT (version_num) DO NOTHING;

COMMIT;
