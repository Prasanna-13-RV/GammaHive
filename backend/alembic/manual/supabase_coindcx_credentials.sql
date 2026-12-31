-- Server-only storage for credentials encrypted by the GammaHive backend.
-- Review before applying to the intended Supabase project.
BEGIN;

CREATE TABLE public.gammahive_coindcx_credentials (
    user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    ciphertext text NOT NULL CHECK (length(ciphertext) BETWEEN 1 AND 8192),
    revision uuid NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.gammahive_coindcx_credentials ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.gammahive_coindcx_credentials FROM PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.gammahive_coindcx_store(p_user uuid, p_ciphertext text, p_revision uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    IF p_user IS NULL OR p_revision IS NULL OR p_ciphertext IS NULL
       OR length(p_ciphertext) NOT BETWEEN 1 AND 8192 THEN
        RAISE EXCEPTION 'Invalid credential input';
    END IF;
    INSERT INTO public.gammahive_coindcx_credentials(user_id, ciphertext, revision)
    VALUES (p_user, p_ciphertext, p_revision)
    ON CONFLICT (user_id) DO UPDATE
    SET ciphertext = EXCLUDED.ciphertext, revision = EXCLUDED.revision, updated_at = now();
END
$$;

CREATE FUNCTION public.gammahive_coindcx_load(p_user uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT jsonb_build_object('ciphertext', ciphertext, 'revision', revision)
    FROM public.gammahive_coindcx_credentials WHERE user_id = p_user;
$$;

CREATE FUNCTION public.gammahive_coindcx_status(p_user uuid)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT EXISTS (SELECT 1 FROM public.gammahive_coindcx_credentials WHERE user_id = p_user);
$$;

CREATE FUNCTION public.gammahive_coindcx_delete(p_user uuid)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = '' AS $$
    DELETE FROM public.gammahive_coindcx_credentials WHERE user_id = p_user;
$$;

REVOKE ALL ON FUNCTION public.gammahive_coindcx_store(uuid, text, uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.gammahive_coindcx_load(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.gammahive_coindcx_status(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.gammahive_coindcx_delete(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.gammahive_coindcx_store(uuid, text, uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.gammahive_coindcx_load(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.gammahive_coindcx_status(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.gammahive_coindcx_delete(uuid) TO service_role;
COMMIT;
