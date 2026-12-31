-- Supabase HTTPS support. Run only after reviewing the functions and grants.
-- These functions are callable only by the server-side service role.
BEGIN;

CREATE OR REPLACE FUNCTION public.gammahive_resolve_agent_proposal(
    p_user uuid, p_proposal uuid, p_approve boolean,
    p_expected_content text, p_new_content text
) RETURNS text LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
    proposal public.agent_proposals%ROWTYPE;
    changed integer;
BEGIN
    SELECT * INTO proposal FROM public.agent_proposals
    WHERE id = p_proposal AND user_id = p_user FOR UPDATE;
    IF NOT FOUND THEN RETURN 'missing'; END IF;
    IF proposal.status <> 'pending' THEN RETURN 'handled'; END IF;
    IF p_approve THEN
        IF p_new_content IS NULL THEN RAISE EXCEPTION 'Missing agent content'; END IF;
        IF p_expected_content IS NULL THEN
            INSERT INTO public.agent_files(user_id, agent_id, content, updated_at)
            VALUES (p_user, proposal.agent_id, p_new_content, now())
            ON CONFLICT (user_id, agent_id) DO NOTHING;
        ELSE
            UPDATE public.agent_files SET content = p_new_content, updated_at = now()
            WHERE user_id = p_user AND agent_id = proposal.agent_id AND content = p_expected_content;
        END IF;
        GET DIAGNOSTICS changed = ROW_COUNT;
        IF changed = 0 THEN RETURN 'retry'; END IF;
    END IF;
    UPDATE public.agent_proposals SET status = CASE WHEN p_approve THEN 'approved' ELSE 'rejected' END
    WHERE id = p_proposal AND user_id = p_user;
    RETURN 'ok';
END
$$;

CREATE OR REPLACE FUNCTION public.gammahive_create_strategy(
    p_user uuid, p_strategy uuid, p_version uuid, p_name text,
    p_hypothesis text, p_parameters jsonb, p_created_at timestamptz
) RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
BEGIN
    INSERT INTO public.strategies(id, user_id, name, created_at)
    VALUES (p_strategy, p_user, p_name, p_created_at);
    INSERT INTO public.strategy_versions(id, strategy_id, version, hypothesis, parameters, created_at)
    VALUES (p_version, p_strategy, 1, p_hypothesis, p_parameters, p_created_at);
END
$$;

CREATE OR REPLACE FUNCTION public.gammahive_add_strategy_version(
    p_user uuid, p_strategy uuid, p_version uuid, p_hypothesis text,
    p_parameters jsonb, p_created_at timestamptz
) RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
    latest integer;
    result jsonb;
BEGIN
    PERFORM 1 FROM public.strategies WHERE id = p_strategy AND user_id = p_user FOR UPDATE;
    IF NOT FOUND THEN RETURN jsonb_build_object('error', 'not_found'); END IF;
    SELECT max(version) INTO latest FROM public.strategy_versions WHERE strategy_id = p_strategy;
    IF latest IS NULL THEN RAISE EXCEPTION 'Strategy has no initial version'; END IF;
    IF latest >= 100 THEN RETURN jsonb_build_object('error', 'limit'); END IF;
    INSERT INTO public.strategy_versions(id, strategy_id, version, hypothesis, parameters, created_at)
    VALUES (p_version, p_strategy, latest + 1, p_hypothesis, p_parameters, p_created_at)
    RETURNING to_jsonb(strategy_versions.*) INTO result;
    RETURN result;
END
$$;

CREATE OR REPLACE FUNCTION public.gammahive_record_risk_assessment(
    p_user uuid, p_proposal uuid, p_expected_settings jsonb,
    p_assessment jsonb, p_now timestamptz
) RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
    proposal public.trade_proposals%ROWTYPE;
    settings public.risk_settings%ROWTYPE;
    result jsonb;
BEGIN
    SELECT * INTO proposal FROM public.trade_proposals
    WHERE id = p_proposal AND user_id = p_user FOR UPDATE;
    IF NOT FOUND THEN RETURN to_jsonb('missing'::text); END IF;
    IF proposal.status <> 'DRAFT' THEN RETURN to_jsonb('cancelled'::text); END IF;
    SELECT * INTO settings FROM public.risk_settings WHERE user_id = p_user FOR UPDATE;
    IF FOUND THEN
        IF p_expected_settings IS DISTINCT FROM jsonb_build_object('limits', settings.limits, 'paused', settings.paused)
        THEN RETURN to_jsonb('retry'::text); END IF;
    ELSIF p_expected_settings IS NOT NULL THEN
        RETURN to_jsonb('retry'::text);
    END IF;
    UPDATE public.trade_proposals SET last_assessment = p_assessment, updated_at = p_now
    WHERE id = p_proposal AND user_id = p_user RETURNING to_jsonb(trade_proposals.*) INTO result;
    RETURN result;
END
$$;

CREATE OR REPLACE FUNCTION public.gammahive_https_ready()
RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path = '' AS $$
    SELECT NOT EXISTS (
        SELECT 1 FROM (VALUES
            ('research_runs', 'SELECT'), ('research_runs', 'INSERT'),
            ('manual_executions', 'SELECT'), ('manual_executions', 'INSERT'),
            ('strategies', 'SELECT'), ('strategies', 'INSERT'),
            ('strategy_versions', 'SELECT'), ('strategy_versions', 'INSERT'),
            ('paper_accounts', 'SELECT'), ('paper_accounts', 'INSERT'), ('paper_accounts', 'UPDATE'),
            ('agent_files', 'SELECT'), ('agent_files', 'INSERT'), ('agent_files', 'UPDATE'), ('agent_files', 'DELETE'),
            ('agent_proposals', 'SELECT'), ('agent_proposals', 'INSERT'), ('agent_proposals', 'UPDATE'),
            ('trading_sessions', 'SELECT'), ('trading_sessions', 'INSERT'), ('trading_sessions', 'UPDATE'), ('trading_sessions', 'DELETE'),
            ('session_events', 'SELECT'), ('session_events', 'INSERT'), ('session_events', 'DELETE'),
            ('risk_settings', 'SELECT'), ('risk_settings', 'INSERT'), ('risk_settings', 'UPDATE'),
            ('trade_proposals', 'SELECT'), ('trade_proposals', 'INSERT'), ('trade_proposals', 'UPDATE'),
            ('live_orders', 'SELECT'), ('live_orders', 'INSERT'), ('live_orders', 'UPDATE')
        ) AS required(table_name, privilege_name)
        WHERE NOT has_table_privilege(current_user, format('public.%I', required.table_name), required.privilege_name)
    )
    AND has_sequence_privilege(current_user, 'public.session_events_id_seq', 'USAGE');
$$;

REVOKE ALL ON FUNCTION public.gammahive_resolve_agent_proposal(uuid, uuid, boolean, text, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.gammahive_create_strategy(uuid, uuid, uuid, text, text, jsonb, timestamptz) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.gammahive_add_strategy_version(uuid, uuid, uuid, text, jsonb, timestamptz) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.gammahive_record_risk_assessment(uuid, uuid, jsonb, jsonb, timestamptz) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.gammahive_https_ready() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.gammahive_resolve_agent_proposal(uuid, uuid, boolean, text, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.gammahive_create_strategy(uuid, uuid, uuid, text, text, jsonb, timestamptz) TO service_role;
GRANT EXECUTE ON FUNCTION public.gammahive_add_strategy_version(uuid, uuid, uuid, text, jsonb, timestamptz) TO service_role;
GRANT EXECUTE ON FUNCTION public.gammahive_record_risk_assessment(uuid, uuid, jsonb, jsonb, timestamptz) TO service_role;
GRANT EXECUTE ON FUNCTION public.gammahive_https_ready() TO service_role;

COMMIT;
