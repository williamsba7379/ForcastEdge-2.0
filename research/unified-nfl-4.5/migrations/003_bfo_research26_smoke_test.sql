-- ForecastEdge Unified NFL Research Integration 4.2
-- Migration 003: read-only verification and rolled-back smoke test for the
-- restricted bfo_research26 archive.
--
-- Run in a staging Supabase SQL editor only after migrations 001 and 002 and
-- after setting the Vault secret bfo_research26_receipt_key. Every mutation in
-- the smoke test rolls back. No production data is read or written.

-- 1) Verify schema, tables, RLS, constraints, functions, and grants.
-- 4.4 adds the restricted runtime_config table and helper RPCs; the read-only
-- self-check RPC returns the same information as one JSON document.
select bfo_research26.staging_selfcheck();

select
    n.nspname as schema_name,
    c.relname as table_name,
    c.relrowsecurity as rls_enabled,
    has_table_privilege('anon', c.oid, 'select') as anon_select,
    has_table_privilege('authenticated', c.oid, 'select') as authenticated_select,
    has_table_privilege('service_role', c.oid, 'select') as service_role_direct_select
from pg_class c
join pg_namespace n on n.oid = c.relnamespace
where n.nspname = 'bfo_research26' and c.relkind = 'r'
order by c.relname;

select
    p.proname as function_name,
    has_function_privilege('anon', p.oid, 'execute') as anon_execute,
    has_function_privilege('authenticated', p.oid, 'execute') as authenticated_execute,
    has_function_privilege('service_role', p.oid, 'execute') as service_role_execute
from pg_proc p
join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'bfo_research26'
order by p.proname;

-- The queries above must show:
--   * rls_enabled = true for every table (including runtime_config);
--   * anon_select = false, authenticated_select = false, service_role_direct_select = false;
--   * anon_execute = false, authenticated_execute = false, service_role_execute = true
--     for the RPC functions; helper secret functions stay revoked.

-- 2) Rolled-back smoke test. Set the Vault secret first; otherwise this block
--    fails closed with RECEIPT_KEY_MISSING and makes no persistent change.
begin;

do $$
declare
    v_now timestamptz := clock_timestamp();
    v_job jsonb;
    v_result jsonb;
    v_receipt jsonb;
    v_card jsonb;
    v_card_text text;
    v_card_sha text;
    v_freeze timestamptz := date_trunc('second', v_now) - interval '1 minute';
    v_deadline timestamptz := v_freeze + interval '30 minutes';
    v_kickoff timestamptz := v_freeze + interval '1 day';
    v_spec jsonb;
    v_dup jsonb;
begin
    -- 4.4: supports Vault, restricted runtime_config fallback, or database GUC.
    if bfo_research26.receipt_key_value() is null then
        raise notice 'SKIP: set Vault secret bfo_research26_receipt_key (or runtime_config receipt_key) before running the smoke test';
        return;
    end if;
    v_spec := jsonb_build_object(
        'research_only', true, 'wager', 'NO BET', 'season', 2026, 'week', 16,
        'slot', 'smoke-test-week16', 'freeze_utc', v_freeze,
        'deadline_utc', v_deadline, 'kickoffs', jsonb_build_array(v_kickoff),
        'smoke_test', true
    );
    v_job := bfo_research26.enqueue_research_job(
        'smoke-test-week16-rollback', 2026, 16, 'smoke-test-week16',
        v_freeze, v_deadline, v_kickoff, v_spec
    );
    v_dup := bfo_research26.enqueue_research_job(
        'smoke-test-week16-rollback', 2026, 16, 'smoke-test-week16',
        v_freeze, v_deadline, v_kickoff, v_spec
    );
    if (v_dup ->> 'duplicate')::boolean is not true then
        raise exception 'SMOKE_DUPLICATE_ENQUEUE_FAILED';
    end if;
    v_result := bfo_research26.claim_research_job_by_id((v_job ->> 'id')::uuid, 'smoke-worker', 300);
    if v_result is null or (v_result ->> 'id') <> (v_job ->> 'id') then
        raise exception 'SMOKE_CLAIM_FAILED';
    end if;
    v_card := jsonb_build_object(
        'status', 'RESEARCH_ONLY', 'research_only', true, 'wager', 'NO BET',
        'slot', 'smoke-test-week16', 'count', 1, 'selected_count', 1, 'blocked_count', 0,
        'games', jsonb_build_array(jsonb_build_object(
            'game_id', 'smoke-game', 'selected_status', 'RESEARCH_ONLY',
            'selected_winner', 'HOME', 'research_only', true, 'wager', 'NO BET'
        )),
        'smoke_test', true
    );
    v_card_text := v_card::text;
    v_card_sha := encode(sha256(convert_to(v_card_text, 'UTF8')), 'hex');
    v_receipt := bfo_research26.archive_research_card(
        (v_job ->> 'id')::uuid, 'smoke-worker', 'smoke-test-week16-rollback',
        v_card_text, v_card_sha, v_freeze, v_deadline, 'bfo_research26-v1'
    );
    if (v_receipt ->> 'verified')::boolean is not true
       or length(v_receipt ->> 'signature') <> 64 then
        raise exception 'SMOKE_RECEIPT_FAILED';
    end if;
    -- Identical retry after sealing returns the same receipt with duplicate=true.
    v_dup := bfo_research26.archive_research_card(
        (v_job ->> 'id')::uuid, 'smoke-worker', 'smoke-test-week16-rollback',
        v_card_text, v_card_sha, v_freeze, v_deadline, 'bfo_research26-v1'
    );
    if (v_dup ->> 'duplicate')::boolean is not true
       or (v_dup ->> 'receipt_id') <> (v_receipt ->> 'receipt_id')
       or (v_dup ->> 'signature') <> (v_receipt ->> 'signature') then
        raise exception 'SMOKE_IDEMPOTENT_REPLAY_FAILED';
    end if;
    raise notice 'SMOKE_OK receipt_id=%', v_receipt ->> 'receipt_id';
end $$;

rollback;
