-- ForecastEdge Unified NFL Research 4.5
-- Migration 004: restricted research-only roles and least-privilege grants.
--
-- Additive only. Creates two dedicated NOLOGIN roles and replaces grants and
-- one diagnostic function. It never drops, truncates, updates, or deletes any
-- historical row in bfo_research26.
--
-- Roles:
--   * bfo_research_worker   - PostgREST role for the worker. It can only call
--                             claim/evidence/supplement/archive/block/clock/
--                             receipt/selfcheck RPCs. It cannot enqueue jobs and
--                             has no direct table or sequence privileges.
--   * bfo_research_enqueuer - PostgREST role for enqueue only. It can call
--                             enqueue_research_job and research_server_time.
--
-- service_role, anon, authenticated, and public lose every privilege on the
-- bfo_research26 schema, its tables, its sequences, and its functions.
--
-- Research only. NO BET. Apply only to the isolated staging archive project.
-- Never apply to production.

-- ---------------------------------------------------------------------------
-- 1) Dedicated roles. NOLOGIN + NOINHERIT: they can only be assumed by
--    PostgREST's authenticator through SET ROLE.
-- ---------------------------------------------------------------------------
do $roles$
begin
    if not exists (select 1 from pg_roles where rolname = 'bfo_research_worker') then
        create role bfo_research_worker nologin noinherit;
    end if;
    if not exists (select 1 from pg_roles where rolname = 'bfo_research_enqueuer') then
        create role bfo_research_enqueuer nologin noinherit;
    end if;
end $roles$;

-- PostgREST connects as authenticator and switches to the JWT role claim.
do $auth$
begin
    if exists (select 1 from pg_roles where rolname = 'authenticator') then
        execute 'grant bfo_research_worker to authenticator';
        execute 'grant bfo_research_enqueuer to authenticator';
    end if;
end $auth$;

-- ---------------------------------------------------------------------------
-- 2) Remove the broad service_role path and all direct schema access.
-- ---------------------------------------------------------------------------
revoke all on schema bfo_research26 from public, anon, authenticated, service_role;
revoke all on schema bfo_research26 from bfo_research_worker, bfo_research_enqueuer;
grant usage on schema bfo_research26 to bfo_research_worker, bfo_research_enqueuer;

revoke all on all tables in schema bfo_research26
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
revoke all on all sequences in schema bfo_research26
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

alter default privileges in schema bfo_research26
    revoke all on tables from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
alter default privileges in schema bfo_research26
    revoke all on sequences from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
alter default privileges in schema bfo_research26
    revoke all on functions from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

-- Remove every EXECUTE grant, including from service_role, on existing
-- functions. The minimal grants are added back below.
revoke all on all functions in schema bfo_research26
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

-- ---------------------------------------------------------------------------
-- 3) Least-privilege RPC grants.
-- ---------------------------------------------------------------------------
-- Enqueuer role: create jobs and read the database clock only.
grant execute on function bfo_research26.enqueue_research_job(
    text, integer, integer, text, timestamptz, timestamptz, timestamptz, jsonb
) to bfo_research_enqueuer;
grant execute on function bfo_research26.research_server_time() to bfo_research_enqueuer;

-- Worker role: execute claimed research jobs only. No enqueue grant.
grant execute on function bfo_research26.claim_research_job(text, integer) to bfo_research_worker;
grant execute on function bfo_research26.claim_research_job_by_id(uuid, text, integer) to bfo_research_worker;
grant execute on function bfo_research26.record_research_evidence(
    uuid, text, text, text, text, timestamptz, timestamptz, text, bigint, text, boolean, text, jsonb
) to bfo_research_worker;
grant execute on function bfo_research26.record_research_supplement(uuid, text, jsonb) to bfo_research_worker;
grant execute on function bfo_research26.archive_research_card(
    uuid, text, text, text, text, timestamptz, timestamptz, text
) to bfo_research_worker;
grant execute on function bfo_research26.block_research_job(uuid, text, text) to bfo_research_worker;
grant execute on function bfo_research26.research_server_time() to bfo_research_worker;
grant execute on function bfo_research26.get_research_receipt(uuid) to bfo_research_worker;
grant execute on function bfo_research26.staging_selfcheck() to bfo_research_worker;

-- Private helpers stay revoked from every API role:
--   hmac_sha256_hex, receipt_key_value, forbid_mutation.

comment on role bfo_research_worker is
    'ForecastEdge research-only worker role. RPC-only least privilege. NO BET.';
comment on role bfo_research_enqueuer is
    'ForecastEdge research-only enqueue role. Enqueue RPC only. NO BET.';
comment on schema bfo_research26 is
    'Restricted ForecastEdge research-only archive. NO BET. Access only through security-definer RPCs granted to bfo_research_worker or bfo_research_enqueuer.';

-- ---------------------------------------------------------------------------
-- 4) Read-only staging self-check, version 4.5. Reports grant state for the
--    new roles and proves service_role has no access. Never returns a secret.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.staging_selfcheck()
returns jsonb
language plpgsql
volatile
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_tables jsonb;
    v_functions jsonb;
begin
    select coalesce(jsonb_object_agg(c.relname, jsonb_build_object(
        'rls_enabled', c.relrowsecurity,
        'anon_select', has_table_privilege('anon', c.oid, 'SELECT'),
        'authenticated_select', has_table_privilege('authenticated', c.oid, 'SELECT'),
        'service_role_select', has_table_privilege('service_role', c.oid, 'SELECT'),
        'worker_select', has_table_privilege('bfo_research_worker', c.oid, 'SELECT'),
        'enqueuer_select', has_table_privilege('bfo_research_enqueuer', c.oid, 'SELECT')
    )), '{}'::jsonb)
    into v_tables
    from pg_class c
    join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'bfo_research26' and c.relkind = 'r';

    select coalesce(jsonb_object_agg(p.proname, jsonb_build_object(
        'anon_execute', has_function_privilege('anon', p.oid, 'EXECUTE'),
        'authenticated_execute', has_function_privilege('authenticated', p.oid, 'EXECUTE'),
        'service_role_execute', has_function_privilege('service_role', p.oid, 'EXECUTE'),
        'worker_execute', has_function_privilege('bfo_research_worker', p.oid, 'EXECUTE'),
        'enqueuer_execute', has_function_privilege('bfo_research_enqueuer', p.oid, 'EXECUTE')
    )), '{}'::jsonb)
    into v_functions
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'bfo_research26'
      and p.proname in (
          'enqueue_research_job', 'claim_research_job', 'claim_research_job_by_id',
          'record_research_evidence', 'record_research_supplement',
          'archive_research_card', 'block_research_job', 'research_server_time',
          'get_research_receipt', 'staging_selfcheck', 'scheduler_selfcheck',
          'receipt_key_value', 'hmac_sha256_hex'
      );

    return jsonb_build_object(
        'schema', 'bfo_research26',
        'migration_version', '4.5',
        'tables', v_tables,
        'functions', v_functions,
        'roles', jsonb_build_object(
            'worker_present', exists (select 1 from pg_roles where rolname = 'bfo_research_worker'),
            'enqueuer_present', exists (select 1 from pg_roles where rolname = 'bfo_research_enqueuer')
        ),
        'service_role_schema_usage', has_schema_privilege('service_role', 'bfo_research26', 'USAGE'),
        'anon_schema_usage', has_schema_privilege('anon', 'bfo_research26', 'USAGE'),
        'authenticated_schema_usage', has_schema_privilege('authenticated', 'bfo_research26', 'USAGE'),
        'broad_roles_schema_usage', jsonb_build_object(
            'service_role', has_schema_privilege('service_role', 'bfo_research26', 'USAGE'),
            'anon', has_schema_privilege('anon', 'bfo_research26', 'USAGE'),
            'authenticated', has_schema_privilege('authenticated', 'bfo_research26', 'USAGE')
        ),
        'vault_available', to_regclass('vault.decrypted_secrets') is not null,
        'receipt_key_available', bfo_research26.receipt_key_value() is not null,
        'server_time', to_char(clock_timestamp() at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
        'pgcrypto_schema', (
            select n.nspname
            from pg_proc p
            join pg_namespace n on n.oid = p.pronamespace
            where p.proname = 'hmac'
              and p.pronargs = 3
              and p.proargtypes[0] = 'bytea'::regtype
              and p.proargtypes[1] = 'bytea'::regtype
              and p.proargtypes[2] = 'text'::regtype
              and pg_get_function_result(p.oid) = 'bytea'
            order by (n.nspname = 'extensions') desc, (n.nspname = 'public') desc
            limit 1
        )
    );
end;
$$;

revoke all on function bfo_research26.staging_selfcheck() from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
grant execute on function bfo_research26.staging_selfcheck() to bfo_research_worker;
