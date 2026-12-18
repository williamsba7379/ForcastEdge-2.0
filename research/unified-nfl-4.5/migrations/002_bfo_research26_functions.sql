-- ForecastEdge Unified NFL Research Integration 4.2
-- Migration 002: atomic deadline, duplicate protection, and authenticated
-- receipt RPCs for the restricted bfo_research26 archive.
--
-- Research only. NO BET. All functions are security definer with a fixed
-- search_path. Execute is granted only to service_role. Every database clock
-- check uses clock_timestamp() inside the sealing transaction.

-- ---------------------------------------------------------------------------
-- Enqueue: idempotent job creation with one job per season/week/slot.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.enqueue_research_job(
    p_idempotency_key text,
    p_season integer,
    p_week integer,
    p_slot text,
    p_freeze_at timestamptz,
    p_deadline_at timestamptz,
    p_earliest_kickoff_at timestamptz,
    p_spec jsonb
) returns jsonb
language plpgsql
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_existing bfo_research26.jobs%rowtype;
    v_job bfo_research26.jobs%rowtype;
    v_now timestamptz := clock_timestamp();
    v_spec_text text;
    v_spec_sha text;
    v_id uuid;
begin
    if p_idempotency_key is null or length(p_idempotency_key) not between 1 and 200 then
        raise exception 'INVALID_JOB' using errcode = '22023';
    end if;
    if p_slot is null or p_slot !~ '^[a-z0-9][a-z0-9._-]{2,80}$' then
        raise exception 'INVALID_JOB' using errcode = '22023';
    end if;
    if p_spec is null or jsonb_typeof(p_spec) <> 'object'
       or p_spec #>> '{research_only}' <> 'true' or p_spec ->> 'wager' <> 'NO BET' then
        raise exception 'INVALID_JOB' using errcode = '22023';
    end if;
    if p_season is null or p_week is null or p_freeze_at is null
       or p_deadline_at is null or p_earliest_kickoff_at is null then
        raise exception 'INVALID_DEADLINE' using errcode = '22023';
    end if;
    if not (p_freeze_at < p_deadline_at
            and p_deadline_at <= p_freeze_at + interval '30 minutes'
            and p_deadline_at <= p_earliest_kickoff_at) then
        raise exception 'INVALID_DEADLINE' using errcode = '22023';
    end if;
    if (p_spec ->> 'season') is not null and (p_spec ->> 'season')::integer <> p_season then
        raise exception 'INVALID_JOB' using errcode = '22023';
    end if;
    if (p_spec ->> 'week') is not null and (p_spec ->> 'week')::integer <> p_week then
        raise exception 'INVALID_JOB' using errcode = '22023';
    end if;

    perform pg_advisory_xact_lock(hashtextextended(p_idempotency_key, 42));
    v_spec_text := p_spec::text;
    v_spec_sha := encode(sha256(convert_to(v_spec_text, 'UTF8')), 'hex');

    select * into v_existing from bfo_research26.jobs where idempotency_key = p_idempotency_key;
    if found then
        if v_existing.season = p_season and v_existing.week = p_week
           and v_existing.slot = p_slot
           and v_existing.spec = p_spec
           and v_existing.freeze_at = p_freeze_at
           and v_existing.deadline_at = p_deadline_at
           and v_existing.earliest_kickoff_at = p_earliest_kickoff_at then
            return to_jsonb(v_existing) || jsonb_build_object('duplicate', true);
        end if;
        raise exception 'DUPLICATE_CONFLICT' using errcode = '23505';
    end if;
    select * into v_existing from bfo_research26.jobs
        where season = p_season and week = p_week and slot = p_slot;
    if found then
        raise exception 'DUPLICATE_CONFLICT' using errcode = '23505';
    end if;

    v_id := gen_random_uuid();
    insert into bfo_research26.jobs(
        id, idempotency_key, season, week, slot, status,
        freeze_at, deadline_at, earliest_kickoff_at, spec, spec_sha256,
        created_at, updated_at
    ) values (
        v_id, p_idempotency_key, p_season, p_week, p_slot, 'QUEUED',
        p_freeze_at, p_deadline_at, p_earliest_kickoff_at, p_spec, v_spec_sha,
        v_now, v_now
    );
    select * into v_job from bfo_research26.jobs where id = v_id;
    insert into bfo_research26.audit_events(job_id, event, at, actor, detail)
        values (v_id, 'JOB_ENQUEUED', v_now, 'rpc',
                jsonb_build_object('slot', p_slot, 'spec_sha256', v_spec_sha));
    return to_jsonb(v_job) || jsonb_build_object('duplicate', false);
end;
$$;

-- ---------------------------------------------------------------------------
-- Claim: atomic lease with SKIP LOCKED and database-clock expiry.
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
    v_id uuid;
    v_job bfo_research26.jobs%rowtype;
begin
    if p_worker_id is null or length(trim(p_worker_id)) = 0 then
        raise exception 'INVALID_WORKER' using errcode = '22023';
    end if;
    if p_lease_seconds is null or p_lease_seconds < 1 then
        raise exception 'INVALID_LEASE' using errcode = '22023';
    end if;

    update bfo_research26.jobs
        set status = 'EXPIRED',
            last_error = 'DEADLINE_EXCEEDED',
            updated_at = v_now
        where status in ('QUEUED', 'CLAIMED') and v_now >= deadline_at;

    select id into v_id
        from bfo_research26.jobs
        where v_now < deadline_at
          and (status = 'QUEUED' or (status = 'CLAIMED' and claim_expires_at <= v_now))
        order by created_at, id
        for update skip locked
        limit 1;
    if v_id is null then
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
                jsonb_build_object('attempt', v_job.attempts));
    return to_jsonb(v_job);
end;
$$;

-- ---------------------------------------------------------------------------
-- Evidence: idempotent job-scoped evidence manifest row.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.record_research_evidence(
    p_job_id uuid,
    p_evidence_key text,
    p_source text,
    p_url text,
    p_kind text,
    p_retrieved_at timestamptz,
    p_published_at timestamptz,
    p_sha256 text,
    p_bytes bigint,
    p_status text,
    p_pre_freeze boolean,
    p_raw_text text default null,
    p_metadata jsonb default '{}'::jsonb
) returns jsonb
language plpgsql
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_existing bfo_research26.evidence%rowtype;
    v_id bigint;
    v_now timestamptz := clock_timestamp();
begin
    if p_status not in ('VERIFIED', 'REJECTED_LATE', 'REJECTED_UNVERIFIED') then
        raise exception 'INVALID_EVIDENCE' using errcode = '22023';
    end if;
    if p_status = 'VERIFIED' and p_pre_freeze is not true then
        raise exception 'INVALID_EVIDENCE' using errcode = '22023';
    end if;
    if p_sha256 is null or p_sha256 !~ '^[0-9a-f]{64}$' or p_bytes is null or p_bytes < 0 then
        raise exception 'INVALID_EVIDENCE' using errcode = '22023';
    end if;
    if p_url is null or p_url !~ '^https://' then
        raise exception 'UNTRUSTED_EVIDENCE_URL' using errcode = '22023';
    end if;
    if p_kind not in ('OFFICIAL_TEAM_PAGE', 'NFLVERSE_FILE', 'WEATHER_ARCHIVE', 'MANIFEST', 'SOURCE_METADATA') then
        raise exception 'INVALID_EVIDENCE' using errcode = '22023';
    end if;
    if not exists (select 1 from bfo_research26.jobs where id = p_job_id) then
        raise exception 'JOB_NOT_FOUND' using errcode = 'P0002';
    end if;

    perform pg_advisory_xact_lock(hashtextextended(p_job_id::text || ':' || p_evidence_key, 42));
    select * into v_existing from bfo_research26.evidence
        where job_id = p_job_id and evidence_key = p_evidence_key;
    if found then
        if v_existing.sha256 = p_sha256 and v_existing.status = p_status
           and v_existing.bytes = p_bytes and v_existing.url = p_url
           and v_existing.pre_freeze = p_pre_freeze then
            return jsonb_build_object('id', v_existing.id, 'duplicate', true, 'sha256', v_existing.sha256);
        end if;
        raise exception 'DUPLICATE_CONFLICT' using errcode = '23505';
    end if;

    insert into bfo_research26.evidence(
        job_id, evidence_key, source, url, kind, retrieved_at, published_at,
        sha256, bytes, status, pre_freeze, raw_text, metadata, created_at
    ) values (
        p_job_id, p_evidence_key, p_source, p_url, p_kind, p_retrieved_at, p_published_at,
        p_sha256, p_bytes, p_status, p_pre_freeze, p_raw_text, coalesce(p_metadata, '{}'::jsonb), v_now
    ) returning id into v_id;
    insert into bfo_research26.audit_events(job_id, event, at, actor, detail)
        values (p_job_id, 'EVIDENCE_RECORDED', v_now, 'rpc',
                jsonb_build_object('evidence_key', p_evidence_key, 'status', p_status, 'sha256', p_sha256));
    return jsonb_build_object('id', v_id, 'duplicate', false, 'sha256', p_sha256);
end;
$$;

-- ---------------------------------------------------------------------------
-- Supplements: separate Injury 1.1 triage and hypothetical QB scenarios.
-- These never enter the calibrated engine card or Select 2.4 output.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.record_research_supplement(
    p_job_id uuid,
    p_kind text,
    p_payload jsonb
) returns jsonb
language plpgsql
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_existing bfo_research26.supplements%rowtype;
    v_text text;
    v_sha text;
    v_id bigint;
    v_now timestamptz := clock_timestamp();
begin
    if p_kind not in ('HYPOTHETICAL_QB_SCENARIO', 'INJURY_TRIAGE', 'ACQUISITION_NOTE') then
        raise exception 'INVALID_SUPPLEMENT' using errcode = '22023';
    end if;
    if p_payload is null then
        raise exception 'INVALID_SUPPLEMENT' using errcode = '22023';
    end if;
    if not exists (select 1 from bfo_research26.jobs where id = p_job_id) then
        raise exception 'JOB_NOT_FOUND' using errcode = 'P0002';
    end if;
    v_text := p_payload::text;
    v_sha := encode(sha256(convert_to(v_text, 'UTF8')), 'hex');
    perform pg_advisory_xact_lock(hashtextextended(p_job_id::text || ':' || p_kind || ':' || v_sha, 42));
    select * into v_existing from bfo_research26.supplements
        where job_id = p_job_id and kind = p_kind and sha256 = v_sha;
    if found then
        return jsonb_build_object('id', v_existing.id, 'duplicate', true, 'sha256', v_sha);
    end if;
    insert into bfo_research26.supplements(job_id, kind, payload_text, payload, sha256, created_at)
        values (p_job_id, p_kind, v_text, p_payload, v_sha, v_now) returning id into v_id;
    insert into bfo_research26.audit_events(job_id, event, at, actor, detail)
        values (p_job_id, 'SUPPLEMENT_RECORDED', v_now, 'rpc',
                jsonb_build_object('kind', p_kind, 'sha256', v_sha));
    return jsonb_build_object('id', v_id, 'duplicate', false, 'sha256', v_sha);
end;
$$;

-- ---------------------------------------------------------------------------
-- Archive card: atomically enforce deadline, duplicate protection, and
-- authenticated HMAC-SHA256 receipt.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.archive_research_card(
    p_job_id uuid,
    p_worker_id text,
    p_idempotency_key text,
    p_card_text text,
    p_card_sha256 text,
    p_freeze_at timestamptz,
    p_deadline_at timestamptz,
    p_key_id text
) returns jsonb
language plpgsql
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_job bfo_research26.jobs%rowtype;
    v_existing bfo_research26.archive_cards%rowtype;
    v_receipt bfo_research26.archive_receipts%rowtype;
    v_card jsonb;
    v_now timestamptz;
    v_now_text text;
    v_limit timestamptz;
    v_selected integer;
    v_blocked integer;
    v_total integer;
    v_receipt_id uuid;
    v_card_id uuid;
    v_sealed_text text;
    v_freeze_text text;
    v_deadline_text text;
    v_key text;
    v_msg text;
    v_sig text;
    v_receipt_json jsonb;
begin
    if p_card_text is null or p_card_sha256 is null
       or p_card_sha256 !~ '^[0-9a-f]{64}$'
       or p_card_sha256 <> encode(sha256(convert_to(p_card_text, 'UTF8')), 'hex') then
        raise exception 'CARD_HASH_MISMATCH' using errcode = '22023';
    end if;
    if p_key_id is null or p_key_id !~ '^[a-z0-9][a-z0-9._-]{1,63}$' then
        raise exception 'RECEIPT_KEY_ID_INVALID' using errcode = '22023';
    end if;
    begin
        v_card := p_card_text::jsonb;
    exception when others then
        raise exception 'CARD_INVALID' using errcode = '22023';
    end;
    if jsonb_typeof(v_card) <> 'object'
       or v_card ->> 'research_only' <> 'true'
       or v_card ->> 'wager' <> 'NO BET'
       or v_card ->> 'status' <> 'RESEARCH_ONLY' then
        raise exception 'CARD_INVALID' using errcode = '22023';
    end if;
    if v_card -> 'games' is null or jsonb_typeof(v_card -> 'games') <> 'array'
       or jsonb_array_length(v_card -> 'games') = 0 then
        raise exception 'CARD_INVALID' using errcode = '22023';
    end if;
    v_total := jsonb_array_length(v_card -> 'games');
    select
        count(*) filter (where g ->> 'selected_status' = 'RESEARCH_ONLY'),
        count(*) filter (where g ->> 'selected_status' = 'BLOCKED')
      into v_selected, v_blocked
      from jsonb_array_elements(v_card -> 'games') g;
    if (v_card ->> 'count') is null or (v_card ->> 'count')::integer <> v_total
       or (v_card ->> 'selected_count') is null or (v_card ->> 'selected_count')::integer <> v_selected
       or (v_card ->> 'blocked_count') is null or (v_card ->> 'blocked_count')::integer <> v_blocked
       or v_selected + v_blocked <> v_total then
        raise exception 'CARD_INVALID' using errcode = '22023';
    end if;

    -- Lock the job row first. This serializes concurrent archive attempts for
    -- the same job; the database clock is read only after the lock is held.
    select * into v_job from bfo_research26.jobs where id = p_job_id for update;
    if not found then
        raise exception 'JOB_NOT_FOUND' using errcode = 'P0002';
    end if;
    v_now := clock_timestamp();
    v_now_text := to_char(v_now at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"');

    if p_freeze_at is distinct from v_job.freeze_at
       or p_deadline_at is distinct from v_job.deadline_at then
        raise exception 'DEADLINE_MISMATCH' using errcode = '22023';
    end if;
    if v_card ->> 'slot' is not null and v_card ->> 'slot' <> v_job.slot then
        raise exception 'CARD_INVALID' using errcode = '22023';
    end if;
    if v_job.spec ? 'kickoffs' and jsonb_typeof(v_job.spec -> 'kickoffs') = 'array'
       and v_total <> jsonb_array_length(v_job.spec -> 'kickoffs') then
        raise exception 'CARD_INVALID' using errcode = '22023';
    end if;

    -- Duplicate check precedes deadline rejection so an identical retry can
    -- recover the original sealed receipt. A conflicting retry fails closed.
    select * into v_existing from bfo_research26.archive_cards
        where job_id = p_job_id
           or idempotency_key = p_idempotency_key
           or (season = v_job.season and week = v_job.week and slot = v_job.slot)
        limit 1;
    if found then
        if v_existing.job_id = p_job_id
           and v_existing.idempotency_key = p_idempotency_key
           and v_existing.card_sha256 = p_card_sha256
           and v_existing.slot = v_job.slot
           and v_existing.freeze_at = v_job.freeze_at
           and v_existing.deadline_at = v_job.deadline_at then
            select * into v_receipt from bfo_research26.archive_receipts where card_id = v_existing.id;
            if not found then
                raise exception 'RECEIPT_NOT_FOUND' using errcode = 'P0002';
            end if;
            return v_receipt.receipt_json || jsonb_build_object('duplicate', true);
        end if;
        raise exception 'DUPLICATE_CONFLICT' using errcode = '23505';
    end if;

    if v_job.status <> 'CLAIMED' or v_job.claimed_by is distinct from p_worker_id then
        raise exception 'JOB_NOT_CLAIMED' using errcode = '42501';
    end if;
    if v_now < v_job.freeze_at then
        raise exception 'TOO_EARLY' using errcode = 'P0001';
    end if;
    v_limit := least(
        v_job.deadline_at,
        v_job.earliest_kickoff_at,
        v_job.freeze_at + interval '30 minutes'
    );
    if v_now >= v_limit then
        raise exception 'DEADLINE_EXCEEDED' using errcode = 'P0001';
    end if;
    if v_job.claim_expires_at is null or v_now >= v_job.claim_expires_at then
        raise exception 'CLAIM_EXPIRED' using errcode = 'P0001';
    end if;

    -- 4.4 repair: resolve the receipt key from Vault when available, then from
    -- the restricted runtime_config fallback, then a custom database setting.
    v_key := bfo_research26.receipt_key_value();
    if v_key is null or length(v_key) < 32 then
        raise exception 'RECEIPT_KEY_MISSING' using errcode = '55000';
    end if;

    v_receipt_id := gen_random_uuid();
    v_card_id := gen_random_uuid();
    v_sealed_text := v_now_text;
    v_freeze_text := to_char(v_job.freeze_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    v_deadline_text := to_char(v_job.deadline_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    -- Canonical receipt message shared with archive_base.receipt_message:
    -- version, receipt_id, slot, idempotency_key, card_sha256, sealed_at,
    -- deadline_at, key_id, separated by LF.
    v_msg := concat_ws(E'\n',
        'bfo_research26.receipt.v1',
        v_receipt_id::text,
        v_job.slot,
        p_idempotency_key,
        p_card_sha256,
        v_sealed_text,
        v_deadline_text,
        p_key_id
    );
    -- 4.4 repair: use the schema-resolved pgcrypto wrapper. No hardcoded
    -- `extensions` schema dependency.
    v_sig := bfo_research26.hmac_sha256_hex(v_msg, v_key);

    insert into bfo_research26.archive_cards(
        id, job_id, season, week, slot, idempotency_key, card_text, card,
        card_sha256, freeze_at, deadline_at, sealed_at, key_id
    ) values (
        v_card_id, p_job_id, v_job.season, v_job.week, v_job.slot, p_idempotency_key,
        p_card_text, v_card, p_card_sha256, v_job.freeze_at, v_job.deadline_at,
        v_now, p_key_id
    );

    v_receipt_json := jsonb_build_object(
        'archive', 'bfo_research26',
        'receipt_id', v_receipt_id,
        'job_id', p_job_id,
        'season', v_job.season,
        'week', v_job.week,
        'slot', v_job.slot,
        'idempotency_key', p_idempotency_key,
        'card_sha256', p_card_sha256,
        'sealed_at', v_sealed_text,
        'freeze_at', v_freeze_text,
        'deadline_at', v_deadline_text,
        'key_id', p_key_id,
        'signature', v_sig,
        'algorithm', 'HMAC-SHA256',
        'research_only', true,
        'bet', 'NO BET',
        'verified', true
    );
    insert into bfo_research26.archive_receipts(
        receipt_id, card_id, job_id, slot, idempotency_key, card_sha256,
        receipt_json, signature, key_id, sealed_at, freeze_at, deadline_at, created_at
    ) values (
        v_receipt_id, v_card_id, p_job_id, v_job.slot, p_idempotency_key, p_card_sha256,
        v_receipt_json, v_sig, p_key_id, v_now, v_job.freeze_at, v_job.deadline_at, v_now
    );
    update bfo_research26.jobs
        set status = 'ARCHIVED', last_error = null, updated_at = v_now
        where id = p_job_id;
    insert into bfo_research26.audit_events(job_id, event, at, actor, detail)
        values (p_job_id, 'CARD_SEALED', v_now, p_worker_id,
                jsonb_build_object('receipt_id', v_receipt_id, 'card_sha256', p_card_sha256));
    return v_receipt_json;
end;
$$;

-- ---------------------------------------------------------------------------
-- Block job: fail closed without writing an archive card.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.block_research_job(
    p_job_id uuid,
    p_worker_id text,
    p_error text
) returns void
language plpgsql
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_job bfo_research26.jobs%rowtype;
    v_now timestamptz := clock_timestamp();
begin
    select * into v_job from bfo_research26.jobs where id = p_job_id for update;
    if not found then
        raise exception 'JOB_NOT_FOUND' using errcode = 'P0002';
    end if;
    if v_job.status = 'ARCHIVED' then
        return;
    end if;
    if v_job.claimed_by is not null and v_job.claimed_by is distinct from p_worker_id then
        raise exception 'JOB_NOT_CLAIMED' using errcode = '42501';
    end if;
    update bfo_research26.jobs
        set status = 'BLOCKED',
            last_error = left(coalesce(p_error, 'BLOCKED'), 1000),
            updated_at = v_now
        where id = p_job_id;
    insert into bfo_research26.audit_events(job_id, event, at, actor, detail)
        values (p_job_id, 'JOB_BLOCKED', v_now, p_worker_id,
                jsonb_build_object('error', left(coalesce(p_error, 'BLOCKED'), 1000)));
end;
$$;

-- ---------------------------------------------------------------------------
-- Server time: lets the worker read the same database clock used atomically
-- in the sealing transaction. Never accepts a caller-supplied time.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.research_server_time()
returns jsonb
language sql
stable
security definer
set search_path = bfo_research26, pg_catalog
as $$
    select jsonb_build_object(
        'now', to_char(clock_timestamp() at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
    );
$$;

-- ---------------------------------------------------------------------------
-- 4.4 repair: receipt key resolver (Vault, runtime_config, GUC fallback).
-- Security definer only. Never granted to API roles.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.receipt_key_value()
returns text
language plpgsql
stable
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_key text;
begin
    if to_regclass('vault.decrypted_secrets') is not null then
        begin
            execute 'select decrypted_secret from vault.decrypted_secrets where name = $1 limit 1'
                into v_key using 'bfo_research26_receipt_key';
        exception when others then
            v_key := null;
        end;
    end if;
    if v_key is null or length(v_key) < 32 then
        begin
            select value into v_key from bfo_research26.runtime_config where name = 'receipt_key';
        exception when others then
            v_key := null;
        end;
    end if;
    if v_key is null or length(v_key) < 32 then
        v_key := nullif(current_setting('app.bfo_research26_receipt_key', true), '');
    end if;
    if v_key is not null and length(v_key) < 32 then
        v_key := null;
    end if;
    return v_key;
end;
$$;

-- ---------------------------------------------------------------------------
-- Targeted claim for isolated staging checks. Production uses the queue order
-- claim_research_job. Same lease and deadline rules apply.
-- ---------------------------------------------------------------------------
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
    v_job bfo_research26.jobs%rowtype;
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

    update bfo_research26.jobs
        set status = 'EXPIRED', last_error = 'DEADLINE_EXCEEDED', updated_at = v_now
        where id = p_job_id and status in ('QUEUED', 'CLAIMED') and v_now >= deadline_at;

    select * into v_job from bfo_research26.jobs where id = p_job_id for update;
    if not found then
        raise exception 'JOB_NOT_FOUND' using errcode = 'P0002';
    end if;
    if v_job.status = 'QUEUED'
       or (v_job.status = 'CLAIMED' and v_job.claim_expires_at <= v_now) then
        if v_now >= v_job.deadline_at then
            return null;
        end if;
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
                jsonb_build_object('attempt', v_job.attempts, 'targeted', true));
    return to_jsonb(v_job);
end;
$$;

-- ---------------------------------------------------------------------------
-- Receipt lookup for staging verification (service_role only, no direct table).
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.get_research_receipt(p_job_id uuid)
returns jsonb
language sql
stable
security definer
set search_path = bfo_research26, pg_catalog
as $$
    select receipt_json from bfo_research26.archive_receipts where job_id = p_job_id;
$$;

-- ---------------------------------------------------------------------------
-- Read-only staging self-check: schema, RLS, grants, key availability, clock.
-- Never returns a key or any secret value.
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
        'service_role_select', has_table_privilege('service_role', c.oid, 'SELECT')
    )), '{}'::jsonb)
    into v_tables
    from pg_class c
    join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'bfo_research26' and c.relkind = 'r';

    select coalesce(jsonb_object_agg(p.proname, jsonb_build_object(
        'anon_execute', has_function_privilege('anon', p.oid, 'EXECUTE'),
        'authenticated_execute', has_function_privilege('authenticated', p.oid, 'EXECUTE'),
        'service_role_execute', has_function_privilege('service_role', p.oid, 'EXECUTE')
    )), '{}'::jsonb)
    into v_functions
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'bfo_research26'
      and p.proname in (
          'enqueue_research_job', 'claim_research_job', 'claim_research_job_by_id',
          'record_research_evidence', 'record_research_supplement',
          'archive_research_card', 'block_research_job', 'research_server_time',
          'get_research_receipt', 'staging_selfcheck'
      );

    return jsonb_build_object(
        'schema', 'bfo_research26',
        'migration_version', '4.4',
        'tables', v_tables,
        'functions', v_functions,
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

revoke all on function bfo_research26.hmac_sha256_hex(text, text) from public, anon, authenticated, service_role;
revoke all on function bfo_research26.receipt_key_value() from public, anon, authenticated, service_role;
revoke all on function bfo_research26.enqueue_research_job(text, integer, integer, text, timestamptz, timestamptz, timestamptz, jsonb) from public, anon, authenticated;
revoke all on function bfo_research26.claim_research_job(text, integer) from public, anon, authenticated;
revoke all on function bfo_research26.record_research_evidence(uuid, text, text, text, text, timestamptz, timestamptz, text, bigint, text, boolean, text, jsonb) from public, anon, authenticated;
revoke all on function bfo_research26.record_research_supplement(uuid, text, jsonb) from public, anon, authenticated;
revoke all on function bfo_research26.archive_research_card(uuid, text, text, text, text, timestamptz, timestamptz, text) from public, anon, authenticated;
revoke all on function bfo_research26.block_research_job(uuid, text, text) from public, anon, authenticated;
revoke all on function bfo_research26.research_server_time() from public, anon, authenticated;
revoke all on function bfo_research26.forbid_mutation() from public, anon, authenticated;

grant execute on function bfo_research26.enqueue_research_job(text, integer, integer, text, timestamptz, timestamptz, timestamptz, jsonb) to service_role;
grant execute on function bfo_research26.claim_research_job(text, integer) to service_role;
grant execute on function bfo_research26.record_research_evidence(uuid, text, text, text, text, timestamptz, timestamptz, text, bigint, text, boolean, text, jsonb) to service_role;
grant execute on function bfo_research26.record_research_supplement(uuid, text, jsonb) to service_role;
grant execute on function bfo_research26.archive_research_card(uuid, text, text, text, text, timestamptz, timestamptz, text) to service_role;
grant execute on function bfo_research26.block_research_job(uuid, text, text) to service_role;
grant execute on function bfo_research26.research_server_time() to service_role;
revoke all on function bfo_research26.claim_research_job_by_id(uuid, text, integer) from public, anon, authenticated;
revoke all on function bfo_research26.get_research_receipt(uuid) from public, anon, authenticated;
revoke all on function bfo_research26.staging_selfcheck() from public, anon, authenticated;
grant execute on function bfo_research26.claim_research_job_by_id(uuid, text, integer) to service_role;
grant execute on function bfo_research26.get_research_receipt(uuid) to service_role;
grant execute on function bfo_research26.staging_selfcheck() to service_role;
