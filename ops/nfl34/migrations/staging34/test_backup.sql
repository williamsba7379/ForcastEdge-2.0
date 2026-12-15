-- Isolated staging only. Requires the test34a preview fixture.
begin;
create temporary table cards as select * from nfl34.cards where false;
create temporary table receipts(like nfl34.receipts including indexes);
create temporary table outbox(like nfl34.outbox including defaults including indexes);
create temporary table calls as select * from nfl34.calls where false;
create temporary table results as select * from nfl34.results where false;
create function pg_temp.publish(k text,opening timestamptz,route text) returns void language plpgsql set search_path=pg_temp,pg_catalog as $$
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

insert into cards select s,card,case when s='bad' then 'broken' else sha end,now()-interval '1 hour',case when s='kickoff' then now() else kickoff end from nfl34.cards cross join unnest(array['ok','late','bad','early','kickoff']) s where slot='test34a';
select pg_temp.publish(s,now()-interval '8 minutes','backup') from unnest(array['ok','ok','bad','missing','kickoff']) s;
select pg_temp.publish('ok',now()-interval '8 minutes','primary');
select pg_temp.publish('early',now()-interval '5 minutes','backup');
select pg_temp.publish('late',now()-interval '30 minutes','backup');
select (select json_agg(array[slot,source]) from receipts) delivered,(select json_agg(array[slot,reason]) from outbox) alerts;
rollback;
