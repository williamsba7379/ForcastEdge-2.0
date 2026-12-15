-- Isolated NFL staging only. Never apply to production.
create schema nfl36;
revoke all on schema nfl36 from public,anon,authenticated;
create table nfl36.archive(
 slot text primary key, payload bytea not null, sha text not null,
 sealed timestamptz not null, copied timestamptz not null default clock_timestamp(),
 check (sha=encode(sha256(payload),'hex')), check (sealed<=copied));
create table nfl36.probes(id bigint primary key, sent timestamptz default clock_timestamp());
create table nfl36.events(kind text primary key, status integer, created timestamptz default clock_timestamp());
create table nfl36.inbox(slot text primary key, payload bytea not null, sha text not null,
 received timestamptz default clock_timestamp(), check(sha=encode(sha256(payload),'hex')));
create function nfl36.protect() returns trigger language plpgsql set search_path='' as $$begin raise exception '36 append only';end$$;
do $$ declare n text; begin foreach n in array array['archive','events','probes','inbox'] loop
execute format('alter table nfl36.%I enable row level security',n);
execute format('create trigger keep before update or delete or truncate on nfl36.%I for each statement execute function nfl36.protect()',n);
end loop;end$$;
create function nfl36.mirror() returns void language sql set search_path='' as $$
insert into nfl36.archive(slot,payload,sha,sealed)
select slot,convert_to(card::text,'UTF8'),sha,sealed from nfl34.cards
where slot='stage-'||to_char(sealed at time zone 'America/New_York','YYYY-MM-DD')
and extract(isodow from sealed at time zone 'America/New_York')=3
and (sealed at time zone 'America/New_York')::time < time '11:00'
and sealed<kickoff and card->>'status'='stage' and card->>'sourceStatus'='STAGING_ONLY'
and card->>'wagerPolicy'='NO_BET_NO_CALIBRATED_EDGE' and card->'qualifiedWagers'='[]'::jsonb
on conflict do nothing;
$$;
create function nfl36.drill() returns void language plpgsql set search_path=pg_catalog,nfl36 as $$
declare a nfl36.archive; p nfl36.probes; r record;
begin
if not pg_try_advisory_xact_lock(361515) then return;end if;
select * into strict a from archive where slot='drill36';
if exists(select from inbox where slot='drill36') or clock_timestamp()>a.copied+interval '20 minutes' then
 perform cron.unschedule('nfl36-drill');return;end if;
select * into p from probes order by sent desc limit 1;
if found then
 select status_code,error_msg into r from net._http_response where id=p.id;
 if not found then return;end if;
 if r.status_code=200 then insert into events(kind,status) values('HEALTHY',200) on conflict do nothing;
 elsif r.status_code in (403,404,410,502,503,504,530) or r.error_msg is not null then
 insert into events(kind,status) values('DRILL_PRIMARY_UNAVAILABLE',r.status_code) on conflict do nothing;
 if a.sha<>encode(sha256(a.payload),'hex') then
 insert into events(kind) values('CORRUPTION') on conflict do nothing;return;end if;
 for i in 1..2 loop
 insert into inbox(slot,payload,sha) values(a.slot,a.payload,a.sha) on conflict do nothing;
 if not found then insert into events(kind) values('RETRY_SUPPRESSED') on conflict do nothing; end if;
 end loop;
 perform cron.unschedule('nfl36-drill');return;
 else insert into events(kind,status) values('UNEXPECTED',r.status_code) on conflict do nothing; end if;
end if;
insert into probes(id) select net.http_get(url:='https://forecastedge-nfl-36-drill.onrender.com/health',timeout_milliseconds:=15000);
end$$;
revoke all on all tables in schema nfl36 from public,anon,authenticated;
revoke all on all functions in schema nfl36 from public,anon,authenticated;
select cron.schedule('nfl36-mirror','0-59 14-16 * 1,9-12 3',$job$select nfl36.mirror()$job$);
