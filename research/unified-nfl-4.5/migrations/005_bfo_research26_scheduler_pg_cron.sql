-- ForecastEdge Unified NFL Research 4.5
-- Migration 005: independent wake scheduling with Supabase pg_cron + pg_net.
--
-- Research only. NO BET. No GitHub scheduler, no new Cloudflare account, no
-- paid service. Uses the staging Supabase project's bundled pg_cron and pg_net
-- extensions to call the signed worker POST /tick every 5 minutes.
--
-- Additive only. Creates one restricted config table, helper functions, and one
-- pg_cron job. It never drops, truncates, updates, or deletes archive rows.
--
-- Required settings on the staging Supabase project (never commit values):
--   Vault secret bfo_research26_worker_tick_url  -> https://<render-staging>/tick
--   Vault secret bfo_research26_worker_hmac      -> same value as RESEARCH42_WORKER_HMAC
-- Fallbacks for projects without Vault (SQL editor only):
--   bfo_research26.scheduler_config rows 'worker_tick_url' and 'worker_hmac'
--   or custom database settings app.bfo_research26_worker_tick_url /
--   app.bfo_research26_worker_hmac.
--
-- Apply only to the isolated staging archive project. Never apply to production.

-- ---------------------------------------------------------------------------
-- 1) Ensure pg_cron and pg_net exist. Supabase enables both for free; on a
--    managed project they are also enabled from Database -> Extensions.
-- ---------------------------------------------------------------------------
do $ext$
begin
    begin
        if not exists (select 1 from pg_extension where extname = 'pg_cron') then
            create extension if not exists pg_cron;
        end if;
    exception when others then
        null;
    end;
    begin
        if not exists (select 1 from pg_extension where extname = 'pg_net') then
            create extension if not exists pg_net;
        end if;
    exception when others then
        null;
    end;
end $ext$;

do $ext_check$
begin
    if not exists (
        select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'cron' and p.proname = 'schedule'
    ) then
        raise exception 'BFO_RESEARCH45_PG_CRON_REQUIRED: enable the free pg_cron extension in the staging Supabase project';
    end if;
    if not exists (
        select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'net' and p.proname = 'http_post'
    ) then
        raise exception 'BFO_RESEARCH45_PG_NET_REQUIRED: enable the free pg_net extension in the staging Supabase project';
    end if;
end $ext_check$;

-- ---------------------------------------------------------------------------
-- 2) Restricted scheduler configuration. No API role can read or write it.
-- ---------------------------------------------------------------------------
create table if not exists bfo_research26.scheduler_config (
    name text primary key check (name in ('worker_tick_url', 'worker_hmac')),
    value text not null,
    updated_at timestamptz not null default clock_timestamp()
);

alter table bfo_research26.scheduler_config enable row level security;
revoke all on table bfo_research26.scheduler_config
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

-- Resolve a scheduler setting from Vault, then scheduler_config, then a custom
-- database setting. Never returns a value through any API-granted RPC.
create or replace function bfo_research26.scheduler_value(p_name text)
returns text
language plpgsql
stable
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_key text;
    v_vault_name text;
    v_value text;
begin
    if p_name not in ('worker_tick_url', 'worker_hmac') then
        raise exception 'INVALID_SCHEDULER_SETTING' using errcode = '22023';
    end if;
    v_vault_name := 'bfo_research26_' || p_name;
    if to_regclass('vault.decrypted_secrets') is not null then
        begin
            execute 'select decrypted_secret from vault.decrypted_secrets where name = $1 limit 1'
                into v_key using v_vault_name;
        exception when others then
            v_key := null;
        end;
    end if;
    if v_key is null or length(v_key) = 0 then
        begin
            select value into v_key from bfo_research26.scheduler_config where name = p_name;
        exception when others then
            v_key := null;
        end;
    end if;
    if v_key is null or length(v_key) = 0 then
        v_key := nullif(current_setting('app.bfo_research26_' || p_name, true), '');
    end if;
    if p_name = 'worker_hmac' and (v_key is null or length(v_key) < 32) then
        return null;
    end if;
    if p_name = 'worker_tick_url' and (v_key is null or v_key !~ '^https://') then
        return null;
    end if;
    return v_key;
end;
$$;

revoke all on function bfo_research26.scheduler_value(text) from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

-- ---------------------------------------------------------------------------
-- 3) Signed wake call. Builds the exact JSON body, signs it with HMAC-SHA256
--    over the body bytes, and posts it with pg_net. The body matches the
--    worker /tick contract: {"issued": <db epoch seconds>, "nonce": "<uuid>"}.
--    The worker verifies the signature over the raw body and rejects stale
--    issued times (>150 s).
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.scheduler_wake_worker()
returns jsonb
language plpgsql
volatile
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_url text;
    v_hmac text;
    v_body jsonb;
    v_signature text;
    v_request_id bigint;
begin
    v_url := bfo_research26.scheduler_value('worker_tick_url');
    v_hmac := bfo_research26.scheduler_value('worker_hmac');
    if v_url is null then
        return jsonb_build_object('requested', false, 'reason', 'WORKER_TICK_URL_MISSING', 'research_only', true, 'wager', 'NO BET');
    end if;
    if v_hmac is null then
        return jsonb_build_object('requested', false, 'reason', 'WORKER_HMAC_MISSING', 'research_only', true, 'wager', 'NO BET');
    end if;

    v_body := jsonb_build_object(
        'issued', floor(extract(epoch from clock_timestamp()))::bigint,
        'nonce', gen_random_uuid()::text
    );
    v_signature := bfo_research26.hmac_sha256_hex(v_body::text, v_hmac);

    v_request_id := net.http_post(
        v_url,
        v_body,
        '{}'::jsonb,
        jsonb_build_object(
            'Content-Type', 'application/json',
            'X-Research42-Signature', v_signature,
            'User-Agent', 'ForecastEdge-Research45-pg-cron'
        ),
        30000
    );
    return jsonb_build_object(
        'requested', true,
        'request_id', v_request_id,
        'research_only', true,
        'wager', 'NO BET'
    );
end;
$$;

revoke all on function bfo_research26.scheduler_wake_worker() from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

-- ---------------------------------------------------------------------------
-- 4) Schedule every 5 minutes. Re-applying updates the same named job.
-- ---------------------------------------------------------------------------
do $schedule$
declare
    v_job_id bigint;
begin
    select jobid into v_job_id from cron.job where jobname = 'bfo_research26-worker-tick';
    if v_job_id is not null then
        perform cron.unschedule(v_job_id);
    end if;
    perform cron.schedule(
        'bfo_research26-worker-tick',
        '*/5 * * * *',
        'select bfo_research26.scheduler_wake_worker()'
    );
end $schedule$;

-- ---------------------------------------------------------------------------
-- 5) Read-only scheduler self-check RPC for worker diagnostics. Never returns
--    the URL value, the HMAC value, or any signature.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.scheduler_selfcheck()
returns jsonb
language plpgsql
volatile
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_cron boolean;
    v_net boolean;
    v_job jsonb;
    v_last jsonb;
begin
    select exists (
        select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'cron' and p.proname = 'schedule'
    ) into v_cron;
    select exists (
        select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'net' and p.proname = 'http_post'
    ) into v_net;

    v_job := null;
    if v_cron then
        begin
            select jsonb_build_object(
                'job_scheduled', true,
                'schedule', j.schedule,
                'active', j.active,
                'command_ok', (j.command like '%scheduler_wake_worker%')
            ) into v_job
            from cron.job j
            where j.jobname = 'bfo_research26-worker-tick'
            limit 1;
        exception when others then
            v_job := null;
        end;
    end if;

    v_last := null;
    if v_net then
        begin
            select jsonb_build_object(
                'status_code', r.status_code,
                'timed_out', r.timed_out
            ) into v_last
            from net._http_response r
            order by r.id desc
            limit 1;
        exception when others then
            v_last := null;
        end;
    end if;

    return jsonb_build_object(
        'pg_cron_available', v_cron,
        'pg_net_available', v_net,
        'job_name', 'bfo_research26-worker-tick',
        'job', v_job,
        'tick_url_configured', bfo_research26.scheduler_value('worker_tick_url') is not null,
        'hmac_configured', bfo_research26.scheduler_value('worker_hmac') is not null,
        'last_request', v_last,
        'research_only', true,
        'wager', 'NO BET'
    );
end;
$$;

revoke all on function bfo_research26.scheduler_selfcheck() from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
grant execute on function bfo_research26.scheduler_selfcheck() to bfo_research_worker;
