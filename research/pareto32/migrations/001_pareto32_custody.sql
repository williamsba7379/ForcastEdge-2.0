-- ForecastEdge Pareto 3.2 timestamp custody schema.
-- Research only. NO BET. No production writes, no ATS work, no paid services.
--
-- Target: ForecastEdge NFL Staging 3.1 Supabase project (isolated schema).
-- Apply only to the isolated staging project, never to production.
--
-- Security model:
--   * schema pareto32_custody is isolated from public/anon/authenticated/service_role;
--   * unique (season, week) is the atomic cross-host first-lock reservation;
--   * only security-definer RPCs are executable, and only by
--     pareto32_custody_runner (a dedicated nologin role granted to PostgREST
--     authenticator if present);
--   * all table privileges are revoked, including from the runner role;
--   * row-level security is enabled with no client policies;
--   * update, delete and truncate on reservations are blocked by triggers;
--   * server clock_timestamp() enforces the capture window and hard cutoff;
--   * the first reservation permanently binds the exact prediction lock hash,
--     canonical lock digest, execution commit, source manifest hash, snapshot
--     bundle hash, binding SHA-256, lock time, cutoff, collector and attempt.
--
-- Research only. NO BET.

create schema if not exists pareto32_custody;

do $$
begin
    if not exists (select 1 from pg_catalog.pg_roles where rolname = 'pareto32_custody_runner') then
        create role pareto32_custody_runner nologin noinherit;
    end if;
    if exists (select 1 from pg_catalog.pg_roles where rolname = 'authenticator') then
        execute 'grant pareto32_custody_runner to authenticator';
    end if;
end $$;

revoke all on schema pareto32_custody
    from public, anon, authenticated, service_role, pareto32_custody_runner;
grant usage on schema pareto32_custody to pareto32_custody_runner;

create table if not exists pareto32_custody.reservations (
    season smallint not null,
    week smallint not null,
    attempt_id text not null,
    binding_sha256 text not null,
    canonical_digest text not null,
    lock_sha256 text not null,
    execution_commit text not null,
    source_manifest_sha256 text not null,
    snapshot_bundle_sha256 text not null,
    locked_at timestamptz not null,
    cutoff_at timestamptz not null,
    collector text not null,
    reserved_at timestamptz not null default pg_catalog.clock_timestamp(),
    primary key (season, week),
    constraint pareto32_season_week_chk
        check (season = 2026 and week between 16 and 18),
    constraint pareto32_attempt_chk
        check (attempt_id ~ '^[0-9a-f]{64}$'),
    constraint pareto32_binding_chk
        check (binding_sha256 ~ '^[0-9a-f]{64}$'),
    constraint pareto32_canonical_chk
        check (canonical_digest ~ '^[0-9a-f]{64}$'),
    constraint pareto32_lock_chk
        check (lock_sha256 ~ '^[0-9a-f]{64}$'),
    constraint pareto32_commit_chk
        check (execution_commit ~ '^[0-9a-f]{40}$'),
    constraint pareto32_manifest_chk
        check (source_manifest_sha256 ~ '^[0-9a-f]{64}$'),
    constraint pareto32_snapshot_chk
        check (snapshot_bundle_sha256 ~ '^[0-9a-f]{64}$'),
    constraint pareto32_collector_chk
        check (length(pg_catalog.btrim(collector)) between 1 and 200),
    constraint pareto32_cutoff_chk
        check (cutoff_at = timestamptz '2026-12-23 16:00:00+00'
                              + ((week - 16) * interval '7 days')),
    constraint pareto32_window_chk
        check (locked_at >= cutoff_at - interval '24 hours' and locked_at < cutoff_at)
);

alter table pareto32_custody.reservations enable row level security;

create or replace function pareto32_custody.pareto32_forbid_mutation()
returns trigger
language plpgsql
security definer
set search_path = pg_catalog, pareto32_custody
as $$
begin
    raise exception using
        errcode = 'P0001',
        message = 'IMMUTABLE_RESERVATION: ' || tg_op
                  || ' is forbidden on pareto32_custody.reservations';
end;
$$;

drop trigger if exists pareto32_reservations_no_update_delete on pareto32_custody.reservations;
create trigger pareto32_reservations_no_update_delete
    before update or delete on pareto32_custody.reservations
    for each row execute function pareto32_custody.pareto32_forbid_mutation();

drop trigger if exists pareto32_reservations_no_truncate on pareto32_custody.reservations;
create trigger pareto32_reservations_no_truncate
    before truncate on pareto32_custody.reservations
    for each statement execute function pareto32_custody.pareto32_forbid_mutation();

-- Internal core with an explicit server time, used only by the public wrapper
-- with clock_timestamp(). It is never granted to an API role. Keeping the core
-- separate allows deterministic boundary tests in a disposable database.
create or replace function pareto32_custody.pareto32_reserve_first_lock_at(
    p_season integer,
    p_week integer,
    p_attempt_id text,
    p_binding_sha256 text,
    p_canonical_digest text,
    p_lock_sha256 text,
    p_execution_commit text,
    p_source_manifest_sha256 text,
    p_snapshot_bundle_sha256 text,
    p_locked_at timestamptz,
    p_cutoff_at timestamptz,
    p_collector text,
    p_now timestamptz
)
returns jsonb
language plpgsql
security definer
set search_path = pg_catalog, pareto32_custody
as $$
declare
    v_cutoff timestamptz;
    v_start timestamptz;
    v_row pareto32_custody.reservations%rowtype;
begin
    if p_season is distinct from 2026 or p_week is null or p_week < 16 or p_week > 18 then
        raise exception using errcode = 'P0001',
            message = 'INVALID_SEASON_WEEK: season 2026 and week 16-18 are required';
    end if;

    v_cutoff := timestamptz '2026-12-23 16:00:00+00' + ((p_week - 16) * interval '7 days');
    v_start := v_cutoff - interval '24 hours';

    if p_now is null or p_locked_at is null or p_cutoff_at is null then
        raise exception using errcode = 'P0001',
            message = 'INVALID_TIME: now, locked_at and cutoff_at are required';
    end if;
    if p_cutoff_at <> v_cutoff then
        raise exception using errcode = 'P0001',
            message = 'INVALID_CUTOFF: cutoff must equal the official week cutoff';
    end if;
    if p_now < v_start then
        raise exception using errcode = 'P0001',
            message = 'BEFORE_WINDOW: server time is before the capture window';
    end if;
    if p_now >= v_cutoff then
        raise exception using errcode = 'P0001',
            message = 'DEADLINE_CLOSED: server time is at or after the cutoff';
    end if;
    if p_locked_at < v_start or p_locked_at >= v_cutoff then
        raise exception using errcode = 'P0001',
            message = 'LOCK_OUTSIDE_WINDOW: locked_at is outside the capture window';
    end if;
    if p_locked_at > p_now then
        raise exception using errcode = 'P0001',
            message = 'LOCK_IN_FUTURE: locked_at is after server time';
    end if;

    if p_attempt_id is null or p_attempt_id !~ '^[0-9a-f]{64}$' then
        raise exception using errcode = 'P0001', message = 'INVALID_ATTEMPT: lowercase 64-hex required';
    end if;
    if p_binding_sha256 is null or p_binding_sha256 !~ '^[0-9a-f]{64}$' then
        raise exception using errcode = 'P0001', message = 'INVALID_BINDING: lowercase 64-hex required';
    end if;
    if p_canonical_digest is null or p_canonical_digest !~ '^[0-9a-f]{64}$' then
        raise exception using errcode = 'P0001', message = 'INVALID_CANONICAL_DIGEST: lowercase 64-hex required';
    end if;
    if p_lock_sha256 is null or p_lock_sha256 !~ '^[0-9a-f]{64}$' then
        raise exception using errcode = 'P0001', message = 'INVALID_LOCK_HASH: lowercase 64-hex required';
    end if;
    if p_execution_commit is null or p_execution_commit !~ '^[0-9a-f]{40}$' then
        raise exception using errcode = 'P0001', message = 'INVALID_EXECUTION_COMMIT: lowercase 40-hex required';
    end if;
    if p_source_manifest_sha256 is null or p_source_manifest_sha256 !~ '^[0-9a-f]{64}$' then
        raise exception using errcode = 'P0001', message = 'INVALID_SOURCE_MANIFEST: lowercase 64-hex required';
    end if;
    if p_snapshot_bundle_sha256 is null or p_snapshot_bundle_sha256 !~ '^[0-9a-f]{64}$' then
        raise exception using errcode = 'P0001', message = 'INVALID_SNAPSHOT_BUNDLE: lowercase 64-hex required';
    end if;
    if p_collector is null or length(btrim(p_collector)) < 1 or length(btrim(p_collector)) > 200 then
        raise exception using errcode = 'P0001', message = 'INVALID_COLLECTOR: nonblank collector required';
    end if;

    insert into pareto32_custody.reservations (
        season, week, attempt_id, binding_sha256, canonical_digest, lock_sha256,
        execution_commit, source_manifest_sha256, snapshot_bundle_sha256,
        locked_at, cutoff_at, collector, reserved_at
    ) values (
        p_season, p_week, p_attempt_id, p_binding_sha256, p_canonical_digest, p_lock_sha256,
        p_execution_commit, p_source_manifest_sha256, p_snapshot_bundle_sha256,
        p_locked_at, p_cutoff_at, btrim(p_collector), p_now
    )
    on conflict (season, week) do nothing
    returning * into v_row;

    if not found then
        raise exception using errcode = 'P0001',
            message = 'RESERVATION_EXISTS: first lock is already reserved for this season and week';
    end if;

    return to_jsonb(v_row) || jsonb_build_object(
        'server_now', p_now,
        'window_start', v_start,
        'phase', 'RESERVE'
    );
end;
$$;

create or replace function pareto32_custody.pareto32_reserve_first_lock(
    p_season integer,
    p_week integer,
    p_attempt_id text,
    p_binding_sha256 text,
    p_canonical_digest text,
    p_lock_sha256 text,
    p_execution_commit text,
    p_source_manifest_sha256 text,
    p_snapshot_bundle_sha256 text,
    p_locked_at timestamptz,
    p_cutoff_at timestamptz,
    p_collector text
)
returns jsonb
language plpgsql
security definer
set search_path = pg_catalog, pareto32_custody
as $$
declare v_result jsonb;
begin
    perform pg_catalog.pg_advisory_xact_lock(320026, p_week);
    v_result := pareto32_custody.pareto32_reserve_first_lock_at(
        p_season, p_week, p_attempt_id, p_binding_sha256, p_canonical_digest,
        p_lock_sha256, p_execution_commit, p_source_manifest_sha256,
        p_snapshot_bundle_sha256, p_locked_at, p_cutoff_at, p_collector,
        pg_catalog.clock_timestamp()
    );
    if pg_catalog.clock_timestamp() >= p_cutoff_at then
        raise exception 'DEADLINE_CLOSED: cutoff crossed during reservation';
    end if;
    return v_result;
end;
$$;

-- Internal verification core with explicit server time. Not granted to API roles.
create or replace function pareto32_custody.pareto32_require_binding_at(
    p_season integer,
    p_week integer,
    p_attempt_id text,
    p_binding_sha256 text,
    p_canonical_digest text,
    p_lock_sha256 text,
    p_execution_commit text,
    p_source_manifest_sha256 text,
    p_snapshot_bundle_sha256 text,
    p_locked_at timestamptz,
    p_cutoff_at timestamptz,
    p_collector text,
    p_phase text,
    p_now timestamptz
)
returns jsonb
language plpgsql
security definer
set search_path = pg_catalog, pareto32_custody
as $$
declare
    v_row pareto32_custody.reservations%rowtype;
begin
    if p_now is null then
        raise exception using errcode = 'P0001', message = 'INVALID_TIME: server time is required';
    end if;
    if p_phase is null or p_phase not in ('VERIFY', 'GRADE') then
        raise exception using errcode = 'P0001', message = 'INVALID_PHASE: VERIFY or GRADE required';
    end if;
    if p_season is distinct from 2026 or p_week is null or p_week < 16 or p_week > 18 then
        raise exception using errcode = 'P0001',
            message = 'INVALID_SEASON_WEEK: season 2026 and week 16-18 are required';
    end if;

    select * into v_row
      from pareto32_custody.reservations
     where season = p_season and week = p_week;
    if not found then
        raise exception using errcode = 'P0001',
            message = 'RESERVATION_MISSING: no first-lock reservation exists for this season and week';
    end if;

    if p_attempt_id is distinct from v_row.attempt_id
       or p_binding_sha256 is distinct from v_row.binding_sha256
       or p_canonical_digest is distinct from v_row.canonical_digest
       or p_lock_sha256 is distinct from v_row.lock_sha256
       or p_execution_commit is distinct from v_row.execution_commit
       or p_source_manifest_sha256 is distinct from v_row.source_manifest_sha256
       or p_snapshot_bundle_sha256 is distinct from v_row.snapshot_bundle_sha256
       or p_locked_at is distinct from v_row.locked_at
       or p_cutoff_at is distinct from v_row.cutoff_at
       or btrim(coalesce(p_collector, '')) is distinct from v_row.collector then
        raise exception using errcode = 'P0001',
            message = 'BINDING_MISMATCH: supplied digest, hashes or metadata do not match the immutable first-lock reservation';
    end if;

    if p_now < v_row.locked_at then
        raise exception using errcode = 'P0001',
            message = 'SERVER_TIME_BEFORE_LOCK: server time is before the reserved lock time';
    end if;
    if p_phase = 'GRADE' and p_now < v_row.cutoff_at then
        raise exception using errcode = 'P0001',
            message = 'GRADE_BEFORE_CUTOFF: grading is forbidden before the official cutoff';
    end if;

    return to_jsonb(v_row) || jsonb_build_object(
        'server_now', p_now,
        'window_start', v_row.cutoff_at - interval '24 hours',
        'phase', p_phase
    );
end;
$$;

create or replace function pareto32_custody.pareto32_require_binding(
    p_season integer,
    p_week integer,
    p_attempt_id text,
    p_binding_sha256 text,
    p_canonical_digest text,
    p_lock_sha256 text,
    p_execution_commit text,
    p_source_manifest_sha256 text,
    p_snapshot_bundle_sha256 text,
    p_locked_at timestamptz,
    p_cutoff_at timestamptz,
    p_collector text,
    p_phase text default 'VERIFY'
)
returns jsonb
language sql
security definer
set search_path = pg_catalog, pareto32_custody
as $$
    select pareto32_custody.pareto32_require_binding_at(
        p_season, p_week, p_attempt_id, p_binding_sha256, p_canonical_digest,
        p_lock_sha256, p_execution_commit, p_source_manifest_sha256,
        p_snapshot_bundle_sha256, p_locked_at, p_cutoff_at, p_collector,
        coalesce(p_phase, 'VERIFY'), pg_catalog.clock_timestamp()
    );
$$;

create or replace function pareto32_custody.pareto32_get_reservation(
    p_season integer,
    p_week integer
)
returns jsonb
language sql
security definer
set search_path = pg_catalog, pareto32_custody
as $$
    select (
        select to_jsonb(r) || jsonb_build_object(
            'server_now', pg_catalog.clock_timestamp(),
            'window_start', r.cutoff_at - interval '24 hours',
            'phase', 'READ'
        )
          from pareto32_custody.reservations r
         where r.season = p_season and r.week = p_week
    );
$$;

create or replace function pareto32_custody.pareto32_server_time()
returns jsonb
language sql
security definer
set search_path = pg_catalog, pareto32_custody
as $$
    select jsonb_build_object(
        'server_now', pg_catalog.clock_timestamp(),
        'protocol', 'pareto32-custody-v1'
    );
$$;

-- Lock down all objects. Only the four public RPCs are executable, and only by
-- the dedicated runner role. No table or sequence privilege is granted.
revoke all on all tables in schema pareto32_custody
    from public, anon, authenticated, service_role, pareto32_custody_runner;
revoke all on all sequences in schema pareto32_custody
    from public, anon, authenticated, service_role, pareto32_custody_runner;

do $$
declare
    rec record;
begin
    for rec in
        select p.oid::regprocedure as sig, p.proname
          from pg_catalog.pg_proc p
          join pg_catalog.pg_namespace n on n.oid = p.pronamespace
         where n.nspname = 'pareto32_custody'
    loop
        execute format(
            'revoke all on function %s from public, anon, authenticated, service_role, pareto32_custody_runner',
            rec.sig
        );
        if rec.proname in (
            'pareto32_reserve_first_lock', 'pareto32_require_binding',
            'pareto32_get_reservation', 'pareto32_server_time'
        ) then
            execute format('grant execute on function %s to pareto32_custody_runner', rec.sig);
        end if;
    end loop;
end $$;

alter default privileges in schema pareto32_custody
    revoke all on tables from public, anon, authenticated, service_role, pareto32_custody_runner;
alter default privileges in schema pareto32_custody
    revoke all on sequences from public, anon, authenticated, service_role, pareto32_custody_runner;

comment on schema pareto32_custody is
    'ForecastEdge Pareto 3.2 research-only first-lock custody. NO BET.';
comment on table pareto32_custody.reservations is
    'Immutable atomic first-lock reservation, unique per season/week; RPC access only.';

-- End Pareto 3.2 custody migration.
