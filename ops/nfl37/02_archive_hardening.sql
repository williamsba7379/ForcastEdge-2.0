-- Isolated NFL staging only. Never apply to production.
-- Reduces service_role access and adds periodic digest verification for the
-- Recovery 3.4 and 3.6 staging archives. It cannot stop the database owner,
-- project admin, account suspension or database loss. Keep an off-host copy.
revoke all on schema nfl34 from service_role;
revoke all on schema nfl36 from service_role;
revoke all on all tables in schema nfl34 from service_role;
revoke all on all tables in schema nfl36 from service_role;
revoke all on all functions in schema nfl34 from service_role;
revoke all on all functions in schema nfl36 from service_role;

create function nfl37.verify() returns void language plpgsql
set search_path=pg_catalog,nfl34,nfl36,nfl37 as $$
declare r record;
begin
 for r in select slot from nfl36.archive
          where sha<>encode(sha256(payload),'hex') loop
  perform nfl37.alert('nfl36-archive',r.slot,'{"reason":"digest mismatch"}'::jsonb);
 end loop;
 for r in select slot from nfl36.inbox
          where sha<>encode(sha256(payload),'hex') loop
  perform nfl37.alert('nfl36-inbox',r.slot,'{"reason":"digest mismatch"}'::jsonb);
 end loop;
 for r in select slot from nfl34.cards
          where sha<>encode(sha256(convert_to(card::text,'UTF8')),'hex') loop
  perform nfl37.alert('nfl34-cards',r.slot,'{"reason":"digest mismatch"}'::jsonb);
 end loop;
exception when others then
 perform nfl37.alert('nfl37','VERIFY_ERROR',jsonb_build_object('sqlstate',SQLSTATE,'message',SQLERRM));
end$$;

revoke all on function nfl37.verify() from public, anon, authenticated, service_role;
select cron.schedule('nfl37-verify','7 */6 * * *',$job$select nfl37.verify()$job$);
