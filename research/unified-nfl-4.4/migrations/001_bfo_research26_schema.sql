-- ForecastEdge Unified NFL Research Integration 4.2
-- Migration 001: restricted Supabase archive schema bfo_research26.
--
-- Scope: research-only, NO BET. Apply only to the isolated Supabase project or
-- schema used for the bfo_research26 archive. This migration creates no
-- production tables and touches no existing ForecastEdge production object.
--
-- Prerequisites:
--   * Supabase project (Postgres + PostgREST + Vault + pgcrypto in extensions).
--   * Add bfo_research26 to the project's exposed PostgREST schemas.
--   * Set Vault secret bfo_research26_receipt_key (>= 32 chars) before sealing
--     any card. Keep the same value in the Render secret RESEARCH42_RECEIPT_KEY.
--   * Never grant this schema or its tables to anon or authenticated roles.

-- 4.4 compatibility repair: pgcrypto may live in `extensions` or another
-- schema. Ensure pgcrypto exists once, then create a fixed wrapper function
-- that resolves the real hmac(bytea, bytea, text) schema at migration time.
create schema if not exists extensions;
do $pgcrypto$
begin
    if not exists (select 1 from pg_extension where extname = 'pgcrypto') then
        begin
            create extension pgcrypto with schema extensions;
        exception when others then
            -- A managed project may preinstall pgcrypto in another schema or
            -- restrict CREATE EXTENSION. The wrapper check below fails with a
            -- clear message if no usable hmac(bytea, bytea, text) exists.
            null;
        end;
    end if;
end $pgcrypto$;

create schema if not exists bfo_research26;

revoke all on schema bfo_research26 from public;
revoke all on schema bfo_research26 from anon;
revoke all on schema bfo_research26 from authenticated;
grant usage on schema bfo_research26 to service_role;

create table if not exists bfo_research26.jobs (
    id uuid primary key default gen_random_uuid(),
    idempotency_key text not null unique check (length(idempotency_key) between 1 and 200),
    season integer not null check (season between 2020 and 2100),
    week integer not null check (week between 1 and 22),
    slot text not null check (slot ~ '^[a-z0-9][a-z0-9._-]{2,80}$'),
    status text not null default 'QUEUED'
        check (status in ('QUEUED', 'CLAIMED', 'ARCHIVED', 'BLOCKED', 'EXPIRED')),
    freeze_at timestamptz not null,
    deadline_at timestamptz not null,
    earliest_kickoff_at timestamptz not null,
    spec jsonb not null check (jsonb_typeof(spec) = 'object'),
    spec_sha256 text not null check (spec_sha256 ~ '^[0-9a-f]{64}$'),
    claimed_by text,
    claimed_at timestamptz,
    claim_expires_at timestamptz,
    attempts integer not null default 0 check (attempts >= 0),
    last_error text,
    research_only boolean not null default true check (research_only),
    wager text not null default 'NO BET' check (wager = 'NO BET'),
    created_at timestamptz not null default clock_timestamp(),
    updated_at timestamptz not null default clock_timestamp(),
    unique (season, week, slot),
    check (freeze_at < deadline_at),
    check (deadline_at <= freeze_at + interval '30 minutes'),
    check (deadline_at <= earliest_kickoff_at),
    check (status <> 'ARCHIVED' or claimed_by is not null),
    check (spec #>> '{research_only}' = 'true' and spec ->> 'wager' = 'NO BET')
);

create table if not exists bfo_research26.evidence (
    id bigint generated always as identity primary key,
    job_id uuid not null references bfo_research26.jobs(id) on delete restrict,
    evidence_key text not null check (length(evidence_key) between 1 and 240),
    source text not null,
    url text not null check (url ~ '^https://'),
    kind text not null check (kind in (
        'OFFICIAL_TEAM_PAGE', 'NFLVERSE_FILE', 'WEATHER_ARCHIVE',
        'MANIFEST', 'SOURCE_METADATA'
    )),
    retrieved_at timestamptz not null,
    published_at timestamptz,
    sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
    bytes bigint not null check (bytes >= 0),
    status text not null check (status in ('VERIFIED', 'REJECTED_LATE', 'REJECTED_UNVERIFIED')),
    pre_freeze boolean not null,
    raw_text text,
    metadata jsonb not null default '{}'::jsonb check (jsonb_typeof(metadata) = 'object'),
    created_at timestamptz not null default clock_timestamp(),
    unique (job_id, evidence_key),
    check (status <> 'VERIFIED' or pre_freeze)
);

create table if not exists bfo_research26.archive_cards (
    id uuid primary key default gen_random_uuid(),
    job_id uuid not null unique references bfo_research26.jobs(id) on delete restrict,
    season integer not null,
    week integer not null,
    slot text not null,
    idempotency_key text not null,
    card_text text not null,
    card jsonb not null check (jsonb_typeof(card) = 'object'),
    card_sha256 text not null check (card_sha256 ~ '^[0-9a-f]{64}$'),
    freeze_at timestamptz not null,
    deadline_at timestamptz not null,
    sealed_at timestamptz not null default clock_timestamp(),
    key_id text not null,
    unique (season, week, slot),
    unique (idempotency_key),
    check (card_sha256 = encode(sha256(convert_to(card_text, 'UTF8')), 'hex')),
    check (sealed_at >= freeze_at),
    check (sealed_at < deadline_at),
    check (card ->> 'research_only' = 'true'),
    check (card ->> 'wager' = 'NO BET'),
    check (card ->> 'status' = 'RESEARCH_ONLY'),
    check ((card ->> 'count')::integer = jsonb_array_length(card -> 'games'))
);

create table if not exists bfo_research26.archive_receipts (
    receipt_id uuid primary key,
    card_id uuid not null unique references bfo_research26.archive_cards(id) on delete restrict,
    job_id uuid not null unique references bfo_research26.jobs(id) on delete restrict,
    slot text not null,
    idempotency_key text not null unique,
    card_sha256 text not null check (card_sha256 ~ '^[0-9a-f]{64}$'),
    receipt_json jsonb not null,
    signature text not null check (signature ~ '^[0-9a-f]{64}$'),
    key_id text not null,
    sealed_at timestamptz not null,
    freeze_at timestamptz not null,
    deadline_at timestamptz not null,
    created_at timestamptz not null default clock_timestamp(),
    check (sealed_at >= freeze_at),
    check (sealed_at < deadline_at)
);

create table if not exists bfo_research26.supplements (
    id bigint generated always as identity primary key,
    job_id uuid not null references bfo_research26.jobs(id) on delete restrict,
    kind text not null check (kind in (
        'HYPOTHETICAL_QB_SCENARIO', 'INJURY_TRIAGE', 'ACQUISITION_NOTE'
    )),
    payload_text text not null,
    payload jsonb not null,
    sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
    created_at timestamptz not null default clock_timestamp(),
    unique (job_id, kind, sha256)
);

create table if not exists bfo_research26.audit_events (
    id bigint generated always as identity primary key,
    job_id uuid references bfo_research26.jobs(id) on delete restrict,
    event text not null,
    at timestamptz not null default clock_timestamp(),
    actor text,
    detail jsonb not null default '{}'::jsonb
);

-- Restricted runtime configuration. Used only as a fallback when the project
-- does not expose Vault. Never readable directly by anon, authenticated, or
-- service_role; only the security-definer RPCs read it.
create table if not exists bfo_research26.runtime_config (
    name text primary key check (name in ('receipt_key')),
    value text not null,
    updated_at timestamptz not null default clock_timestamp()
);

-- Compatibility wrapper for pgcrypto hmac regardless of extension schema.
do $hmac_wrapper$
declare
    v_schema text;
begin
    select n.nspname into v_schema
      from pg_proc p
      join pg_namespace n on n.oid = p.pronamespace
     where p.proname = 'hmac'
       and p.pronargs = 3
       and p.proargtypes[0] = 'bytea'::regtype
       and p.proargtypes[1] = 'bytea'::regtype
       and p.proargtypes[2] = 'text'::regtype
       and pg_get_function_result(p.oid) = 'bytea'
       and n.nspname not in ('pg_catalog', 'information_schema')
     order by (n.nspname = 'extensions') desc, (n.nspname = 'public') desc
     limit 1;
    if v_schema is null then
        raise exception 'BFO_RESEARCH26_PGCRYPTO_REQUIRED: enable pgcrypto before migration 001';
    end if;
    execute format(
        $fmt$
        create or replace function bfo_research26.hmac_sha256_hex(p_message text, p_key text)
        returns text
        language sql
        immutable
        strict
        set search_path = pg_catalog
        as $body$
            select encode(%I.hmac(convert_to(p_message, 'UTF8'), convert_to(p_key, 'UTF8'), 'sha256'), 'hex')
        $body$;
        $fmt$, v_schema);
end $hmac_wrapper$;

revoke all on table bfo_research26.runtime_config from public, anon, authenticated, service_role;

-- Append-only protection for evidence, cards, receipts, supplements, and audit.
create or replace function bfo_research26.forbid_mutation()
returns trigger
language plpgsql
set search_path = bfo_research26, pg_catalog
as $$
begin
    raise exception 'BFO_RESEARCH26_APPEND_ONLY' using errcode = 'P0001';
end;
$$;

do $$
declare t text;
begin
    foreach t in array array['evidence', 'archive_cards', 'archive_receipts', 'supplements', 'audit_events'] loop
        execute format('drop trigger if exists %I on bfo_research26.%I', 'forbid_' || t || '_mutation', t);
        execute format(
            'create trigger %I before update or delete or truncate on bfo_research26.%I '
            'for each statement execute function bfo_research26.forbid_mutation()',
            'forbid_' || t || '_mutation', t
        );
    end loop;
    drop trigger if exists forbid_jobs_delete on bfo_research26.jobs;
    create trigger forbid_jobs_delete
        before delete on bfo_research26.jobs
        for each statement execute function bfo_research26.forbid_mutation();
end $$;

-- Row level security on every table. No anon/authenticated access policies exist.
do $$
declare t text;
begin
    foreach t in array array['jobs', 'evidence', 'archive_cards', 'archive_receipts', 'supplements', 'audit_events', 'runtime_config'] loop
        execute format('alter table bfo_research26.%I enable row level security', t);
        execute format('revoke all on table bfo_research26.%I from public, anon, authenticated, service_role', t);
    end loop;
end $$;

revoke all on function bfo_research26.hmac_sha256_hex(text, text) from public, anon, authenticated, service_role;

revoke all on all sequences in schema bfo_research26 from public, anon, authenticated, service_role;
alter default privileges in schema bfo_research26 revoke all on tables from public, anon, authenticated, service_role;
alter default privileges in schema bfo_research26 revoke all on sequences from public, anon, authenticated, service_role;
alter default privileges in schema bfo_research26 revoke all on functions from public, anon, authenticated;

comment on schema bfo_research26 is
    'Restricted ForecastEdge research-only archive. NO BET. Access only through security-definer RPCs granted to service_role.';
comment on function bfo_research26.hmac_sha256_hex(text, text) is
    'Restricted HMAC-SHA256 wrapper that resolves the staging project pgcrypto schema.';
