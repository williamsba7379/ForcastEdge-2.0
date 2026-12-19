-- ForecastEdge Research 4.8 pg_net lockdown helper for an administrator.
-- Run only on the isolated staging archive project, as the pg_net extension
-- owner (for example supabase_admin) or as a superuser, when migration 008
-- fails with BFO_RESEARCH48_PGNET_OWNER_REQUIRED.
-- No secret value is read or printed.

begin;

revoke all on schema net from public, anon, authenticated, service_role,
    bfo_research_worker, bfo_research_enqueuer, authenticator;
revoke all on all tables in schema net from public, anon, authenticated,
    service_role, bfo_research_worker, bfo_research_enqueuer, authenticator;
revoke all on all sequences in schema net from public, anon, authenticated,
    service_role, bfo_research_worker, bfo_research_enqueuer, authenticator;
revoke all on all functions in schema net from public, anon, authenticated,
    service_role, bfo_research_worker, bfo_research_enqueuer, authenticator;
alter default privileges in schema net revoke all on tables from public, anon,
    authenticated, service_role, bfo_research_worker, bfo_research_enqueuer, authenticator;
alter default privileges in schema net revoke all on functions from public, anon,
    authenticated, service_role, bfo_research_worker, bfo_research_enqueuer, authenticator;

do $owner$
declare
    v_owner text;
begin
    select pg_get_userbyid(e.extowner) into v_owner
      from pg_extension e where e.extname = 'pg_net';
    if v_owner is null then
        raise exception 'pg_net extension owner not found';
    end if;
    execute format('alter function bfo_research26.scheduler48_pgnet_post() owner to %I', v_owner);
    if exists (select 1 from pg_roles where rolname = 'postgres') then
        execute 'grant execute on function bfo_research26.scheduler48_pgnet_post() to postgres';
    end if;
    if exists (select 1 from pg_roles where rolname = current_user) then
        execute format('grant execute on function bfo_research26.scheduler48_pgnet_post() to %I', current_user);
    end if;
end $owner$;

revoke all on function bfo_research26.scheduler48_pgnet_post()
    from public, anon, authenticated, service_role,
         bfo_research_worker, bfo_research_enqueuer, authenticator;

do $cron$
declare
    v_job bigint;
begin
    if to_regclass('cron.job') is not null then
        select jobid into v_job from cron.job where jobname = 'bfo_research26-worker-tick';
        if v_job is not null then
            perform cron.unschedule(v_job);
        end if;
        perform cron.schedule(
            'bfo_research26-worker-tick', '*/5 * * * *',
            'select bfo_research26.scheduler48_pgnet_post()'
        );
    end if;
end $cron$;

commit;
