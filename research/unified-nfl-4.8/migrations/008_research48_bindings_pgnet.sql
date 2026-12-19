-- ForecastEdge Unified NFL Research 4.8
-- Migration 008: verifiable source attestations, immutable pre-freeze inputs,
-- card/publication binding, and pg_net permission isolation.
--
-- Additive only. Does not modify migrations 001-007, historical rows, or
-- existing archive columns. Research only. NO BET. Staging archive only.
--
-- Adds:
--   * research48_attestation_keys  - locked verifier keys (no API grants).
--   * prefreeze_inputs             - immutable raw/binary content + signed
--                                    attestation + complete input digest.
--   * prefreeze_bundles            - sealed full pre-freeze input bundle.
--   * publication_bindings         - card -> evidence/input hash binding row.
--   * guard48_* triggers           - DB verifies content, attestation,
--                                    coverage, card binding and publication.
--   * worker-only RPCs             - record_research_input,
--                                    seal_research_bundle, get_research_bundle,
--                                    get_research_binding.
--   * scheduler48_pgnet_post()     - no-argument SECURITY DEFINER wrapper with
--                                    pinned URL/headers for pg_cron, plus
--                                    revocation of broad pg_net grants.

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
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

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
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

create table if not exists bfo_research26.prefreeze_bundles (
    job_id uuid primary key references bfo_research26.jobs(id),
    bundle_text text not null,
    bundle_sha256 text not null check (bundle_sha256 ~ '^[0-9a-f]{64}$'),
    snapshots_sha256 text not null check (snapshots_sha256 ~ '^[0-9a-f]{64}$'),
    input_keys_sha256 text not null check (input_keys_sha256 ~ '^[0-9a-f]{64}$'),
    evidence_set_sha256 text not null check (evidence_set_sha256 ~ '^[0-9a-f]{64}$'),
    prediction_input_sha256 text not null check (prediction_input_sha256 ~ '^[0-9a-f]{64}$'),
    input_count integer not null check (input_count > 0),
    created_at timestamptz not null default clock_timestamp()
);
alter table bfo_research26.prefreeze_bundles enable row level security;
revoke all on table bfo_research26.prefreeze_bundles
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

create table if not exists bfo_research26.publication_bindings (
    card_id uuid primary key references bfo_research26.archive_cards(id),
    job_id uuid not null unique references bfo_research26.jobs(id),
    card_sha256 text not null check (card_sha256 ~ '^[0-9a-f]{64}$'),
    bundle_sha256 text not null check (bundle_sha256 ~ '^[0-9a-f]{64}$'),
    input_keys_sha256 text not null check (input_keys_sha256 ~ '^[0-9a-f]{64}$'),
    evidence_set_sha256 text not null check (evidence_set_sha256 ~ '^[0-9a-f]{64}$'),
    prediction_input_sha256 text not null check (prediction_input_sha256 ~ '^[0-9a-f]{64}$'),
    input_count integer not null check (input_count > 0),
    attestation_count integer not null check (attestation_count > 0),
    created_at timestamptz not null default clock_timestamp()
);
alter table bfo_research26.publication_bindings enable row level security;
revoke all on table bfo_research26.publication_bindings
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

create or replace function bfo_research26.guard48_forbid_mutation() returns trigger
language plpgsql set search_path = pg_catalog, bfo_research26 as $$
begin
    raise exception 'BFO_RESEARCH26_APPEND_ONLY' using errcode = '22023';
end;
$$;
revoke all on function bfo_research26.guard48_forbid_mutation()
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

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
-- 2) Server-side attestation verification. The caller cannot forge the flags
--    or signature: the DB recomputes the exact message and HMAC with a key
--    held only in research48_attestation_keys, and checks URL + publisher
--    against the locked source manifest.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.guard48_expected_message(
    p_job_id uuid, p_input_key text, p_kind text, p_url text, p_sha256 text,
    p_bytes bigint, p_source_id text, p_publisher text,
    p_prediction_input_sha256 text
) returns text
language sql immutable
set search_path = pg_catalog
as $$
    select concat_ws('|', 'bfo_research48.attestation.v1', p_job_id::text,
        p_input_key, p_kind, p_url, p_sha256, p_bytes::text, p_source_id,
        p_publisher, p_prediction_input_sha256);
$$;
revoke all on function bfo_research26.guard48_expected_message(uuid, text, text, text, text, bigint, text, text, text)
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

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
begin
    if p_attestation is null or jsonb_typeof(p_attestation) is distinct from 'object' then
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
    v_expected := bfo_research26.guard48_expected_message(
        p_job_id, p_input_key, p_kind, p_url, p_sha256, p_bytes,
        p_source_id, p_publisher, p_prediction_input_sha256);
    if p_attestation ->> 'version' is distinct from 'bfo_research48.attestation.v1'
       or p_attestation ->> 'message' is distinct from v_expected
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
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

-- ---------------------------------------------------------------------------
-- 3) Pre-freeze input trigger: recompute content digest in the DB, reject
--    post-freeze writes, forged binary flags, wrong URL/publisher or
--    invalid attestations. Week 15 staging stays segregated.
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
    if new.prediction_input_sha256 !~ '^[0-9a-f]{64}$' then
        raise exception 'G48_INPUT_BINDING_INVALID' using errcode = '22023';
    end if;
    if not bfo_research26.guard48_attest_ok(
        new.job_id, new.input_key, new.kind, new.url, new.sha256, new.bytes,
        new.source_id, new.publisher, new.prediction_input_sha256, new.attestation) then
        raise exception 'G48_ATTESTATION_INVALID' using errcode = '22023';
    end if;
    return new;
end;
$$;
revoke all on function bfo_research26.guard48_prefreeze_input()
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
drop trigger if exists guard48_prefreeze_input on bfo_research26.prefreeze_inputs;
create trigger guard48_prefreeze_input before insert on bfo_research26.prefreeze_inputs
    for each row execute function bfo_research26.guard48_prefreeze_input();

-- ---------------------------------------------------------------------------
-- 4) Bundle trigger: verify bundle hash, complete coverage of persisted
--    inputs, and recomputed input/hash bindings.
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
    select count(*) into v_count from bfo_research26.prefreeze_inputs i where i.job_id = new.job_id;
    if v_count < 1 or v_count <> new.input_count then
        raise exception 'G48_BUNDLE_COVERAGE_MISMATCH' using errcode = '22023';
    end if;
    select encode(sha256(convert_to(string_agg(i.input_key, E'\n' order by i.input_key), 'UTF8')), 'hex')
      into v_keys from bfo_research26.prefreeze_inputs i where i.job_id = new.job_id;
    select encode(sha256(convert_to(string_agg(
               i.input_key || '|' || i.sha256 || '|' || i.bytes::text || '|' || i.source_id,
               E'\n' order by i.input_key), 'UTF8')), 'hex')
      into v_set from bfo_research26.prefreeze_inputs i where i.job_id = new.job_id;
    v_pred := encode(sha256(convert_to(new.snapshots_sha256 || '|' || v_keys || '|' || v_set, 'UTF8')), 'hex');
    if new.input_keys_sha256 is distinct from v_keys
       or new.evidence_set_sha256 is distinct from v_set
       or new.prediction_input_sha256 is distinct from v_pred then
        raise exception 'G48_BUNDLE_BINDING_MISMATCH' using errcode = '22023';
    end if;
    if bundle -> 'research48' is null
       or bundle #>> '{research48,snapshots_sha256}' is distinct from new.snapshots_sha256
       or bundle #>> '{research48,input_keys_sha256}' is distinct from v_keys
       or bundle #>> '{research48,evidence_set_sha256}' is distinct from v_set
       or bundle #>> '{research48,prediction_input_sha256}' is distinct from v_pred
       or jsonb_typeof(bundle -> 'research48' -> 'inputs') is distinct from 'array'
       or jsonb_array_length(bundle -> 'research48' -> 'inputs') <> v_count then
        raise exception 'G48_BUNDLE_BINDING_MISMATCH' using errcode = '22023';
    end if;
    if exists (
        select 1 from jsonb_array_elements(bundle -> 'research48' -> 'inputs') x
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
        where i.job_id = new.job_id and i.prediction_input_sha256 is distinct from v_pred
    ) then
        raise exception 'G48_INPUT_BINDING_INVALID' using errcode = '22023';
    end if;
    return new;
end;
$$;
revoke all on function bfo_research26.guard48_bundle()
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
drop trigger if exists guard48_bundle on bfo_research26.prefreeze_bundles;
create trigger guard48_bundle before insert on bfo_research26.prefreeze_bundles
    for each row execute function bfo_research26.guard48_bundle();

-- ---------------------------------------------------------------------------
-- 5) Evidence trigger: every prospective verified evidence row must match
--    one stored immutable input and its valid signed attestation. Forged
--    flags in caller metadata cannot substitute for the stored content.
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
       or (new.metadata -> 'attestation' ->> 'signature') is distinct from (inp.attestation ->> 'signature') then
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
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
drop trigger if exists guard48_evidence on bfo_research26.evidence;
create trigger guard48_evidence before insert on bfo_research26.evidence
    for each row execute function bfo_research26.guard48_evidence();

-- ---------------------------------------------------------------------------
-- 6) Card trigger: complete evidence coverage and cryptographic binding.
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
       or ev ->> 'bundle_sha256' is distinct from b.bundle_sha256
       or ev ->> 'input_keys_sha256' is distinct from b.input_keys_sha256
       or ev ->> 'evidence_set_sha256' is distinct from b.evidence_set_sha256
       or ev ->> 'prediction_input_sha256' is distinct from b.prediction_input_sha256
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
    return new;
end;
$$;
revoke all on function bfo_research26.guard48_card()
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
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
        evidence_set_sha256, prediction_input_sha256, input_count,
        attestation_count, created_at)
    values (new.id, new.job_id, new.card_sha256, b.bundle_sha256,
        b.input_keys_sha256, b.evidence_set_sha256, b.prediction_input_sha256,
        b.input_count, b.input_count, clock_timestamp());
    return new;
end;
$$;
revoke all on function bfo_research26.guard48_binding_after_card()
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
drop trigger if exists guard48_binding_after_card on bfo_research26.archive_cards;
create trigger guard48_binding_after_card after insert on bfo_research26.archive_cards
    for each row execute function bfo_research26.guard48_binding_after_card();

-- ---------------------------------------------------------------------------
-- 7) Worker-only RPCs for immutable inputs, bundle and binding reads.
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
           and v_existing.attestation = coalesce(p_attestation, '{}'::jsonb) then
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
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
grant execute on function bfo_research26.record_research_input(uuid, text, text, text, text, text, bigint, text, text, text, text, text, jsonb, jsonb)
    to bfo_research_worker;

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
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
grant execute on function bfo_research26.seal_research_bundle(uuid, text, text, text, text, text, text, integer)
    to bfo_research_worker;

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
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
grant execute on function bfo_research26.get_research_bundle(uuid) to bfo_research_worker;

create or replace function bfo_research26.get_research_binding(p_job_id uuid)
returns jsonb
language sql stable security definer
set search_path = bfo_research26, pg_catalog
as $$
    select to_jsonb(pb) from bfo_research26.publication_bindings pb where pb.job_id = p_job_id;
$$;
revoke all on function bfo_research26.get_research_binding(uuid)
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
grant execute on function bfo_research26.get_research_binding(uuid) to bfo_research_worker;

-- ---------------------------------------------------------------------------
-- 8) pg_net permission isolation and restricted scheduler wrapper.
--    Revoke schema/table/function access from broad and research API roles.
--    The scheduler calls a no-argument SECURITY DEFINER wrapper that reads a
--    pinned URL/HMAC and builds its own body/headers; callers cannot pass a URL
--    or headers. If the pg_net extension is owned by another role such as
--    supabase_admin, this migration fails closed and names the owner; the
--    administrator must run tools/pgnet_lockdown_admin.sql as that owner.
-- ---------------------------------------------------------------------------
do $pgnet_lock$
declare
    v_owner text;
begin
    if exists (select 1 from pg_namespace where nspname = 'net') then
        begin
            execute 'revoke all on schema net from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer, authenticator';
            execute 'revoke all on all tables in schema net from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer, authenticator';
            execute 'revoke all on all sequences in schema net from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer, authenticator';
            execute 'revoke all on all functions in schema net from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer, authenticator';
            execute 'alter default privileges in schema net revoke all on tables from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer, authenticator';
            execute 'alter default privileges in schema net revoke all on functions from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer, authenticator';
        exception when insufficient_privilege then
            select pg_get_userbyid(e.extowner) into v_owner
              from pg_extension e where e.extname = 'pg_net';
            raise warning 'BFO_RESEARCH48_PGNET_OWNER_REQUIRED: current role % cannot revoke pg_net schema/table/sequence/function grants owned by %. Broad grants to anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer and authenticator remain. The administrator must run tools/pgnet_lockdown_admin.sql as % or as a superuser. The scheduler wrapper fails closed until then.', current_user, coalesce(v_owner, 'the pg_net extension owner'), coalesce(v_owner, 'the extension owner');
        end;
    end if;
end $pgnet_lock$;

create or replace function bfo_research26.scheduler48_pgnet_post()
returns jsonb
language plpgsql volatile security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_url text;
    v_hmac text;
    v_body jsonb;
    v_signature text;
    v_request_id bigint;
begin
    if exists (
        select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'net'
          and (has_function_privilege('anon', p.oid, 'EXECUTE')
               or has_function_privilege('authenticated', p.oid, 'EXECUTE')
               or has_function_privilege('service_role', p.oid, 'EXECUTE')
               or has_function_privilege('bfo_research_worker', p.oid, 'EXECUTE')
               or has_function_privilege('bfo_research_enqueuer', p.oid, 'EXECUTE')
               or has_function_privilege('authenticator', p.oid, 'EXECUTE'))
    ) then
        raise exception 'BFO_RESEARCH48_PGNET_OWNER_REQUIRED: pg_net grants are still open; administrator must run tools/pgnet_lockdown_admin.sql as the pg_net owner or a superuser' using errcode = '42501';
    end if;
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
            'User-Agent', 'ForecastEdge-Research48-pg-cron'
        ),
        30000
    );
    return jsonb_build_object(
        'requested', true, 'request_id', v_request_id,
        'research_only', true, 'wager', 'NO BET'
    );
end;
$$;
revoke all on function bfo_research26.scheduler48_pgnet_post()
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

do $pgnet_owner$
declare
    v_owner text;
begin
    if exists (select 1 from pg_extension where extname = 'pg_net') then
        select pg_get_userbyid(e.extowner) into v_owner
          from pg_extension e where e.extname = 'pg_net';
        if v_owner is not null and v_owner <> current_user then
            begin
                execute format('alter function bfo_research26.scheduler48_pgnet_post() owner to %I', v_owner);
                execute format('grant execute on function bfo_research26.scheduler48_pgnet_post() to %I', current_user);
            exception when insufficient_privilege then
                raise warning 'BFO_RESEARCH48_PGNET_OWNER_REQUIRED: current role % cannot transfer wrapper ownership to pg_net owner %. Administrator must run tools/pgnet_lockdown_admin.sql or: alter function bfo_research26.scheduler48_pgnet_post() owner to %I; grant execute on function bfo_research26.scheduler48_pgnet_post() to %I;', current_user, v_owner, v_owner, current_user;
            end;
        end if;
    end if;
end $pgnet_owner$;

do $cron48$
declare
    v_job bigint;
begin
    if exists (
        select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'cron' and p.proname = 'schedule'
    ) and to_regclass('cron.job') is not null then
        select jobid into v_job from cron.job where jobname = 'bfo_research26-worker-tick';
        if v_job is not null then
            perform cron.unschedule(v_job);
        end if;
        perform cron.schedule(
            'bfo_research26-worker-tick', '*/5 * * * *',
            'select bfo_research26.scheduler48_pgnet_post()'
        );
    end if;
end $cron48$;
