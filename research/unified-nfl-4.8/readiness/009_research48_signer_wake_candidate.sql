-- ForecastEdge Unified NFL Research 4.8
-- Review-only candidate 009: bounded existing-account pg_cron signer wake.
--
-- Research only. NO BET. NOT APPLIED LIVE. This review candidate does not
-- activate a scheduler and does not change the seven existing schedulers,
-- existing bfo_research26-worker-tick, publication service or net ACLs.
--
-- Design constraints:
--   * Uses the existing staging Supabase account and free pg_cron/pg_net.
--   * Adds only one separate cron job: bfo_research48-signer-wake.
--   * Dedicated wake URL and RESEARCH48_SIGNER_WAKE_HMAC live in Vault only,
--     under names bfo_research48_signer_wake_url / bfo_research48_signer_wake_hmac.
--   * The wrapper signs only the fixed body {action, issued, nonce} and posts
--     it to the isolated signer /wake endpoint. No signer key, intake JWT,
--     service-role key or existing publication tick secret is read or sent.
--   * Approved UTC window only: 2026-12-23 13:00:00Z <= now < 16:00:00Z and
--     before the hard deadline 16:30:00Z. The private timestamp helper exists
--     only so local PGlite tests can prove signing; the no-argument production
--     wrapper always calls clock_timestamp() itself.
--   * After approval, unschedule only bfo_research48-signer-wake after the
--     window. Do not run broad REVOKEs on schema net.

create or replace function bfo_research26.scheduler48_wake_value(p_name text)
returns text
language plpgsql
stable
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_vault_name text;
    v_value text;
begin
    if p_name not in ('signer_wake_url', 'signer_wake_hmac') then
        raise exception 'INVALID_SCHEDULER48_WAKE_SETTING' using errcode = '22023';
    end if;
    v_vault_name := 'bfo_research48_' || p_name;
    if to_regclass('vault.decrypted_secrets') is null then
        return null;
    end if;
    begin
        execute 'select decrypted_secret from vault.decrypted_secrets where name = $1 limit 1'
            into v_value using v_vault_name;
    exception when others then
        v_value := null;
    end;
    if p_name = 'signer_wake_hmac' and (v_value is null or length(v_value) < 32) then
        return null;
    end if;
    if p_name = 'signer_wake_url' and (v_value is null or v_value !~ '^https://') then
        return null;
    end if;
    return v_value;
end;
$$;

revoke all on function bfo_research26.scheduler48_wake_value(text)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

create or replace function bfo_research26.scheduler48_wake_signer_at(p_now timestamptz)
returns jsonb
language plpgsql
volatile
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_window_start timestamptz := '2026-12-23 13:00:00+00'::timestamptz;
    v_window_end timestamptz := '2026-12-23 16:00:00+00'::timestamptz;
    v_hard_deadline timestamptz := '2026-12-23 16:30:00+00'::timestamptz;
    v_url text;
    v_hmac text;
    v_body jsonb;
    v_signature text;
    v_request_id bigint;
begin
    if p_now is null or p_now < v_window_start or p_now >= v_window_end
       or p_now >= v_hard_deadline then
        return jsonb_build_object(
            'requested', false, 'reason', 'OUTSIDE_APPROVED_WINDOW',
            'research_only', true, 'wager', 'NO BET'
        );
    end if;
    v_url := bfo_research26.scheduler48_wake_value('signer_wake_url');
    v_hmac := bfo_research26.scheduler48_wake_value('signer_wake_hmac');
    if v_url is null then
        return jsonb_build_object(
            'requested', false, 'reason', 'SIGNER_WAKE_URL_MISSING',
            'research_only', true, 'wager', 'NO BET'
        );
    end if;
    if v_hmac is null then
        return jsonb_build_object(
            'requested', false, 'reason', 'SIGNER_WAKE_HMAC_MISSING',
            'research_only', true, 'wager', 'NO BET'
        );
    end if;

    v_body := jsonb_build_object(
        'action', 'signer_wake',
        'issued', floor(extract(epoch from p_now))::bigint,
        'nonce', gen_random_uuid()::text
    );
    v_signature := bfo_research26.hmac_sha256_hex(v_body::text, v_hmac);
    v_request_id := net.http_post(
        v_url,
        v_body,
        '{}'::jsonb,
        jsonb_build_object(
            'Content-Type', 'application/json',
            'X-Research48-Signature', v_signature,
            'User-Agent', 'ForecastEdge-Research48-signer-pg-cron'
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

revoke all on function bfo_research26.scheduler48_wake_signer_at(timestamptz)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

create or replace function bfo_research26.scheduler_wake_signer()
returns jsonb
language plpgsql
volatile
security definer
set search_path = bfo_research26, pg_catalog
as $$
begin
    return bfo_research26.scheduler48_wake_signer_at(clock_timestamp());
end;
$$;

revoke all on function bfo_research26.scheduler_wake_signer()
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

-- Add only the single bounded signer wake job. Existing seven schedulers and
-- bfo_research26-worker-tick are not modified.
do $schedule48$
declare
    v_job_id bigint;
begin
    select jobid into v_job_id
      from cron.job where jobname = 'bfo_research48-signer-wake';
    if v_job_id is not null then
        perform cron.unschedule(v_job_id);
    end if;
    perform cron.schedule(
        'bfo_research48-signer-wake',
        '0 13,14,15 23 12 *',
        'select bfo_research26.scheduler_wake_signer()'
    );
end $schedule48$;
