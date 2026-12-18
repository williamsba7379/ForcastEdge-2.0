-- ForecastEdge Unified NFL Research 4.7
-- Migration 007: independent source authenticity and pre-freeze evidence gate.
--
-- Additive only. Does not modify migrations 001-006, existing rows, existing
-- columns, or existing grants. Research only. NO BET. Staging archive only.
--
-- Adds:
--   * bfo_research26.source_manifest  - locked approved source / URL manifest.
--   * guard47_source_ok(...)          - publisher, host, URL prefix, pinned
--                                       digest, signature and binary byte check.
--   * guard47_evidence trigger        - rejects unauthenticated or post-freeze
--                                       prospective evidence. Historical rows
--                                       and the Week 15 staging envelope stay
--                                       unchanged (separate cutoff rule).
--   * guard47_card trigger            - cards may use only pre-freeze verified
--                                       authenticated evidence.
--   * get_research_evidence(uuid)     - worker-only read of a job's evidence.

-- ---------------------------------------------------------------------------
-- 1) Approved source manifest. No API role can read or write this table.
-- ---------------------------------------------------------------------------
create table if not exists bfo_research26.source_manifest (
    source_id text primary key check (length(source_id) between 1 and 200),
    host text not null check (host = lower(host) and host not like '%/%'),
    url_prefix text not null check (url_prefix ~ '^https://'),
    publisher text not null,
    pinned_sha256 text check (pinned_sha256 is null or pinned_sha256 ~ '^[0-9a-f]{64}$'),
    pinned_bytes bigint check (pinned_bytes is null or pinned_bytes > 0),
    signature_required boolean not null default false,
    active boolean not null default true,
    created_at timestamptz not null default clock_timestamp()
);

alter table bfo_research26.source_manifest enable row level security;
revoke all on table bfo_research26.source_manifest
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

insert into bfo_research26.source_manifest(source_id, host, url_prefix, publisher)
values
    ('nflverse-data-release', 'github.com',
     'https://github.com/nflverse/nflverse-data/releases/download/', 'nflverse-data'),
    ('open-meteo-previous-runs', 'previous-runs-api.open-meteo.com',
     'https://previous-runs-api.open-meteo.com/v1/forecast', 'Open-Meteo'),
    ('official-team:houstontexans.com', 'houstontexans.com', 'https://houstontexans.com/news/', 'official NFL team site'),
    ('official-team:jaguars.com', 'jaguars.com', 'https://jaguars.com/news/', 'official NFL team site'),
    ('official-team:www.49ers.com', 'www.49ers.com', 'https://www.49ers.com/news/', 'official NFL team site'),
    ('official-team:www.atlantafalcons.com', 'www.atlantafalcons.com', 'https://www.atlantafalcons.com/news/', 'official NFL team site'),
    ('official-team:www.azcardinals.com', 'www.azcardinals.com', 'https://www.azcardinals.com/news/', 'official NFL team site'),
    ('official-team:www.baltimoreravens.com', 'www.baltimoreravens.com', 'https://www.baltimoreravens.com/news/', 'official NFL team site'),
    ('official-team:www.bengals.com', 'www.bengals.com', 'https://www.bengals.com/news/', 'official NFL team site'),
    ('official-team:www.buccaneers.com', 'www.buccaneers.com', 'https://www.buccaneers.com/news/', 'official NFL team site'),
    ('official-team:www.buffalobills.com', 'www.buffalobills.com', 'https://www.buffalobills.com/news/', 'official NFL team site'),
    ('official-team:www.chargers.com', 'www.chargers.com', 'https://www.chargers.com/news/', 'official NFL team site'),
    ('official-team:www.chicagobears.com', 'www.chicagobears.com', 'https://www.chicagobears.com/news/', 'official NFL team site'),
    ('official-team:www.chiefs.com', 'www.chiefs.com', 'https://www.chiefs.com/news/', 'official NFL team site'),
    ('official-team:www.clevelandbrowns.com', 'www.clevelandbrowns.com', 'https://www.clevelandbrowns.com/news/', 'official NFL team site'),
    ('official-team:www.colts.com', 'www.colts.com', 'https://www.colts.com/news/', 'official NFL team site'),
    ('official-team:www.commanders.com', 'www.commanders.com', 'https://www.commanders.com/news/', 'official NFL team site'),
    ('official-team:www.dallascowboys.com', 'www.dallascowboys.com', 'https://www.dallascowboys.com/news/', 'official NFL team site'),
    ('official-team:www.denverbroncos.com', 'www.denverbroncos.com', 'https://www.denverbroncos.com/news/', 'official NFL team site'),
    ('official-team:www.detroitlions.com', 'www.detroitlions.com', 'https://www.detroitlions.com/news/', 'official NFL team site'),
    ('official-team:www.giants.com', 'www.giants.com', 'https://www.giants.com/news/', 'official NFL team site'),
    ('official-team:www.houstontexans.com', 'www.houstontexans.com', 'https://www.houstontexans.com/news/', 'official NFL team site'),
    ('official-team:www.jaguars.com', 'www.jaguars.com', 'https://www.jaguars.com/news/', 'official NFL team site'),
    ('official-team:www.miamidolphins.com', 'www.miamidolphins.com', 'https://www.miamidolphins.com/news/', 'official NFL team site'),
    ('official-team:www.neworleanssaints.com', 'www.neworleanssaints.com', 'https://www.neworleanssaints.com/news/', 'official NFL team site'),
    ('official-team:www.newyorkjets.com', 'www.newyorkjets.com', 'https://www.newyorkjets.com/news/', 'official NFL team site'),
    ('official-team:www.packers.com', 'www.packers.com', 'https://www.packers.com/news/', 'official NFL team site'),
    ('official-team:www.panthers.com', 'www.panthers.com', 'https://www.panthers.com/news/', 'official NFL team site'),
    ('official-team:www.patriots.com', 'www.patriots.com', 'https://www.patriots.com/news/', 'official NFL team site'),
    ('official-team:www.philadelphiaeagles.com', 'www.philadelphiaeagles.com', 'https://www.philadelphiaeagles.com/news/', 'official NFL team site'),
    ('official-team:www.raiders.com', 'www.raiders.com', 'https://www.raiders.com/news/', 'official NFL team site'),
    ('official-team:www.seahawks.com', 'www.seahawks.com', 'https://www.seahawks.com/news/', 'official NFL team site'),
    ('official-team:www.steelers.com', 'www.steelers.com', 'https://www.steelers.com/news/', 'official NFL team site'),
    ('official-team:www.tennesseetitans.com', 'www.tennesseetitans.com', 'https://www.tennesseetitans.com/news/', 'official NFL team site'),
    ('official-team:www.therams.com', 'www.therams.com', 'https://www.therams.com/news/', 'official NFL team site'),
    ('official-team:www.vikings.com', 'www.vikings.com', 'https://www.vikings.com/news/', 'official NFL team site')
on conflict (source_id) do nothing;

-- ---------------------------------------------------------------------------
-- 2) Source authenticity helper. Returns true only when the URL host and path
--    match an active manifest row, the declared publisher matches, the digest
--    and byte length match, and any pinned digest / signature is satisfied.
--    Binary evidence (raw_text is null) must carry verified source_auth byte
--    metadata from the independent byte check.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.guard47_source_ok(
    p_url text,
    p_sha256 text,
    p_bytes bigint,
    p_raw_text text,
    p_metadata jsonb
) returns boolean
language plpgsql
stable
security definer
set search_path = bfo_research26, pg_catalog
as $$
declare
    v_authority text;
    v_host text;
    v_manifest bfo_research26.source_manifest%rowtype;
    v_auth jsonb;
begin
    if p_url is null or p_url !~ '^https://' or position('@' in split_part(split_part(p_url, '://', 2), '/', 1)) > 0 then
        return false;
    end if;
    v_authority := lower(split_part(split_part(p_url, '://', 2), '/', 1));
    v_host := regexp_replace(v_authority, ':[0-9]+$', '');
    select * into v_manifest
      from bfo_research26.source_manifest m
     where m.active is true
       and m.host = v_host
       and left(p_url, length(m.url_prefix)) = m.url_prefix
     order by length(m.url_prefix) desc
     limit 1;
    if not found then
        return false;
    end if;
    v_auth := p_metadata -> 'source_auth';
    if jsonb_typeof(v_auth) is distinct from 'object'
       or v_auth ->> 'verified' is distinct from 'true'
       or v_auth ->> 'source_id' is distinct from v_manifest.source_id
       or v_auth ->> 'host' is distinct from v_manifest.host
       or v_auth ->> 'publisher' is distinct from v_manifest.publisher
       or v_auth ->> 'digest' is distinct from p_sha256
       or v_auth ->> 'bytes' is distinct from p_bytes::text then
        return false;
    end if;
    if v_manifest.pinned_sha256 is not null and p_sha256 is distinct from v_manifest.pinned_sha256 then
        return false;
    end if;
    if v_manifest.pinned_bytes is not null and p_bytes is distinct from v_manifest.pinned_bytes then
        return false;
    end if;
    if v_manifest.signature_required is true and coalesce(v_auth ->> 'signature_verified', 'false') <> 'true' then
        return false;
    end if;
    if p_raw_text is not null then
        if p_sha256 is distinct from encode(sha256(convert_to(p_raw_text, 'UTF8')), 'hex')
           or p_bytes is distinct from octet_length(convert_to(p_raw_text, 'UTF8')) then
            return false;
        end if;
    else
        if v_auth ->> 'binary_verified' is distinct from 'true'
           or v_auth ->> 'raw_present' is distinct from 'false' then
            return false;
        end if;
    end if;
    return true;
end;
$$;

revoke all on function bfo_research26.guard47_source_ok(text, text, bigint, text, jsonb)
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

-- ---------------------------------------------------------------------------
-- 3) Evidence trigger. Fail closed on unauthenticated sources, late or
--    post-freeze prospective evidence. The Week 15 staging envelope keeps
--    its own explicit segregation and cutoff from migration 006.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.guard47_evidence() returns trigger
language plpgsql
security definer
set search_path = pg_catalog, bfo_research26
as $$
declare
    j bfo_research26.jobs%rowtype;
    cutoff timestamptz;
    stage boolean;
begin
    select * into strict j from bfo_research26.jobs where id = new.job_id;
    stage := j.week = 15 and j.spec -> 'staging_only' = 'true'::jsonb
             and j.slot like 'u44stage-delivery-w15-%';
    cutoff := case when stage is true then '2026-12-16 16:00:00+00'::timestamptz else j.freeze_at end;

    if not bfo_research26.guard47_source_ok(new.url, new.sha256, new.bytes, new.raw_text, new.metadata) then
        raise exception 'G47_EVIDENCE_UNAUTHENTICATED' using errcode = '22023';
    end if;
    if new.kind = 'OFFICIAL_TEAM_PAGE' and stage is not true and new.raw_text is null then
        raise exception 'G47_EVIDENCE_RAW_REQUIRED' using errcode = '22023';
    end if;
    if new.status = 'VERIFIED' and stage is not true then
        if new.pre_freeze is not true
           or new.retrieved_at >= cutoff
           or coalesce(new.created_at, clock_timestamp()) >= cutoff
           or clock_timestamp() >= cutoff then
            raise exception 'G47_EVIDENCE_POST_FREEZE' using errcode = '22023';
        end if;
        if new.published_at is not null and new.published_at >= cutoff then
            raise exception 'G47_EVIDENCE_POST_FREEZE' using errcode = '22023';
        end if;
    end if;
    return new;
end;
$$;

revoke all on function bfo_research26.guard47_evidence()
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

-- Trigger name sorts after guard46_evidence so the 4.6 guards still run first.
drop trigger if exists guard47_evidence on bfo_research26.evidence;
create trigger guard47_evidence before insert on bfo_research26.evidence
    for each row execute function bfo_research26.guard47_evidence();

-- ---------------------------------------------------------------------------
-- 4) Card trigger. A card may only seal when the job has pre-freeze verified
--    authenticated evidence and no verified evidence was created at/after the
--    cutoff. Week 15 staging remains explicitly segregated.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.guard47_card() returns trigger
language plpgsql
security definer
set search_path = pg_catalog, bfo_research26
as $$
declare
    j bfo_research26.jobs%rowtype;
    cutoff timestamptz;
    stage boolean;
    usable integer;
begin
    select * into strict j from bfo_research26.jobs where id = new.job_id;
    stage := j.week = 15 and j.spec -> 'staging_only' = 'true'::jsonb
             and j.slot like 'u44stage-delivery-w15-%';
    cutoff := case when stage is true then '2026-12-16 16:00:00+00'::timestamptz else j.freeze_at end;

    select count(*) into usable
      from bfo_research26.evidence e
     where e.job_id = j.id
       and e.status = 'VERIFIED'
       and e.pre_freeze is true
       and bfo_research26.guard47_source_ok(e.url, e.sha256, e.bytes, e.raw_text, e.metadata)
       and (stage is true
            or (e.created_at < cutoff and e.retrieved_at < cutoff
                and (e.published_at is null or e.published_at < cutoff)));
    if usable < 1 then
        raise exception 'G47_CARD_PREFREEZE_EVIDENCE_MISSING' using errcode = '22023';
    end if;
    if stage is not true and exists (
        select 1 from bfo_research26.evidence e
         where e.job_id = j.id and e.status = 'VERIFIED'
           and (e.created_at >= cutoff or e.retrieved_at >= cutoff
                or (e.published_at is not null and e.published_at >= cutoff))
    ) then
        raise exception 'G47_CARD_POST_FREEZE_EVIDENCE' using errcode = '22023';
    end if;
    if new.card -> 'evidence' ? 'source_authenticated'
       and new.card #>> '{evidence,source_authenticated}' <> 'true' then
        raise exception 'G47_CARD_EVIDENCE_INVALID' using errcode = '22023';
    end if;
    if new.card -> 'evidence' ? 'pre_freeze_verified_count'
       and stage is not true
       and (new.card #>> '{evidence,pre_freeze_verified_count}')::integer <> usable then
        raise exception 'G47_CARD_EVIDENCE_INVALID' using errcode = '22023';
    end if;
    return new;
end;
$$;

revoke all on function bfo_research26.guard47_card()
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;

drop trigger if exists guard47_card on bfo_research26.archive_cards;
create trigger guard47_card before insert on bfo_research26.archive_cards
    for each row execute function bfo_research26.guard47_card();

-- ---------------------------------------------------------------------------
-- 5) Worker-only evidence read RPC for the pre-freeze card gate. No direct
--    table access is granted. Other roles keep zero EXECUTE.
-- ---------------------------------------------------------------------------
create or replace function bfo_research26.get_research_evidence(p_job_id uuid)
returns jsonb
language sql
stable
security definer
set search_path = bfo_research26, pg_catalog
as $$
    select coalesce(jsonb_agg(jsonb_build_object(
        'id', e.id,
        'job_id', e.job_id,
        'evidence_key', e.evidence_key,
        'source', e.source,
        'url', e.url,
        'kind', e.kind,
        'retrieved_at', e.retrieved_at,
        'published_at', e.published_at,
        'sha256', e.sha256,
        'bytes', e.bytes,
        'status', e.status,
        'pre_freeze', e.pre_freeze,
        'raw_text', e.raw_text,
        'metadata', e.metadata,
        'created_at', e.created_at
    ) order by e.created_at, e.id), '[]'::jsonb)
    from bfo_research26.evidence e
    where e.job_id = p_job_id;
$$;

revoke all on function bfo_research26.get_research_evidence(uuid)
    from public, anon, authenticated, service_role, bfo_research_worker, bfo_research_enqueuer;
grant execute on function bfo_research26.get_research_evidence(uuid) to bfo_research_worker;
