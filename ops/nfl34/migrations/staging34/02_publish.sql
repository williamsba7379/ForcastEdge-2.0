-- Isolated staging only. 
create function nfl34.publish(k text,opening timestamptz,route text) returns void language plpgsql set search_path=nfl34,pg_catalog as $$
declare c cards;t timestamptz:=clock_timestamp();
begin
if route not in ('primary','backup') or t<opening or (route='backup' and t<opening+interval '7 minutes') then return;end if;
select * into c from cards where slot=k;
if not found then
 if not exists(select from calls join results using(id) where slot=k and status='NO_SLATE') then insert into outbox(slot,reason) values(k,'MISSING_CARD') on conflict do nothing;end if;return;end if;
if c.sha<>encode(sha256(convert_to(c.card::text,'UTF8')),'hex') then insert into outbox(slot,reason) values(k,'ARCHIVE_CORRUPT') on conflict do nothing;return;end if;
if exists(select from receipts where slot=k) then return;end if;
if c.sealed>=opening or t>=least(opening+interval '30 minutes',c.kickoff) then insert into outbox(slot,reason) values(k,'MISSED_WINDOW') on conflict do nothing;return;end if;
insert into receipts values(k,c.sha,route,t) on conflict do nothing;
exception when others then insert into outbox(slot,reason) values(k,'DISPATCH_FAILED') on conflict do nothing;end$$;
create function nfl34.drill(k text) returns void language plpgsql set search_path=nfl34,pg_catalog as $$
declare d timestamptz; c cards; t timestamptz:=clock_timestamp();
begin
select started into strict d from drills where slot=k;
if t>d+interval '12 minutes' or exists(select from receipts where slot=k) then
 perform cron.unschedule('nfl34-rehearse');return;end if;
perform process(k,'preview',d+interval '5 minutes');
perform process(k||'-failure','fault',d+interval '5 minutes');
select * into c from cards where slot=k;
if found and t>c.sealed+interval '5 seconds' then
 perform publish(k,c.sealed+interval '2 seconds','primary');
 perform publish(k,c.sealed+interval '2 seconds','primary');
end if;
end$$;
revoke all on all functions in schema nfl34 from public,anon,authenticated;
