-- ForecastEdge Research 4.8 read-only pg_net and scheduler posture check.
-- Safe to run in the staging SQL editor as postgres. No DDL, no grants, no
-- secret values, no scheduler changes. Confirms the supported posture:
--   * net/pg_net ownership and platform grants are reported as-is (Supabase
--     does not support per-project revocation of supabase_admin grants);
--   * the existing migration 005 wrapper bfo_research26.scheduler_wake_worker()
--     exists, is no-argument SECURITY DEFINER, and has zero effective EXECUTE
--     for PUBLIC and API/research roles;
--   * cron job bfo_research26-worker-tick routes to that wrapper, while all
--     other pg_cron jobs are listed and left untouched.
-- If this query shows a different wrapper, API execute > 0, or a different
-- cron command, stop and report NO-GO. Do NOT run broad REVOKEs on schema net
-- as postgres and do NOT apply original migration 008 or a new scheduler from
-- this check. See PG_NET_REMEDIES.md. Research 4.8's review candidate adds no
-- scheduler or net change; a separate signer wake job is not active.

with target_roles(rolname) as (
    values ('anon'), ('authenticated'), ('service_role'),
           ('bfo_research_worker'), ('bfo_research_enqueuer'), ('authenticator')
),
extension_info as (
    select e.extname, e.extversion, e.extnamespace::regnamespace::text as schema_name,
           pg_get_userbyid(e.extowner) as extension_owner
    from pg_extension e
    where e.extname in ('pg_net', 'pg_cron')
),
net_objects as (
    select 'schema'::text as object_type, n.nspname as object_name,
           pg_get_userbyid(n.nspowner) as owner_role,
           n.nspacl::text as raw_acl, null::text as grantor,
           null::text as grantee, null::text as privilege
    from pg_namespace n where n.nspname = 'net'
    union all
    select 'function', p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')',
           pg_get_userbyid(p.proowner), p.proacl::text,
           pg_get_userbyid(a.grantor),
           case when a.grantee = 0 then 'PUBLIC' else pg_get_userbyid(a.grantee) end,
           a.privilege_type
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    left join lateral aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a on true
    where n.nspname = 'net'
    union all
    select 'table', c.relname, pg_get_userbyid(c.relowner), c.relacl::text,
           pg_get_userbyid(a.grantor),
           case when a.grantee = 0 then 'PUBLIC' else pg_get_userbyid(a.grantee) end,
           a.privilege_type
    from pg_class c
    join pg_namespace n on n.oid = c.relnamespace
    left join lateral aclexplode(coalesce(c.relacl, acldefault('r', c.relowner))) a on true
    where n.nspname = 'net' and c.relkind in ('r', 'p', 'v', 'm', 'S')
),
wrapper_info as (
    select
        p.proname,
        p.pronargs as arg_count,
        p.prosecdef as security_definer,
        pg_get_userbyid(p.proowner) as owner_role,
        pg_get_userbyid(p.proowner) = current_user as owned_by_migration_role,
        exists (
            select 1 from unnest(coalesce(p.proacl, acldefault('f', p.proowner))) acl
            where acl::text <> ''
        ) as has_explicit_acl,
        (select count(*) from target_roles r
          where has_function_privilege(r.rolname, p.oid, 'EXECUTE')) as api_role_execute_count,
        (select count(*) from aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
          where a.grantee = 0 and a.privilege_type = 'EXECUTE') as public_execute_count
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'bfo_research26'
      and p.proname = 'scheduler_wake_worker'
      and p.pronargs = 0
),
cron_info as (
    select jobid, jobname, schedule, active, command,
           jobname = 'bfo_research26-worker-tick' as is_our_job,
           command = 'select bfo_research26.scheduler_wake_worker()' as routes_to_existing_wrapper
    from cron.job
    order by jobid
)
select 'extension' as kind, extname as name, extension_owner as detail, extversion as extra
from extension_info
union all
select 'net_object', object_type || ':' || object_name,
       coalesce(owner_role, '') || ' grantor=' || coalesce(grantor, '') ||
       ' grantee=' || coalesce(grantee, '') || ' priv=' || coalesce(privilege, ''),
       raw_acl
from net_objects
union all
select 'wrapper', proname,
       'args=' || arg_count || ' definer=' || security_definer ||
       ' owner=' || coalesce(owner_role, '') ||
       ' api_execute=' || api_role_execute_count ||
       ' public_execute=' || public_execute_count,
       null
from wrapper_info
union all
select 'cron_job', jobname,
       'jobid=' || jobid || ' schedule=' || schedule || ' active=' || active ||
       ' our_job=' || is_our_job ||
       ' routes_to_existing_wrapper=' || routes_to_existing_wrapper,
       command
from cron_info;
