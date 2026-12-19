-- ForecastEdge Research 4.8 exact pg_net ownership and grant diagnostic.
-- Read-only. Run in the staging SQL editor or as the extension owner.
-- Lists the net schema, every net function and table, its owner, raw ACL, and
-- effective privileges for broad and research API roles. No secret is read.

with roles as (
    select r.rolname
    from pg_roles r
    where r.rolname in (
        'anon', 'authenticated', 'service_role', 'authenticator',
        'bfo_research_worker', 'bfo_research_enqueuer',
        'postgres', 'supabase_admin', 'supabase_read_only_user'
    )
),
schema_info as (
    select
        n.nspname as schema_name,
        pg_get_userbyid(n.nspowner) as schema_owner,
        n.nspacl::text as schema_acl,
        'net' as object_type,
        n.nspname as object_name,
        null::text as owner_role,
        null::text as raw_acl,
        r.rolname as role_name,
        has_schema_privilege(r.rolname, n.oid, 'USAGE') as has_usage,
        has_schema_privilege(r.rolname, n.oid, 'CREATE') as has_create
    from pg_namespace n
    cross join roles r
    where n.nspname = 'net'
),
function_info as (
    select
        n.nspname as schema_name,
        pg_get_userbyid(n.nspowner) as schema_owner,
        n.nspacl::text as schema_acl,
        'function' as object_type,
        p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')' as object_name,
        pg_get_userbyid(p.proowner) as owner_role,
        p.proacl::text as raw_acl,
        r.rolname as role_name,
        has_function_privilege(r.rolname, p.oid, 'EXECUTE') as has_execute,
        null::boolean as has_usage,
        null::boolean as has_create
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    cross join roles r
    where n.nspname = 'net'
),
table_info as (
    select
        n.nspname as schema_name,
        pg_get_userbyid(n.nspowner) as schema_owner,
        n.nspacl::text as schema_acl,
        'table' as object_type,
        c.relname as object_name,
        pg_get_userbyid(c.relowner) as owner_role,
        c.relacl::text as raw_acl,
        r.rolname as role_name,
        null::boolean as has_execute,
        has_table_privilege(r.rolname, c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') as has_usage,
        null::boolean as has_create
    from pg_class c
    join pg_namespace n on n.oid = c.relnamespace
    cross join roles r
    where n.nspname = 'net' and c.relkind in ('r', 'p', 'v', 'm', 'S')
),
extension_info as (
    select
        'extension' as object_type,
        e.extname as object_name,
        pg_get_userbyid(e.extowner) as owner_role,
        e.extversion as version,
        e.extnamespace::regnamespace::text as schema_name
    from pg_extension e
    where e.extname = 'pg_net'
)
select * from schema_info
union all
select * from function_info
union all
select * from table_info
order by object_type, object_name, role_name;
