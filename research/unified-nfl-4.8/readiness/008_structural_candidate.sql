-- ForecastEdge Unified NFL Research 4.8
-- Migration 008 STRUCTURAL CANDIDATE (review only, not approved):
-- verifiable canonical document binding, full-slate coverage, split
-- intake/publication roles, immutable pre-freeze inputs and bindings.
--
-- Derived from the 4.8 candidate. Section 8 scheduler/pg_net ACL changes are
-- deliberately excluded. No cron job is created, changed or removed here.
-- Research only. NO BET. Do not apply without explicit approval.
--
-- Adds:
--   * bfo_research_intake    - claims, records signed inputs/evidence, seals.
--   * bfo_research_publisher - publication-only; no input/evidence/seal RPCs.
--   * research48_attestation_keys, prefreeze_inputs, prefreeze_bundles,
--     publication_bindings.
--   * guard48_* triggers verifying canonical v2 attestations, exact canonical
--     document hash, full slate against job spec, engine revision, source
--     manifest, evidence coverage and publication binding.

-- ---------------------------------------------------------------------------
-- 0) Split roles (create if absent; no privilege elevation).
-- ---------------------------------------------------------------------------
do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'bfo_research_intake') then
        create role bfo_research_intake nologin noinherit;
    end if;
    if not exists (select 1 from pg_roles where rolname = 'bfo_research_publisher') then
        create role bfo_research_publisher nologin noinherit;
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticator') then
        execute 'grant bfo_research_intake to authenticator';
        execute 'grant bfo_research_publisher to authenticator';
    end if;
end $$;

-- ---------------------------------------------------------------------------
-- 1) Locked verifier keys and append-only 4.8 tables.
-- ---------------------------------------------------------------------------
create table if not exists bfo_research26.research48_attestation_keys (
    key_id text primary key check (length(key_id) between 1 and 120),
    secret text not null check (length(secret) >= 32),
    active boolean not null default true,
    created_at timestamptz not null default clock_timestamp()
);
alter table bfo_research26.research48_attestation_keys enable row level security;
revoke all on table bfo_research26.research48_attestation_keys
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

create table if not exists bfo_research26.prefreeze_inputs (
    id bigserial primary key,
    job_id uuid not null references bfo_research26.jobs(id),
    input_key text not null check (length(input_key) between 1 and 300),
    source text not null,
    url text not null check (url ~ '^https://'),
    kind text not null check (kind in ('OFFICIAL_TEAM_PAGE','NFLVERSE_FILE','WEATHER_ARCHIVE','MANIFEST','SOURCE_METADATA')),
    sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
    bytes bigint not null check (bytes > 0),
    raw_text text,
    content_bytes bytea,
    source_id text not null,
    publisher text not null,
    prediction_input_sha256 text not null check (prediction_input_sha256 ~ '^[0-9a-f]{64}$'),
    attestation jsonb not null,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default clock_timestamp(),
    unique (job_id, input_key),
    check (raw_text is not null or content_bytes is not null)
);
alter table bfo_research26.prefreeze_inputs enable row level security;
revoke all on table bfo_research26.prefreeze_inputs
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

create table if not exists bfo_research26.prefreeze_bundles (
    job_id uuid primary key references bfo_research26.jobs(id),
    bundle_text text not null,
    bundle_sha256 text not null check (bundle_sha256 ~ '^[0-9a-f]{64}$'),
    snapshots_sha256 text not null check (snapshots_sha256 ~ '^[0-9a-f]{64}$'),
    input_keys_sha256 text not null check (input_keys_sha256 ~ '^[0-9a-f]{64}$'),
    evidence_set_sha256 text not null check (evidence_set_sha256 ~ '^[0-9a-f]{64}$'),
    prediction_input_sha256 text not null check (prediction_input_sha256 ~ '^[0-9a-f]{64}$'),
    document_hash_version text,
    document_sha256 text check (document_sha256 is null or document_sha256 ~ '^[0-9a-f]{64}$'),
    document_canonical_text text,
    slate_sha256 text check (slate_sha256 is null or slate_sha256 ~ '^[0-9a-f]{64}$'),
    engine_revision text,
    source_manifest_sha256 text check (source_manifest_sha256 is null or source_manifest_sha256 ~ '^[0-9a-f]{64}$'),
    input_count integer not null check (input_count > 0),
    created_at timestamptz not null default clock_timestamp()
);
alter table bfo_research26.prefreeze_bundles add column if not exists document_hash_version text;
alter table bfo_research26.prefreeze_bundles add column if not exists document_sha256 text;
alter table bfo_research26.prefreeze_bundles add column if not exists document_canonical_text text;
alter table bfo_research26.prefreeze_bundles add column if not exists slate_sha256 text;
alter table bfo_research26.prefreeze_bundles add column if not exists engine_revision text;
alter table bfo_research26.prefreeze_bundles add column if not exists source_manifest_sha256 text;
alter table bfo_research26.prefreeze_bundles enable row level security;
revoke all on table bfo_research26.prefreeze_bundles
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

create table if not exists bfo_research26.publication_bindings (
    card_id uuid primary key references bfo_research26.archive_cards(id),
    job_id uuid not null unique references bfo_research26.jobs(id),
    card_sha256 text not null check (card_sha256 ~ '^[0-9a-f]{64}$'),
    bundle_sha256 text not null check (bundle_sha256 ~ '^[0-9a-f]{64}$'),
    input_keys_sha256 text not null check (input_keys_sha256 ~ '^[0-9a-f]{64}$'),
    evidence_set_sha256 text not null check (evidence_set_sha256 ~ '^[0-9a-f]{64}$'),
    prediction_input_sha256 text not null check (prediction_input_sha256 ~ '^[0-9a-f]{64}$'),
    document_sha256 text check (document_sha256 is null or document_sha256 ~ '^[0-9a-f]{64}$'),
    document_hash_version text,
    slate_sha256 text check (slate_sha256 is null or slate_sha256 ~ '^[0-9a-f]{64}$'),
    input_count integer not null check (input_count > 0),
    attestation_count integer not null check (attestation_count > 0),
    created_at timestamptz not null default clock_timestamp()
);
alter table bfo_research26.publication_bindings add column if not exists document_sha256 text;
alter table bfo_research26.publication_bindings add column if not exists document_hash_version text;
alter table bfo_research26.publication_bindings add column if not exists slate_sha256 text;
alter table bfo_research26.publication_bindings enable row level security;
revoke all on table bfo_research26.publication_bindings
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

create or replace function bfo_research26.guard48_forbid_mutation() returns trigger
language plpgsql set search_path = pg_catalog, bfo_research26 as $$
begin
    raise exception 'BFO_RESEARCH26_APPEND_ONLY' using errcode = '22023';
end;
$$;
revoke all on function bfo_research26.guard48_forbid_mutation()
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

drop trigger if exists guard48_inputs_update on bfo_research26.prefreeze_inputs;
create trigger guard48_inputs_update before update on bfo_research26.prefreeze_inputs
    for each row execute function bfo_research26.guard48_forbid_mutation();
drop trigger if exists guard48_inputs_delete on bfo_research26.prefreeze_inputs;
create trigger guard48_inputs_delete before delete on bfo_research26.prefreeze_inputs
    for each row execute function bfo_research26.guard48_forbid_mutation();
drop trigger if exists guard48_bundles_update on bfo_research26.prefreeze_bundles;
create trigger guard48_bundles_update before update on bfo_research26.prefreeze_bundles
    for each row execute function bfo_research26.guard48_forbid_mutation();
drop trigger if exists guard48_bundles_delete on bfo_research26.prefreeze_bundles;
create trigger guard48_bundles_delete before delete on bfo_research26.prefreeze_bundles
    for each row execute function bfo_research26.guard48_forbid_mutation();
drop trigger if exists guard48_bindings_update on bfo_research26.publication_bindings;
create trigger guard48_bindings_update before update on bfo_research26.publication_bindings
    for each row execute function bfo_research26.guard48_forbid_mutation();
drop trigger if exists guard48_bindings_delete on bfo_research26.publication_bindings;
create trigger guard48_bindings_delete before delete on bfo_research26.publication_bindings
    for each row execute function bfo_research26.guard48_forbid_mutation();

-- ---------------------------------------------------------------------------
-- 2) Unambiguous canonical messages. Length-prefixed fields; no delimiter
--    concatenation of unconstrained strings.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.guard48_expected_message_v2(
    p_job_id uuid, p_input_key text, p_kind text, p_url text, p_sha256 text,
    p_bytes bigint, p_source_id text, p_publisher text,
    p_prediction_input_sha256 text, p_document_sha256 text,
    p_document_hash_version text, p_slate_sha256 text,
    p_engine_revision text, p_source_manifest_sha256 text
) returns text
language sql immutable
set search_path = pg_catalog
as $$
    select 'bfo_research48.attestation.v2' || E'\n' ||
      'bytes:' || octet_length(p_bytes::text)::text || ':' || p_bytes::text || E'\n' ||
      'document_hash_version:' || octet_length(p_document_hash_version)::text || ':' || p_document_hash_version || E'\n' ||
      'document_sha256:' || octet_length(p_document_sha256)::text || ':' || p_document_sha256 || E'\n' ||
      'engine_revision:' || octet_length(p_engine_revision)::text || ':' || p_engine_revision || E'\n' ||
      'evidence_key:' || octet_length(p_input_key)::text || ':' || p_input_key || E'\n' ||
      'job_id:' || octet_length(p_job_id::text)::text || ':' || p_job_id::text || E'\n' ||
      'kind:' || octet_length(p_kind)::text || ':' || p_kind || E'\n' ||
      'prediction_input_sha256:' || octet_length(p_prediction_input_sha256)::text || ':' || p_prediction_input_sha256 || E'\n' ||
      'publisher:' || octet_length(p_publisher)::text || ':' || p_publisher || E'\n' ||
      'sha256:' || octet_length(p_sha256)::text || ':' || p_sha256 || E'\n' ||
      'slate_sha256:' || octet_length(p_slate_sha256)::text || ':' || p_slate_sha256 || E'\n' ||
      'source_id:' || octet_length(p_source_id)::text || ':' || p_source_id || E'\n' ||
      'source_manifest_sha256:' || octet_length(p_source_manifest_sha256)::text || ':' || p_source_manifest_sha256 || E'\n' ||
      'url:' || octet_length(p_url)::text || ':' || p_url;
$$;
revoke all on function bfo_research26.guard48_expected_message_v2(uuid, text, text, text, text, bigint, text, text, text, text, text, text, text, text)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

create or replace function bfo_research26.guard48_expected_document_message(
    p_job_id uuid, p_document_sha256 text, p_document_hash_version text,
    p_slate_sha256 text, p_game_count integer, p_freeze_utc text,
    p_deadline_utc text, p_engine_revision text, p_source_manifest_sha256 text
) returns text
language sql immutable
set search_path = pg_catalog
as $$
    select 'bfo_research48.document_attestation.v1' || E'\n' ||
      'deadline_utc:' || octet_length(p_deadline_utc)::text || ':' || p_deadline_utc || E'\n' ||
      'document_hash_version:' || octet_length(p_document_hash_version)::text || ':' || p_document_hash_version || E'\n' ||
      'document_sha256:' || octet_length(p_document_sha256)::text || ':' || p_document_sha256 || E'\n' ||
      'engine_revision:' || octet_length(p_engine_revision)::text || ':' || p_engine_revision || E'\n' ||
      'freeze_utc:' || octet_length(p_freeze_utc)::text || ':' || p_freeze_utc || E'\n' ||
      'game_count:' || octet_length(p_game_count::text)::text || ':' || p_game_count::text || E'\n' ||
      'job_id:' || octet_length(p_job_id::text)::text || ':' || p_job_id::text || E'\n' ||
      'slate_sha256:' || octet_length(p_slate_sha256)::text || ':' || p_slate_sha256 || E'\n' ||
      'source_manifest_sha256:' || octet_length(p_source_manifest_sha256)::text || ':' || p_source_manifest_sha256;
$$;
revoke all on function bfo_research26.guard48_expected_document_message(uuid, text, text, text, integer, text, text, text, text)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

create or replace function bfo_research26.guard48_prediction_input_v2(
    p_document_sha256 text, p_slate_sha256 text, p_engine_revision text,
    p_source_manifest_sha256 text, p_input_keys_sha256 text,
    p_evidence_set_sha256 text
) returns text
language sql immutable
set search_path = pg_catalog
as $$
    select encode(sha256(convert_to(
      'bfo_research48.prediction_input.v2' || E'\n' ||
      'document_sha256:' || octet_length(p_document_sha256)::text || ':' || p_document_sha256 || E'\n' ||
      'engine_revision:' || octet_length(p_engine_revision)::text || ':' || p_engine_revision || E'\n' ||
      'evidence_set_sha256:' || octet_length(p_evidence_set_sha256)::text || ':' || p_evidence_set_sha256 || E'\n' ||
      'input_keys_sha256:' || octet_length(p_input_keys_sha256)::text || ':' || p_input_keys_sha256 || E'\n' ||
      'slate_sha256:' || octet_length(p_slate_sha256)::text || ':' || p_slate_sha256 || E'\n' ||
      'source_manifest_sha256:' || octet_length(p_source_manifest_sha256)::text || ':' || p_source_manifest_sha256,
      'UTF8')), 'hex');
$$;
revoke all on function bfo_research26.guard48_prediction_input_v2(text, text, text, text, text, text)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

create or replace function bfo_research26.guard48_attest_ok(
    p_job_id uuid, p_input_key text, p_kind text, p_url text, p_sha256 text,
    p_bytes bigint, p_source_id text, p_publisher text,
    p_prediction_input_sha256 text, p_attestation jsonb
) returns boolean
language plpgsql stable security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_host text;
    v_manifest bfo_research26.source_manifest%rowtype;
    v_key bfo_research26.research48_attestation_keys%rowtype;
    v_expected text;
    v_sig text;
    v_doc_sha text;
    v_doc_ver text;
    v_slate_sha text;
    v_engine text;
    v_manifest_sha text;
begin
    if p_attestation is null or jsonb_typeof(p_attestation) is distinct from 'object' then
        return false;
    end if;
    if p_attestation ->> 'version' is distinct from 'bfo_research48.attestation.v2' then
        return false;
    end if;
    v_doc_sha := p_attestation ->> 'document_sha256';
    v_doc_ver := p_attestation ->> 'document_hash_version';
    v_slate_sha := p_attestation ->> 'slate_sha256';
    v_engine := p_attestation ->> 'engine_revision';
    v_manifest_sha := p_attestation ->> 'source_manifest_sha256';
    if v_doc_sha is null or v_doc_sha !~ '^[0-9a-f]{64}$'
       or v_doc_ver is distinct from 'bfo_research48.document.v1'
       or v_slate_sha is null or v_slate_sha !~ '^[0-9a-f]{64}$'
       or v_engine is null or length(v_engine) < 8
       or v_manifest_sha is null or v_manifest_sha !~ '^[0-9a-f]{64}$' then
        return false;
    end if;
    if p_url is null or p_url !~ '^https://'
       or position('@' in split_part(split_part(p_url, '://', 2), '/', 1)) > 0 then
        return false;
    end if;
    v_host := lower(split_part(split_part(p_url, '://', 2), '/', 1));
    v_host := regexp_replace(v_host, ':[0-9]+$', '');
    select * into v_manifest
      from bfo_research26.source_manifest m
     where m.active is true and m.host = v_host
       and left(p_url, length(m.url_prefix)) = m.url_prefix
     order by length(m.url_prefix) desc limit 1;
    if not found then
        return false;
    end if;
    if p_source_id is distinct from v_manifest.source_id
       or p_publisher is distinct from v_manifest.publisher then
        return false;
    end if;
    select * into v_key from bfo_research26.research48_attestation_keys k
     where k.key_id = p_attestation ->> 'key_id' and k.active is true;
    if not found then
        return false;
    end if;
    v_expected := bfo_research26.guard48_expected_message_v2(
        p_job_id, p_input_key, p_kind, p_url, p_sha256, p_bytes,
        p_source_id, p_publisher, p_prediction_input_sha256,
        v_doc_sha, v_doc_ver, v_slate_sha, v_engine, v_manifest_sha);
    if p_attestation ->> 'message' is distinct from v_expected
       or p_attestation ->> 'job_id' is distinct from p_job_id::text
       or p_attestation ->> 'evidence_key' is distinct from p_input_key
       or p_attestation ->> 'kind' is distinct from p_kind
       or p_attestation ->> 'url' is distinct from p_url
       or p_attestation ->> 'sha256' is distinct from p_sha256
       or p_attestation ->> 'bytes' is distinct from p_bytes::text
       or p_attestation ->> 'source_id' is distinct from p_source_id
       or p_attestation ->> 'publisher' is distinct from p_publisher
       or p_attestation ->> 'prediction_input_sha256' is distinct from p_prediction_input_sha256 then
        return false;
    end if;
    v_sig := bfo_research26.hmac_sha256_hex(v_expected, v_key.secret);
    if p_attestation ->> 'signature' is distinct from v_sig then
        return false;
    end if;
    return true;
end;
$$;
revoke all on function bfo_research26.guard48_attest_ok(uuid, text, text, text, text, bigint, text, text, text, jsonb)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

create or replace function bfo_research26.guard48_document_attest_ok(
    p_job_id uuid, p_document_sha256 text, p_document_hash_version text,
    p_slate_sha256 text, p_game_count integer, p_freeze_utc text,
    p_deadline_utc text, p_engine_revision text, p_source_manifest_sha256 text,
    p_attestation jsonb
) returns boolean
language plpgsql stable security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_key bfo_research26.research48_attestation_keys%rowtype;
    v_expected text;
    v_sig text;
begin
    if p_attestation is null or jsonb_typeof(p_attestation) is distinct from 'object'
       or p_attestation ->> 'version' is distinct from 'bfo_research48.document_attestation.v1' then
        return false;
    end if;
    select * into v_key from bfo_research26.research48_attestation_keys k
     where k.key_id = p_attestation ->> 'key_id' and k.active is true;
    if not found then
        return false;
    end if;
    v_expected := bfo_research26.guard48_expected_document_message(
        p_job_id, p_document_sha256, p_document_hash_version, p_slate_sha256,
        p_game_count, p_freeze_utc, p_deadline_utc, p_engine_revision,
        p_source_manifest_sha256);
    if p_attestation ->> 'message' is distinct from v_expected
       or p_attestation ->> 'job_id' is distinct from p_job_id::text
       or p_attestation ->> 'document_sha256' is distinct from p_document_sha256
       or p_attestation ->> 'document_hash_version' is distinct from p_document_hash_version
       or p_attestation ->> 'slate_sha256' is distinct from p_slate_sha256
       or p_attestation ->> 'game_count' is distinct from p_game_count::text
       or p_attestation ->> 'freeze_utc' is distinct from p_freeze_utc
       or p_attestation ->> 'deadline_utc' is distinct from p_deadline_utc
       or p_attestation ->> 'engine_revision' is distinct from p_engine_revision
       or p_attestation ->> 'source_manifest_sha256' is distinct from p_source_manifest_sha256 then
        return false;
    end if;
    v_sig := bfo_research26.hmac_sha256_hex(v_expected, v_key.secret);
    if p_attestation ->> 'signature' is distinct from v_sig then
        return false;
    end if;
    return true;
end;
$$;
revoke all on function bfo_research26.guard48_document_attest_ok(uuid, text, text, text, integer, text, text, text, text, jsonb)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

-- ---------------------------------------------------------------------------
-- 3) Pre-freeze input trigger: recompute content digest, reject post-freeze
--    writes, forged flags, invalid v2 attestations or mismatched metadata.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.guard48_prefreeze_input() returns trigger
language plpgsql security definer
set search_path = pg_catalog, bfo_research26
as $$
declare
    j bfo_research26.jobs%rowtype;
    stage boolean;
    cutoff timestamptz;
    actual bytea;
    claimed_bin text;
begin
    select * into strict j from bfo_research26.jobs where id = new.job_id;
    stage := j.week = 15 and j.spec -> 'staging_only' = 'true'::jsonb
             and j.slot like 'u44stage-delivery-w15-%';
    if stage is true then
        return new;
    end if;
    cutoff := j.freeze_at;
    if clock_timestamp() >= cutoff or new.created_at >= cutoff then
        raise exception 'G48_INPUT_POST_FREEZE' using errcode = '22023';
    end if;
    if new.raw_text is not null then
        actual := convert_to(new.raw_text, 'UTF8');
        if new.content_bytes is not null and new.content_bytes is distinct from actual then
            raise exception 'G48_INPUT_CONTENT_CONFLICT' using errcode = '22023';
        end if;
        claimed_bin := new.metadata #>> '{source_auth,binary_verified}';
        if claimed_bin = 'true' then
            raise exception 'G48_FORGED_BINARY_FLAG' using errcode = '22023';
        end if;
    else
        if new.content_bytes is null then
            raise exception 'G48_INPUT_CONTENT_REQUIRED' using errcode = '22023';
        end if;
        actual := new.content_bytes;
        if new.metadata #>> '{source_auth,raw_present}' = 'true' then
            raise exception 'G48_FORGED_RAW_FLAG' using errcode = '22023';
        end if;
    end if;
    if new.sha256 is distinct from encode(sha256(actual), 'hex')
       or new.bytes is distinct from octet_length(actual)::bigint then
        raise exception 'G48_INPUT_DIGEST_MISMATCH' using errcode = '22023';
    end if;
    if new.kind = 'OFFICIAL_TEAM_PAGE' and new.raw_text is null then
        raise exception 'G48_INPUT_OFFICIAL_RAW_REQUIRED' using errcode = '22023';
    end if;
    if new.kind = 'OFFICIAL_TEAM_PAGE'
       and (new.metadata ->> 'content_verified') is distinct from 'true' then
        raise exception 'G48_INPUT_OFFICIAL_CONTENT_UNVERIFIED' using errcode = '22023';
    end if;
    if new.prediction_input_sha256 !~ '^[0-9a-f]{64}$' then
        raise exception 'G48_INPUT_BINDING_INVALID' using errcode = '22023';
    end if;
    if not bfo_research26.guard48_attest_ok(
        new.job_id, new.input_key, new.kind, new.url, new.sha256, new.bytes,
        new.source_id, new.publisher, new.prediction_input_sha256, new.attestation) then
        raise exception 'G48_ATTESTATION_INVALID' using errcode = '22023';
    end if;
    if new.metadata ->> 'document_sha256' is distinct from new.attestation ->> 'document_sha256'
       or new.metadata ->> 'document_hash_version' is distinct from new.attestation ->> 'document_hash_version'
       or new.metadata ->> 'slate_sha256' is distinct from new.attestation ->> 'slate_sha256'
       or new.metadata ->> 'engine_revision' is distinct from new.attestation ->> 'engine_revision'
       or new.metadata ->> 'source_manifest_sha256' is distinct from new.attestation ->> 'source_manifest_sha256' then
        raise exception 'G48_INPUT_BINDING_INVALID' using errcode = '22023';
    end if;
    return new;
end;
$$;
revoke all on function bfo_research26.guard48_prefreeze_input()
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
drop trigger if exists guard48_prefreeze_input on bfo_research26.prefreeze_inputs;
create trigger guard48_prefreeze_input before insert on bfo_research26.prefreeze_inputs
    for each row execute function bfo_research26.guard48_prefreeze_input();

-- ---------------------------------------------------------------------------
-- 4) Bundle trigger: exact canonical document hash recomputation, full slate
--    against job spec, complete input coverage and v2 attestation bindings.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.guard48_bundle() returns trigger
language plpgsql security definer
set search_path = pg_catalog, bfo_research26
as $$
declare
    j bfo_research26.jobs%rowtype;
    stage boolean;
    bundle jsonb;
    v_count integer;
    v_keys text;
    v_set text;
    v_pred text;
    v_doc_text text;
    v_doc_sha text;
    v_meta jsonb;
    v_doc jsonb;
    v_slate_ids text[];
    v_slate_sorted text[];
    v_job_ids text[];
    v_slate_sha text;
    v_slate_join text;
    v_engine text;
    v_manifest text;
    v_freeze text;
    v_deadline text;
    v_game_count integer;
begin
    select * into strict j from bfo_research26.jobs where id = new.job_id;
    stage := j.week = 15 and j.spec -> 'staging_only' = 'true'::jsonb
             and j.slot like 'u44stage-delivery-w15-%';
    if stage is true then
        return new;
    end if;
    if clock_timestamp() >= j.freeze_at or new.created_at >= j.freeze_at then
        raise exception 'G48_BUNDLE_POST_FREEZE' using errcode = '22023';
    end if;
    if new.bundle_sha256 is distinct from encode(sha256(convert_to(new.bundle_text, 'UTF8')), 'hex') then
        raise exception 'G48_BUNDLE_DIGEST_MISMATCH' using errcode = '22023';
    end if;
    begin
        bundle := new.bundle_text::jsonb;
    exception when others then
        raise exception 'G48_BUNDLE_INVALID_JSON' using errcode = '22023';
    end;
    if jsonb_typeof(bundle) is distinct from 'object'
       or jsonb_typeof(bundle -> 'research48') is distinct from 'object' then
        raise exception 'G48_BUNDLE_INVALID_JSON' using errcode = '22023';
    end if;
    v_meta := bundle -> 'research48';
    if v_meta ->> 'version' is distinct from 'bfo_research48.bundle.v2' then
        raise exception 'G48_BUNDLE_VERSION_REQUIRED' using errcode = '22023';
    end if;
    if v_meta ->> 'season' is distinct from j.season::text
       or v_meta ->> 'week' is distinct from j.week::text then
        raise exception 'G48_META_SCOPE_MISMATCH' using errcode = '22023';
    end if;
    v_doc := bundle -> 'document';
    if jsonb_typeof(v_doc) is distinct from 'object'
       or jsonb_typeof(v_doc -> 'games') is distinct from 'array'
       or jsonb_array_length(v_doc -> 'games') < 1 then
        raise exception 'G48_DOCUMENT_INVALID' using errcode = '22023';
    end if;
    v_doc_text := v_meta ->> 'document_canonical_text';
    if v_doc_text is null or length(v_doc_text) = 0
       or v_doc_text::jsonb is distinct from v_doc then
        raise exception 'G48_DOCUMENT_HASH_MISMATCH' using errcode = '22023';
    end if;
    if v_meta ->> 'document_hash_version' is distinct from 'bfo_research48.document.v1' then
        raise exception 'G48_DOCUMENT_HASH_MISMATCH' using errcode = '22023';
    end if;
    v_doc_sha := encode(sha256(convert_to('bfo_research48.document.v1' || E'\n' || v_doc_text, 'UTF8')), 'hex');
    if v_meta ->> 'document_sha256' is distinct from v_doc_sha
       or v_meta ->> 'snapshots_sha256' is distinct from v_doc_sha
       or new.snapshots_sha256 is distinct from v_doc_sha then
        raise exception 'G48_DOCUMENT_HASH_MISMATCH' using errcode = '22023';
    end if;
    -- Full slate: unique game ids in the document must exactly equal job spec slate.
    select array_agg(g ->> 'game_id' order by g ->> 'game_id'),
           count(*), count(distinct g ->> 'game_id')
      into v_slate_ids, v_game_count, v_count
      from jsonb_array_elements(v_doc -> 'games') g;
    if v_game_count < 1 or v_game_count <> v_count
       or exists (
           select 1 from jsonb_array_elements(v_doc -> 'games') g
            where g ->> 'game_id' is null or length(g ->> 'game_id') = 0
               or position(E'\n' in (g ->> 'game_id')) > 0
               or position(E'\r' in (g ->> 'game_id')) > 0
               or (g ->> 'game_id') ~ '^[0-9]{4}_'
                  and split_part(g ->> 'game_id', '_', 1) <> j.season::text
               or (g ->> 'season') is null
                  or not ((g ->> 'season') ~ '^[0-9]{4}$')
                  or (g ->> 'season')::int <> j.season
               or (g ->> 'week') is null or (g ->> 'week')::int <> j.week
       ) then
        raise exception 'G48_SLATE_INVALID' using errcode = '22023';
    end if;
    if jsonb_typeof(j.spec -> 'slate') is distinct from 'array'
       or jsonb_array_length(j.spec -> 'slate') < 1 then
        raise exception 'G48_SLATE_COVERAGE_MISMATCH' using errcode = '22023';
    end if;
    select array_agg(s ->> 'game_id' order by s ->> 'game_id')
      into v_job_ids from jsonb_array_elements(j.spec -> 'slate') s;
    if v_job_ids is null or v_slate_ids is distinct from v_job_ids
       or v_game_count <> array_length(v_job_ids, 1) then
        raise exception 'G48_SLATE_COVERAGE_MISMATCH' using errcode = '22023';
    end if;
    select string_agg(gid, E'\n' order by gid) into v_slate_join from unnest(v_slate_ids) gid;
    v_slate_sha := encode(sha256(convert_to('bfo_research48.slate.v1' || E'\n' || v_slate_join, 'UTF8')), 'hex');
    if v_meta ->> 'slate_sha256' is distinct from v_slate_sha
       or v_meta ->> 'slate_count' is distinct from v_game_count::text then
        raise exception 'G48_SLATE_COVERAGE_MISMATCH' using errcode = '22023';
    end if;
    v_engine := v_meta ->> 'engine_revision';
    v_manifest := v_meta ->> 'source_manifest_sha256';
    if v_engine is null or length(v_engine) < 8
       or v_manifest is null or v_manifest !~ '^[0-9a-f]{64}$' then
        raise exception 'G48_BUNDLE_BINDING_MISMATCH' using errcode = '22023';
    end if;
    select count(*) into v_count from bfo_research26.prefreeze_inputs i where i.job_id = new.job_id;
    if v_count < 1 or v_count <> new.input_count or v_game_count < 1 then
        raise exception 'G48_BUNDLE_COVERAGE_MISMATCH' using errcode = '22023';
    end if;
    select encode(sha256(convert_to(string_agg(i.input_key, E'\n' order by i.input_key), 'UTF8')), 'hex')
      into v_keys from bfo_research26.prefreeze_inputs i where i.job_id = new.job_id;
    select encode(sha256(convert_to(string_agg(
               i.input_key || '|' || i.sha256 || '|' || i.bytes::text || '|' || i.source_id,
               E'\n' order by i.input_key), 'UTF8')), 'hex')
      into v_set from bfo_research26.prefreeze_inputs i where i.job_id = new.job_id;
    v_pred := bfo_research26.guard48_prediction_input_v2(
        v_doc_sha, v_slate_sha, v_engine, v_manifest, v_keys, v_set);
    if new.input_keys_sha256 is distinct from v_keys
       or new.evidence_set_sha256 is distinct from v_set
       or new.prediction_input_sha256 is distinct from v_pred then
        raise exception 'G48_BUNDLE_BINDING_MISMATCH' using errcode = '22023';
    end if;
    if v_meta ->> 'input_keys_sha256' is distinct from v_keys
       or v_meta ->> 'evidence_set_sha256' is distinct from v_set
       or v_meta ->> 'prediction_input_sha256' is distinct from v_pred
       or v_meta ->> 'slate_sha256' is distinct from v_slate_sha
       or v_meta ->> 'engine_revision' is distinct from v_engine
       or v_meta ->> 'source_manifest_sha256' is distinct from v_manifest
       or jsonb_typeof(v_meta -> 'inputs') is distinct from 'array'
       or jsonb_array_length(v_meta -> 'inputs') <> v_count then
        raise exception 'G48_BUNDLE_BINDING_MISMATCH' using errcode = '22023';
    end if;
    v_freeze := to_char(j.freeze_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    v_deadline := to_char(j.deadline_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    if v_meta ->> 'freeze_utc' is distinct from v_freeze
       or v_meta ->> 'deadline_utc' is distinct from v_deadline then
        raise exception 'G48_BUNDLE_BINDING_MISMATCH' using errcode = '22023';
    end if;
    if not bfo_research26.guard48_document_attest_ok(
        new.job_id, v_doc_sha, 'bfo_research48.document.v1', v_slate_sha,
        v_game_count, v_freeze, v_deadline, v_engine, v_manifest,
        v_meta -> 'document_attestation') then
        raise exception 'G48_DOCUMENT_ATTESTATION_INVALID' using errcode = '22023';
    end if;
    if exists (
        select 1 from jsonb_array_elements(v_doc -> 'games') g
         where g ->> 'game_id' is null
            or not exists (
                select 1 from jsonb_array_elements(j.spec -> 'slate') s
                 where s ->> 'game_id' = g ->> 'game_id'
            )
    ) then
        raise exception 'G48_SLATE_COVERAGE_MISMATCH' using errcode = '22023';
    end if;
    if exists (
        select 1 from jsonb_array_elements(v_meta -> 'inputs') x
        where not exists (
            select 1 from bfo_research26.prefreeze_inputs i
             where i.job_id = new.job_id
               and i.input_key = x ->> 'evidence_key'
               and i.sha256 = x ->> 'sha256'
               and i.bytes = (x ->> 'bytes')::bigint
               and i.source_id = x ->> 'source_id'
        )
    ) then
        raise exception 'G48_BUNDLE_COVERAGE_MISMATCH' using errcode = '22023';
    end if;
    if exists (
        select 1 from bfo_research26.prefreeze_inputs i
        where i.job_id = new.job_id
          and (i.prediction_input_sha256 is distinct from v_pred
               or i.attestation ->> 'version' is distinct from 'bfo_research48.attestation.v2'
               or i.attestation ->> 'document_sha256' is distinct from v_doc_sha
               or i.attestation ->> 'document_hash_version' is distinct from 'bfo_research48.document.v1'
               or i.attestation ->> 'slate_sha256' is distinct from v_slate_sha
               or i.attestation ->> 'engine_revision' is distinct from v_engine
               or i.attestation ->> 'source_manifest_sha256' is distinct from v_manifest
               or i.metadata ->> 'document_sha256' is distinct from v_doc_sha
               or i.metadata ->> 'slate_sha256' is distinct from v_slate_sha
               or i.metadata ->> 'engine_revision' is distinct from v_engine
               or i.metadata ->> 'source_manifest_sha256' is distinct from v_manifest)
    ) then
        raise exception 'G48_INPUT_BINDING_INVALID' using errcode = '22023';
    end if;
    if bundle -> 'official' is not null and jsonb_typeof(bundle -> 'official' -> 'records') = 'array' then
        if exists (
            select 1 from jsonb_array_elements(bundle -> 'official' -> 'records') r
             where r ->> 'verification' is distinct from 'VERIFIED'
                or (r ->> 'pre_freeze') is distinct from 'true'
                or (r ->> 'content_verified') is distinct from 'true'
        ) then
            raise exception 'G48_OFFICIAL_EVIDENCE_UNVERIFIED' using errcode = '22023';
        end if;
    end if;
    new.document_hash_version := 'bfo_research48.document.v1';
    new.document_sha256 := v_doc_sha;
    new.document_canonical_text := v_doc_text;
    new.slate_sha256 := v_slate_sha;
    new.engine_revision := v_engine;
    new.source_manifest_sha256 := v_manifest;
    return new;
end;
$$;
revoke all on function bfo_research26.guard48_bundle()
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
drop trigger if exists guard48_bundle on bfo_research26.prefreeze_bundles;
create trigger guard48_bundle before insert on bfo_research26.prefreeze_bundles
    for each row execute function bfo_research26.guard48_bundle();

-- ---------------------------------------------------------------------------
-- 5) Evidence trigger: every prospective verified evidence row must match one
--    stored immutable v2-attested input and its canonical document binding.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.guard48_evidence() returns trigger
language plpgsql security definer
set search_path = pg_catalog, bfo_research26
as $$
declare
    j bfo_research26.jobs%rowtype;
    stage boolean;
    inp bfo_research26.prefreeze_inputs%rowtype;
    v_key text;
begin
    select * into strict j from bfo_research26.jobs where id = new.job_id;
    stage := j.week = 15 and j.spec -> 'staging_only' = 'true'::jsonb
             and j.slot like 'u44stage-delivery-w15-%';
    if stage is true or new.status is distinct from 'VERIFIED' then
        return new;
    end if;
    v_key := new.metadata ->> 'prefreeze_input_key';
    if v_key is null or length(v_key) = 0 then
        raise exception 'G48_EVIDENCE_UNATTESTED' using errcode = '22023';
    end if;
    select * into inp from bfo_research26.prefreeze_inputs i
     where i.job_id = new.job_id and i.input_key = v_key;
    if not found then
        raise exception 'G48_EVIDENCE_INPUT_MISSING' using errcode = '22023';
    end if;
    if inp.url is distinct from new.url or inp.sha256 is distinct from new.sha256
       or inp.bytes is distinct from new.bytes or inp.kind is distinct from new.kind
       or inp.source is distinct from new.source then
        raise exception 'G48_EVIDENCE_MISMATCH' using errcode = '22023';
    end if;
    if not bfo_research26.guard48_attest_ok(
        inp.job_id, inp.input_key, inp.kind, inp.url, inp.sha256, inp.bytes,
        inp.source_id, inp.publisher, inp.prediction_input_sha256, inp.attestation) then
        raise exception 'G48_ATTESTATION_INVALID' using errcode = '22023';
    end if;
    if new.raw_text is not null and inp.raw_text is distinct from new.raw_text then
        raise exception 'G48_EVIDENCE_MISMATCH' using errcode = '22023';
    end if;
    if new.raw_text is null and inp.raw_text is not null then
        raise exception 'G48_EVIDENCE_MISMATCH' using errcode = '22023';
    end if;
    if new.raw_text is null and (inp.content_bytes is null
       or encode(sha256(inp.content_bytes), 'hex') is distinct from new.sha256
       or octet_length(inp.content_bytes)::bigint is distinct from new.bytes) then
        raise exception 'G48_EVIDENCE_BINARY_INVALID' using errcode = '22023';
    end if;
    if new.metadata ->> 'prediction_input_sha256' is distinct from inp.prediction_input_sha256
       or new.metadata ->> 'evidence_set_sha256' is null
       or new.metadata ->> 'attestation' is null
       or (new.metadata -> 'attestation' ->> 'version') is distinct from 'bfo_research48.attestation.v2'
       or (new.metadata -> 'attestation' ->> 'signature') is distinct from (inp.attestation ->> 'signature')
       or new.metadata ->> 'document_sha256' is distinct from inp.metadata ->> 'document_sha256'
       or new.metadata ->> 'document_hash_version' is distinct from inp.metadata ->> 'document_hash_version'
       or new.metadata ->> 'slate_sha256' is distinct from inp.metadata ->> 'slate_sha256'
       or new.metadata ->> 'engine_revision' is distinct from inp.metadata ->> 'engine_revision'
       or new.metadata ->> 'source_manifest_sha256' is distinct from inp.metadata ->> 'source_manifest_sha256' then
        raise exception 'G48_EVIDENCE_BINDING_MISMATCH' using errcode = '22023';
    end if;
    if new.raw_text is not null and (new.metadata #>> '{source_auth,binary_verified}') = 'true' then
        raise exception 'G48_FORGED_BINARY_FLAG' using errcode = '22023';
    end if;
    if new.raw_text is null and (new.metadata #>> '{source_auth,raw_present}') = 'true' then
        raise exception 'G48_FORGED_RAW_FLAG' using errcode = '22023';
    end if;
    return new;
end;
$$;
revoke all on function bfo_research26.guard48_evidence()
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
drop trigger if exists guard48_evidence on bfo_research26.evidence;
create trigger guard48_evidence before insert on bfo_research26.evidence
    for each row execute function bfo_research26.guard48_evidence();

-- ---------------------------------------------------------------------------
-- 6) Card trigger: complete evidence coverage, canonical document and
--    full-slate binding, plus immutable publication binding row.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.guard48_card() returns trigger
language plpgsql security definer
set search_path = pg_catalog, bfo_research26
as $$
declare
    j bfo_research26.jobs%rowtype;
    stage boolean;
    b bfo_research26.prefreeze_bundles%rowtype;
    v_total integer;
    v_matched integer;
    v_inputs integer;
    ev jsonb;
    v_card_ids text[];
    v_card_count integer;
    v_card_unique integer;
    v_slate_ids text[];
    v_slate_count integer;
begin
    select * into strict j from bfo_research26.jobs where id = new.job_id;
    stage := j.week = 15 and j.spec -> 'staging_only' = 'true'::jsonb
             and j.slot like 'u44stage-delivery-w15-%';
    if stage is true then
        return new;
    end if;
    select * into b from bfo_research26.prefreeze_bundles pb where pb.job_id = j.id;
    if not found then
        raise exception 'G48_CARD_BUNDLE_MISSING' using errcode = '22023';
    end if;
    ev := new.card -> 'evidence';
    if ev is null or jsonb_typeof(ev) is distinct from 'object'
       or ev ->> 'binding_version' is distinct from 'bfo_research48.binding.v2'
       or ev ->> 'bundle_sha256' is distinct from b.bundle_sha256
       or ev ->> 'input_keys_sha256' is distinct from b.input_keys_sha256
       or ev ->> 'evidence_set_sha256' is distinct from b.evidence_set_sha256
       or ev ->> 'prediction_input_sha256' is distinct from b.prediction_input_sha256
       or ev ->> 'document_sha256' is distinct from b.document_sha256
       or ev ->> 'document_hash_version' is distinct from b.document_hash_version
       or ev ->> 'slate_sha256' is distinct from b.slate_sha256
       or ev ->> 'engine_revision' is distinct from b.engine_revision
       or ev ->> 'source_manifest_sha256' is distinct from b.source_manifest_sha256
       or ev ->> 'pre_freeze_verified_count' is distinct from b.input_count::text
       or ev ->> 'attestation_count' is distinct from b.input_count::text
       or ev ->> 'prefreeze_input_count' is distinct from b.input_count::text
       or ev ->> 'source_authenticated' is distinct from 'true'
       or ev ->> 'pre_freeze_verified' is distinct from 'true' then
        raise exception 'G48_CARD_BINDING_MISMATCH' using errcode = '22023';
    end if;
    select count(*) into v_inputs from bfo_research26.prefreeze_inputs i where i.job_id = j.id;
    select count(*) into v_total from bfo_research26.evidence e
     where e.job_id = j.id and e.status = 'VERIFIED' and e.pre_freeze is true;
    select count(*) into v_matched
      from bfo_research26.evidence e
      join bfo_research26.prefreeze_inputs i
        on i.job_id = e.job_id and i.input_key = e.metadata ->> 'prefreeze_input_key'
     where e.job_id = j.id and e.status = 'VERIFIED' and e.pre_freeze is true
       and i.sha256 = e.sha256 and i.bytes = e.bytes and i.url = e.url
       and i.kind = e.kind and i.source = e.source
       and i.prediction_input_sha256 = b.prediction_input_sha256;
    if v_inputs <> b.input_count or v_total <> b.input_count or v_matched <> b.input_count then
        raise exception 'G48_CARD_COVERAGE_MISMATCH' using errcode = '22023';
    end if;
    if exists (
        select 1 from bfo_research26.prefreeze_inputs i
        where i.job_id = j.id and not exists (
            select 1 from bfo_research26.evidence e
             where e.job_id = i.job_id and e.status = 'VERIFIED'
               and e.metadata ->> 'prefreeze_input_key' = i.input_key
               and e.sha256 = i.sha256 and e.bytes = i.bytes
        )
    ) then
        raise exception 'G48_CARD_COVERAGE_MISMATCH' using errcode = '22023';
    end if;
    -- Published card game IDs must exactly equal the signed bundle slate IDs.
    if jsonb_typeof(new.card -> 'games') is distinct from 'array'
       or jsonb_array_length(new.card -> 'games') < 1
       or (new.card ->> 'count') is null
       or (new.card ->> 'count') !~ '^[0-9]+$' then
        raise exception 'G48_CARD_SLATE_INVALID' using errcode = '22023';
    end if;
    select count(*), count(distinct g ->> 'game_id'),
           array_agg(g ->> 'game_id' order by g ->> 'game_id')
      into v_card_count, v_card_unique, v_card_ids
      from jsonb_array_elements(new.card -> 'games') g;
    if v_card_count < 1 or v_card_count <> v_card_unique
       or (new.card ->> 'count')::int <> v_card_count
       or exists (
           select 1 from jsonb_array_elements(new.card -> 'games') g
            where jsonb_typeof(g -> 'game_id') is distinct from 'string'
               or length(g ->> 'game_id') = 0
               or position(E'\n' in (g ->> 'game_id')) > 0
               or position(E'\r' in (g ->> 'game_id')) > 0
       ) then
        raise exception 'G48_CARD_SLATE_INVALID' using errcode = '22023';
    end if;
    if b.document_canonical_text is null or length(b.document_canonical_text) = 0 then
        raise exception 'G48_CARD_SLATE_MISMATCH' using errcode = '22023';
    end if;
    select count(*), array_agg(g ->> 'game_id' order by g ->> 'game_id')
      into v_slate_count, v_slate_ids
      from jsonb_array_elements((b.document_canonical_text::jsonb) -> 'games') g;
    if v_slate_ids is null or v_card_count <> v_slate_count
       or v_card_ids is distinct from v_slate_ids then
        raise exception 'G48_CARD_SLATE_MISMATCH' using errcode = '22023';
    end if;
    return new;
end;
$$;
revoke all on function bfo_research26.guard48_card()
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
drop trigger if exists guard48_card on bfo_research26.archive_cards;
create trigger guard48_card before insert on bfo_research26.archive_cards
    for each row execute function bfo_research26.guard48_card();

create or replace function bfo_research26.guard48_binding_after_card() returns trigger
language plpgsql security definer
set search_path = pg_catalog, bfo_research26
as $$
declare
    j bfo_research26.jobs%rowtype;
    stage boolean;
    b bfo_research26.prefreeze_bundles%rowtype;
begin
    select * into strict j from bfo_research26.jobs where id = new.job_id;
    stage := j.week = 15 and j.spec -> 'staging_only' = 'true'::jsonb
             and j.slot like 'u44stage-delivery-w15-%';
    if stage is true then
        return new;
    end if;
    select * into b from bfo_research26.prefreeze_bundles pb where pb.job_id = j.id;
    if not found then
        raise exception 'G48_CARD_BUNDLE_MISSING' using errcode = '22023';
    end if;
    insert into bfo_research26.publication_bindings(
        card_id, job_id, card_sha256, bundle_sha256, input_keys_sha256,
        evidence_set_sha256, prediction_input_sha256, document_sha256,
        document_hash_version, slate_sha256, input_count, attestation_count,
        created_at)
    values (new.id, new.job_id, new.card_sha256, b.bundle_sha256,
        b.input_keys_sha256, b.evidence_set_sha256, b.prediction_input_sha256,
        b.document_sha256, b.document_hash_version, b.slate_sha256,
        b.input_count, b.input_count, clock_timestamp());
    return new;
end;
$$;
revoke all on function bfo_research26.guard48_binding_after_card()
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
drop trigger if exists guard48_binding_after_card on bfo_research26.archive_cards;
create trigger guard48_binding_after_card after insert on bfo_research26.archive_cards
    for each row execute function bfo_research26.guard48_binding_after_card();

-- ---------------------------------------------------------------------------
-- 7) Split RPCs: intake owns input/evidence/seal; publisher reads only.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.record_research_input(
    p_job_id uuid, p_input_key text, p_source text, p_url text, p_kind text,
    p_sha256 text, p_bytes bigint, p_raw_text text, p_content_base64 text,
    p_source_id text, p_publisher text, p_prediction_input_sha256 text,
    p_attestation jsonb, p_metadata jsonb default '{}'::jsonb
) returns jsonb
language plpgsql security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_existing bfo_research26.prefreeze_inputs%rowtype;
    v_content bytea;
    v_id bigint;
    v_now timestamptz := clock_timestamp();
begin
    if p_input_key is null or length(p_input_key) = 0 then
        raise exception 'G48_INPUT_INVALID' using errcode = '22023';
    end if;
    if p_raw_text is null and p_content_base64 is null then
        raise exception 'G48_INPUT_CONTENT_REQUIRED' using errcode = '22023';
    end if;
    if p_raw_text is not null then
        v_content := convert_to(p_raw_text, 'UTF8');
        if p_content_base64 is not null and decode(p_content_base64, 'base64') is distinct from v_content then
            raise exception 'G48_INPUT_CONTENT_CONFLICT' using errcode = '22023';
        end if;
    else
        v_content := decode(p_content_base64, 'base64');
    end if;
    perform pg_advisory_xact_lock(hashtextextended(p_job_id::text || ':r48:' || p_input_key, 48));
    select * into v_existing from bfo_research26.prefreeze_inputs i
     where i.job_id = p_job_id and i.input_key = p_input_key;
    if found then
        if v_existing.source = p_source and v_existing.url = p_url
           and v_existing.kind = p_kind and v_existing.sha256 = p_sha256
           and v_existing.bytes = p_bytes and v_existing.raw_text is not distinct from p_raw_text
           and v_existing.content_bytes = v_content
           and v_existing.source_id = p_source_id and v_existing.publisher = p_publisher
           and v_existing.prediction_input_sha256 = p_prediction_input_sha256
           and v_existing.attestation = coalesce(p_attestation, '{}'::jsonb)
           and v_existing.metadata = coalesce(p_metadata, '{}'::jsonb) then
            return jsonb_build_object('id', v_existing.id, 'duplicate', true, 'sha256', v_existing.sha256);
        end if;
        raise exception 'DUPLICATE_CONFLICT' using errcode = '23505';
    end if;
    insert into bfo_research26.prefreeze_inputs(
        job_id, input_key, source, url, kind, sha256, bytes, raw_text, content_bytes,
        source_id, publisher, prediction_input_sha256, attestation, metadata, created_at)
    values (p_job_id, p_input_key, p_source, p_url, p_kind, p_sha256, p_bytes,
        p_raw_text, v_content, p_source_id, p_publisher, p_prediction_input_sha256,
        coalesce(p_attestation, '{}'::jsonb), coalesce(p_metadata, '{}'::jsonb), v_now)
    returning id into v_id;
    insert into bfo_research26.audit_events(job_id, event, at, actor, detail)
        values (p_job_id, 'PREFREEZE_INPUT_RECORDED', v_now, 'rpc',
                jsonb_build_object('input_key', p_input_key, 'sha256', p_sha256));
    return jsonb_build_object('id', v_id, 'duplicate', false, 'sha256', p_sha256);
end;
$$;
revoke all on function bfo_research26.record_research_input(uuid, text, text, text, text, text, bigint, text, text, text, text, text, jsonb, jsonb)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
grant execute on function bfo_research26.record_research_input(uuid, text, text, text, text, text, bigint, text, text, text, text, text, jsonb, jsonb)
    to bfo_research_intake;

create or replace function bfo_research26.seal_research_bundle(
    p_job_id uuid, p_bundle_text text, p_bundle_sha256 text,
    p_snapshots_sha256 text, p_input_keys_sha256 text,
    p_evidence_set_sha256 text, p_prediction_input_sha256 text, p_input_count integer
) returns jsonb
language plpgsql security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_existing bfo_research26.prefreeze_bundles%rowtype;
    v_now timestamptz := clock_timestamp();
begin
    perform pg_advisory_xact_lock(hashtextextended(p_job_id::text || ':r48bundle', 48));
    select * into v_existing from bfo_research26.prefreeze_bundles b where b.job_id = p_job_id;
    if found then
        if v_existing.bundle_sha256 = p_bundle_sha256
           and v_existing.snapshots_sha256 = p_snapshots_sha256
           and v_existing.input_keys_sha256 = p_input_keys_sha256
           and v_existing.evidence_set_sha256 = p_evidence_set_sha256
           and v_existing.prediction_input_sha256 = p_prediction_input_sha256
           and v_existing.input_count = p_input_count then
            return jsonb_build_object('job_id', p_job_id, 'duplicate', true, 'bundle_sha256', p_bundle_sha256);
        end if;
        raise exception 'DUPLICATE_CONFLICT' using errcode = '23505';
    end if;
    insert into bfo_research26.prefreeze_bundles(
        job_id, bundle_text, bundle_sha256, snapshots_sha256, input_keys_sha256,
        evidence_set_sha256, prediction_input_sha256, input_count, created_at)
    values (p_job_id, p_bundle_text, p_bundle_sha256, p_snapshots_sha256,
        p_input_keys_sha256, p_evidence_set_sha256, p_prediction_input_sha256,
        p_input_count, v_now);
    insert into bfo_research26.audit_events(job_id, event, at, actor, detail)
        values (p_job_id, 'PREFREEZE_BUNDLE_SEALED', v_now, 'rpc',
                jsonb_build_object('bundle_sha256', p_bundle_sha256,
                                   'prediction_input_sha256', p_prediction_input_sha256));
    return jsonb_build_object('job_id', p_job_id, 'duplicate', false, 'bundle_sha256', p_bundle_sha256);
end;
$$;
revoke all on function bfo_research26.seal_research_bundle(uuid, text, text, text, text, text, text, integer)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
grant execute on function bfo_research26.seal_research_bundle(uuid, text, text, text, text, text, text, integer)
    to bfo_research_intake;

create or replace function bfo_research26.get_research_bundle(p_job_id uuid)
returns jsonb
language sql stable security definer
set search_path = bfo_research26, pg_catalog
as $$
    select jsonb_build_object(
        'job_id', b.job_id,
        'bundle_text', b.bundle_text,
        'bundle_sha256', b.bundle_sha256,
        'snapshots_sha256', b.snapshots_sha256,
        'input_keys_sha256', b.input_keys_sha256,
        'evidence_set_sha256', b.evidence_set_sha256,
        'prediction_input_sha256', b.prediction_input_sha256,
        'document_hash_version', b.document_hash_version,
        'document_sha256', b.document_sha256,
        'document_canonical_text', b.document_canonical_text,
        'slate_sha256', b.slate_sha256,
        'engine_revision', b.engine_revision,
        'source_manifest_sha256', b.source_manifest_sha256,
        'input_count', b.input_count,
        'created_at', b.created_at,
        'inputs', coalesce((
            select jsonb_agg(jsonb_build_object(
                'id', i.id, 'job_id', i.job_id, 'input_key', i.input_key,
                'source', i.source, 'url', i.url, 'kind', i.kind,
                'sha256', i.sha256, 'bytes', i.bytes, 'raw_text', i.raw_text,
                'content_base64', case when i.raw_text is null then encode(i.content_bytes, 'base64') else null end,
                'source_id', i.source_id, 'publisher', i.publisher,
                'prediction_input_sha256', i.prediction_input_sha256,
                'attestation', i.attestation, 'metadata', i.metadata,
                'created_at', i.created_at
            ) order by i.input_key)
            from bfo_research26.prefreeze_inputs i where i.job_id = b.job_id
        ), '[]'::jsonb)
    )
    from bfo_research26.prefreeze_bundles b where b.job_id = p_job_id;
$$;
revoke all on function bfo_research26.get_research_bundle(uuid)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
grant execute on function bfo_research26.get_research_bundle(uuid)
    to bfo_research_intake, bfo_research_publisher;

create or replace function bfo_research26.get_research_binding(p_job_id uuid)
returns jsonb
language sql stable security definer
set search_path = bfo_research26, pg_catalog
as $$
    select to_jsonb(pb) from bfo_research26.publication_bindings pb where pb.job_id = p_job_id;
$$;
revoke all on function bfo_research26.get_research_binding(uuid)
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
grant execute on function bfo_research26.get_research_binding(uuid)
    to bfo_research_intake, bfo_research_publisher;

-- ---------------------------------------------------------------------------
-- 7b) Separate intake and publication claim windows, enforced in DB RPCs.
--     Intake may claim only strictly before freeze_at. Publication may claim
--     only at/after freeze_at and strictly before deadline_at. A publication
--     claim may supersede an intake claim made before freeze_at, while active
--     publication claims still serialize. Expired leases are reclaimable.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.claim_research_job(
    p_worker_id text,
    p_lease_seconds integer default 300
) returns jsonb
language plpgsql
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_now timestamptz := clock_timestamp();
    v_role text := lower(coalesce(current_setting('role', true), ''));
    v_is_admin boolean;
    v_is_intake boolean;
    v_is_publisher boolean;
    v_id uuid;
    v_job bfo_research26.jobs%rowtype;
    v_phase text;
begin
    if p_worker_id is null or length(trim(p_worker_id)) = 0 then
        raise exception 'INVALID_WORKER' using errcode = '22023';
    end if;
    if p_lease_seconds is null or p_lease_seconds < 1 then
        raise exception 'INVALID_LEASE' using errcode = '22023';
    end if;
    v_is_admin := v_role in ('', 'none', current_user::text);
    v_is_intake := v_role = 'bfo_research_intake';
    v_is_publisher := v_role in ('bfo_research_publisher', 'bfo_research_worker');
    if not (v_is_admin or v_is_intake or v_is_publisher) then
        raise exception 'G48_CLAIM_ROLE_FORBIDDEN' using errcode = '42501';
    end if;

    update bfo_research26.jobs
        set status = 'EXPIRED',
            last_error = 'DEADLINE_EXCEEDED',
            updated_at = v_now
        where status in ('QUEUED', 'CLAIMED') and v_now >= deadline_at;

    select id into v_id
        from bfo_research26.jobs
        where (
            (v_is_intake or v_is_admin)
            and v_now < freeze_at and v_now < deadline_at
            and (status = 'QUEUED' or (status = 'CLAIMED' and claim_expires_at <= v_now))
        ) or (
            (v_is_publisher or v_is_admin)
            and v_now >= freeze_at and v_now < deadline_at
            and (status = 'QUEUED' or (status = 'CLAIMED'
                 and (claim_expires_at <= v_now or claimed_at < freeze_at)))
        )
        order by created_at, id
        for update skip locked
        limit 1;
    if v_id is null then
        return null;
    end if;

    -- Revalidate wall clock after the row lock. A blocked claim can span
    -- freeze_at or deadline_at while waiting for the lock.
    v_now := clock_timestamp();
    update bfo_research26.jobs
        set status = 'EXPIRED', last_error = 'DEADLINE_EXCEEDED', updated_at = v_now
        where id = v_id and status in ('QUEUED', 'CLAIMED') and v_now >= deadline_at;
    select * into v_job from bfo_research26.jobs where id = v_id;
    if not found or v_job.status = 'EXPIRED' then
        return null;
    end if;
    if v_now < v_job.freeze_at then
        if not (v_is_intake or v_is_admin) then
            return null;
        end if;
        if not (v_job.status = 'QUEUED'
             or (v_job.status = 'CLAIMED' and v_job.claim_expires_at <= v_now)) then
            return null;
        end if;
        v_phase := 'intake';
    elsif v_now < v_job.deadline_at then
        if not (v_is_publisher or v_is_admin) then
            return null;
        end if;
        if not (v_job.status = 'QUEUED'
             or (v_job.status = 'CLAIMED'
                 and (v_job.claim_expires_at <= v_now or v_job.claimed_at < v_job.freeze_at))) then
            return null;
        end if;
        v_phase := 'publication';
    else
        return null;
    end if;

    update bfo_research26.jobs
        set status = 'CLAIMED',
            claimed_by = p_worker_id,
            claimed_at = v_now,
            claim_expires_at = v_now + make_interval(secs => p_lease_seconds::double precision),
            attempts = attempts + 1,
            updated_at = v_now
        where id = v_id
        returning * into v_job;
    insert into bfo_research26.audit_events(job_id, event, at, actor, detail)
        values (v_id, 'JOB_CLAIMED', v_now, p_worker_id,
                jsonb_build_object('attempt', v_job.attempts, 'phase', v_phase));
    return to_jsonb(v_job);
end;
$$;

create or replace function bfo_research26.claim_research_job_by_id(
    p_job_id uuid,
    p_worker_id text,
    p_lease_seconds integer default 300
) returns jsonb
language plpgsql
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_now timestamptz := clock_timestamp();
    v_role text := lower(coalesce(current_setting('role', true), ''));
    v_is_admin boolean;
    v_is_intake boolean;
    v_is_publisher boolean;
    v_job bfo_research26.jobs%rowtype;
    v_phase text;
begin
    if p_job_id is null then
        raise exception 'JOB_NOT_FOUND' using errcode = 'P0002';
    end if;
    if p_worker_id is null or length(trim(p_worker_id)) = 0 then
        raise exception 'INVALID_WORKER' using errcode = '22023';
    end if;
    if p_lease_seconds is null or p_lease_seconds < 1 then
        raise exception 'INVALID_LEASE' using errcode = '22023';
    end if;
    v_is_admin := v_role in ('', 'none', current_user::text);
    v_is_intake := v_role = 'bfo_research_intake';
    v_is_publisher := v_role in ('bfo_research_publisher', 'bfo_research_worker');
    if not (v_is_admin or v_is_intake or v_is_publisher) then
        raise exception 'G48_CLAIM_ROLE_FORBIDDEN' using errcode = '42501';
    end if;

    update bfo_research26.jobs
        set status = 'EXPIRED', last_error = 'DEADLINE_EXCEEDED', updated_at = v_now
        where id = p_job_id and status in ('QUEUED', 'CLAIMED') and v_now >= deadline_at;

    select * into v_job from bfo_research26.jobs where id = p_job_id for update;
    if not found then
        raise exception 'JOB_NOT_FOUND' using errcode = 'P0002';
    end if;
    -- Revalidate wall clock after the row lock. A blocked claim can span
    -- freeze_at or deadline_at while waiting for the lock.
    v_now := clock_timestamp();
    if v_now >= v_job.deadline_at then
        update bfo_research26.jobs
            set status = 'EXPIRED', last_error = 'DEADLINE_EXCEEDED', updated_at = v_now
            where id = p_job_id and status in ('QUEUED', 'CLAIMED');
        return null;
    end if;
    if v_now < v_job.freeze_at then
        if not (v_is_admin or v_is_intake) then
            return null;
        end if;
        if not (v_job.status = 'QUEUED'
             or (v_job.status = 'CLAIMED' and v_job.claim_expires_at <= v_now)) then
            return null;
        end if;
        v_phase := 'intake';
    elsif v_now < v_job.deadline_at then
        if not (v_is_admin or v_is_publisher) then
            return null;
        end if;
        if not (v_job.status = 'QUEUED'
             or (v_job.status = 'CLAIMED'
                 and (v_job.claim_expires_at <= v_now or v_job.claimed_at < v_job.freeze_at))) then
            return null;
        end if;
        v_phase := 'publication';
    else
        return null;
    end if;

    update bfo_research26.jobs
        set status = 'CLAIMED',
            claimed_by = p_worker_id,
            claimed_at = v_now,
            claim_expires_at = v_now + make_interval(secs => p_lease_seconds::double precision),
            attempts = attempts + 1,
            updated_at = v_now
        where id = p_job_id
        returning * into v_job;
    insert into bfo_research26.audit_events(job_id, event, at, actor, detail)
        values (p_job_id, 'JOB_CLAIMED', v_now, p_worker_id,
                jsonb_build_object('attempt', v_job.attempts, 'targeted', true, 'phase', v_phase));
    return to_jsonb(v_job);
end;
$$;

-- ---------------------------------------------------------------------------
-- 8) No scheduler or pg_net changes. Revoke broad role access and grant only
--    explicit split-role RPCs on the existing research schema objects.
-- ---------------------------------------------------------------------------
revoke all on schema bfo_research26
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
grant usage on schema bfo_research26
    to bfo_research_worker, bfo_research_enqueuer,
       bfo_research_intake, bfo_research_publisher;
revoke all on all tables in schema bfo_research26
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;
revoke all on all sequences in schema bfo_research26
    from public, anon, authenticated, service_role, bfo_research_worker,
         bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher;

do $$
declare
    rec record;
begin
    for rec in
        select pr.oid::regprocedure as sig, pr.proname
          from pg_proc pr join pg_namespace ns on ns.oid = pr.pronamespace
         where ns.nspname = 'bfo_research26'
    loop
        execute format(
            'revoke all on function %s from public, anon, authenticated, service_role, '
            'bfo_research_worker, bfo_research_enqueuer, bfo_research_intake, bfo_research_publisher',
            rec.sig);
        if rec.proname in (
            'record_research_input', 'seal_research_bundle', 'record_research_evidence',
            'get_research_bundle', 'get_research_binding', 'claim_research_job',
            'claim_research_job_by_id', 'block_research_job', 'get_research_evidence',
            'research_server_time', 'scheduler_selfcheck', 'staging_selfcheck'
        ) then
            execute format('grant execute on function %s to bfo_research_intake', rec.sig);
        end if;
        if rec.proname in (
            'claim_research_job', 'claim_research_job_by_id', 'archive_research_card',
            'block_research_job', 'get_research_binding', 'get_research_bundle',
            'get_research_evidence', 'get_research_receipt', 'record_research_supplement',
            'research_server_time', 'scheduler_selfcheck', 'staging_selfcheck'
        ) then
            execute format('grant execute on function %s to bfo_research_publisher, bfo_research_worker', rec.sig);
        end if;
        if rec.proname in ('enqueue_research_job', 'research_server_time') then
            execute format('grant execute on function %s to bfo_research_enqueuer', rec.sig);
        end if;
    end loop;
end $$;

-- End structural candidate. Scheduler and managed extension ACL changes are
-- deliberately excluded; no cron changes and no owner transfers are included.
