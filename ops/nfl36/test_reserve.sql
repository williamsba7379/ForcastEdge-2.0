-- Rollback-only. Requires a private drill36 preview in the staging archive.
begin;
create temp table archive(like nfl36.archive including all);
create temp table inbox(like nfl36.inbox including all);
create temp table events(like nfl36.events including all);
create temp table receipts(like nfl34.receipts including all);
create function pg_temp.reserve(ts timestamptz) returns void language plpgsql set search_path=pg_catalog,pg_temp as $$
declare t timestamptz:=ts; local_t timestamp:=t at time zone 'America/New_York';
op timestamptz:=(local_t::date + time '11:00') at time zone 'America/New_York';
k text:='stage-'||to_char(local_t,'YYYY-MM-DD'); a nfl36.archive; c jsonb; first_game timestamptz;
begin
if extract(isodow from local_t)<>3 or t<op+interval '15 minutes' or t>=op+interval '30 minutes' then return;end if;
select * into a from archive where slot=k;
if not found or exists(select from inbox where slot=k) then return;end if;
if a.sealed>=op or a.copied>=op or a.sha<>encode(sha256(a.payload),'hex') then
insert into events(kind) values(k||'-ARCHIVE_REJECTED') on conflict do nothing;return;end if;
c:=convert_from(a.payload,'UTF8')::jsonb;
select min((g->>'date')::timestamptz) into first_game from jsonb_array_elements(c->'games') g;
if (c->>'status'='stage' and c->>'sourceStatus'='STAGING_ONLY' and c->>'wagerPolicy'='NO_BET_NO_CALIBRATED_EDGE'
and c->'qualifiedWagers'='[]'::jsonb and (c->>'generated')::timestamptz between op-interval '1 hour' and a.sealed
and jsonb_array_length(c->'games') between 10 and 16
and (k<>'stage-2026-12-16' or (c->>'season'='2026' and c->>'week'='15' and c->>'finals'='208' and jsonb_array_length(c->'games')=16))
and not exists(select from jsonb_array_elements(c->'games') g where (g->'models' ?& array['A','B','C','C-QB']) is not true or g->>'date' is null
or exists(select from jsonb_each(g->'models') m where (m.value->>'wagerStatus') is distinct from 'NO BET'))) is not true then
insert into events(kind) values(k||'-CARD_REJECTED') on conflict do nothing;return;end if;
if exists(select from receipts where slot=k and sha=a.sha and received>=op and received<least(first_game,op+interval '30 minutes')) then return;end if;
if ts>=least(first_game,op+interval '30 minutes') then return;end if;
insert into inbox(slot,payload,sha) values(k,a.payload,a.sha) on conflict do nothing;
insert into events(kind) values(k||'-STAGING_RESERVE_ONLY') on conflict do nothing;
exception when others then insert into events(kind) values(k||'-RESERVE_ERROR') on conflict do nothing;end$$;

with fixture as (select convert_to((convert_from(payload,'UTF8')::jsonb||'{"status":"stage","generated":"2026-12-16T15:24:00Z"}'::jsonb)::text,'UTF8') b from nfl36.archive where slot='drill36')
insert into archive select 'stage-2026-12-16',b,encode(sha256(b),'hex'),'2026-12-16 15:25Z','2026-12-16 15:26Z' from fixture;
insert into receipts select slot,sha,'primary','2026-12-16 16:01Z' from archive;
do $$begin
perform pg_temp.reserve('2026-12-16 16:15Z');
delete from receipts;
perform pg_temp.reserve('2026-12-16 16:14Z');
perform pg_temp.reserve('2026-12-16 16:30Z');
if exists(select from inbox) then raise exception 'duplicate or window';end if;
perform pg_temp.reserve('2026-12-16 16:15Z');
perform pg_temp.reserve('2026-12-16 16:16Z');
end$$;
select count(*) receipts, (select json_agg(kind) from events) events from inbox;rollback;
