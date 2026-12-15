-- Isolated NFL staging only. Never apply to production.
-- Requires Recovery 3.4 staging schema (nfl34) and Recovery 3.6 schema (nfl36).
-- Keeps all existing 3.4-3.6 objects unchanged. Adds alerting and an honest
-- delivery label: a private inbox row is NOT delivery of predictions to the user.
create schema nfl37;
revoke all on schema nfl37 from public, anon, authenticated, service_role;

create table nfl37.alerts(
 id bigserial primary key,
 slot text not null,
 code text not null,
 detail jsonb not null default '{}'::jsonb,
 created timestamptz not null default clock_timestamp(),
 unique(slot, code));
create table nfl37.attempts(
 id bigint primary key,
 alert_id bigint not null references nfl37.alerts(id),
 requested timestamptz not null default clock_timestamp());
create table nfl37.receipts(
 attempt_id bigint primary key references nfl37.attempts(id),
 status integer,
 recorded timestamptz not null default clock_timestamp());

create function nfl37.protect() returns trigger language plpgsql set search_path='' as $$
begin raise exception '37 append only'; end$$;
do $$ declare n text; begin
 foreach n in array array['alerts','attempts','receipts'] loop
  execute format('alter table nfl37.%I enable row level security', n);
  execute format('create trigger keep before update or delete or truncate on nfl37.%I for each statement execute function nfl37.protect()', n);
  execute format('revoke all on table nfl37.%I from public, anon, authenticated, service_role', n);
 end loop;
end$$;

create function nfl37.alert(p_slot text, p_code text, p_detail jsonb default '{}'::jsonb)
returns bigint language plpgsql set search_path=pg_catalog,nfl37 as $$
declare a_id bigint;
begin
 insert into nfl37.alerts(slot,code,detail) values(p_slot,p_code,p_detail)
 on conflict (slot,code) do nothing;
 select id into a_id from nfl37.alerts where slot=p_slot and code=p_code;
 return a_id;
end$$;

create function nfl37.reserve(ts timestamptz default clock_timestamp())
returns text language plpgsql set search_path=pg_catalog,nfl34,nfl36,nfl37 as $$
declare
 t timestamptz:=ts;
 local_t timestamp:=t at time zone 'America/New_York';
 op timestamptz:=(local_t::date + time '11:00') at time zone 'America/New_York';
 k text:='stage-'||to_char(local_t,'YYYY-MM-DD');
 a nfl36.archive; c jsonb; first_game timestamptz; inserted boolean:=false;
begin
 if extract(isodow from local_t)<>3 or t<op+interval '15 minutes' or t>=op+interval '30 minutes' then
  return 'OUTSIDE_WINDOW';
 end if;
 if not pg_try_advisory_xact_lock(370115) then return 'BUSY'; end if;
 select * into a from nfl36.archive where slot=k;
 if not found then
  perform nfl37.alert(k,'ARCHIVE_MISSING','{}'::jsonb);
  return 'ARCHIVE_MISSING';
 end if;
 if a.sha<>encode(sha256(a.payload),'hex') then
  perform nfl37.alert(k,'ARCHIVE_CORRUPT',jsonb_build_object('slot',k));
  return 'ARCHIVE_CORRUPT';
 end if;
 if exists(select from nfl36.inbox where slot=k) then return 'ALREADY_INBOX'; end if;
 if a.sealed>=op or a.copied>=op then
  perform nfl37.alert(k,'ARCHIVE_REJECTED',jsonb_build_object('sealed',a.sealed,'copied',a.copied));
  return 'ARCHIVE_REJECTED';
 end if;
 c:=convert_from(a.payload,'UTF8')::jsonb;
 select min((g->>'date')::timestamptz) into first_game from jsonb_array_elements(c->'games') g;
 if first_game is null then
  perform nfl37.alert(k,'CARD_REJECTED','{"reason":"missing games"}'::jsonb);
  return 'CARD_REJECTED';
 end if;
 if exists(select from nfl34.receipts where slot=k and sha=a.sha
           and received>=op and received<least(first_game,op+interval '30 minutes')) then
  return 'PRIMARY_RECEIPT_EXISTS';
 end if;
 if (c->>'status'='stage' and c->>'sourceStatus'='STAGING_ONLY'
  and c->>'wagerPolicy'='NO_BET_NO_CALIBRATED_EDGE' and c->'qualifiedWagers'='[]'::jsonb
  and (c->>'generated')::timestamptz between op-interval '1 hour' and a.sealed
  and jsonb_array_length(c->'games') between 10 and 16
  and (k<>'stage-2026-12-16' or (c->>'season'='2026' and c->>'week'='15'
       and c->>'finals'='208' and jsonb_array_length(c->'games')=16))
  and not exists(select from jsonb_array_elements(c->'games') g
   where (g->'models' ?& array['A','B','C','C-QB']) is not true
   or (g->'models' ?& array['A','B','C','C-QB'])
      and (select count(*) from jsonb_object_keys(g->'models'))<>4
   or g->>'date' is null
   or exists(select from jsonb_each(g->'models') m
             where (m.value->>'wagerStatus') is distinct from 'NO BET'))) is not true then
  perform nfl37.alert(k,'CARD_REJECTED','{}'::jsonb);
  return 'CARD_REJECTED';
 end if;
 if t>=least(first_game,op+interval '30 minutes') then return 'WINDOW_CLOSED'; end if;
 insert into nfl36.inbox(slot,payload,sha) values(k,a.payload,a.sha) on conflict do nothing;
 get diagnostics inserted = row_count;
 if not inserted then return 'DUPLICATE_SUPPRESSED'; end if;
 insert into nfl36.events(kind) values(k||'-PRIVATE_RESERVE_ONLY_NOT_USER_DELIVERY') on conflict do nothing;
 perform nfl37.alert(k,'PRIVATE_RESERVE_ONLY_NOT_USER_DELIVERY',
   jsonb_build_object('sha256',a.sha,'sealed',a.sealed,'privateStorageOnly',true,
     'userDelivered',false,'note','Stored in private staging inbox only. NOT delivery of predictions to the user.'));
 return 'PRIVATE_RESERVE_ONLY_NOT_USER_DELIVERY';
exception when others then
 perform nfl37.alert(k,'RESERVE_ERROR',jsonb_build_object('sqlstate',SQLSTATE,'message',SQLERRM));
 return 'RESERVE_ERROR';
end$$;

create function nfl37.watch(ts timestamptz default clock_timestamp())
returns void language plpgsql set search_path=pg_catalog,nfl34,nfl36,nfl37 as $$
declare
 local_t timestamp:=ts at time zone 'America/New_York';
 op timestamptz:=(local_t::date + time '11:00') at time zone 'America/New_York';
 k text:='stage-'||to_char(local_t,'YYYY-MM-DD');
 e record;
begin
 if extract(isodow from local_t)<>3 then return; end if;
 if local_t >= op+interval '30 minutes'
    and not exists(select from nfl34.receipts where slot=k and received>=op) then
  perform nfl37.alert(k,'DEADLINE_MISSED','{}'::jsonb);
 elsif local_t >= op+interval '15 minutes'
    and not exists(select from nfl34.receipts where slot=k and received>=op) then
  perform nfl37.alert(k,'RECEIPT_MISSING','{}'::jsonb);
 elsif local_t >= op-interval '15 minutes'
    and not exists(select from nfl36.archive where slot=k)
    and not exists(select from nfl34.cards where slot=k) then
  perform nfl37.alert(k,'PREPARATION_MISSING','{}'::jsonb);
 end if;
 for e in select kind,status from nfl36.events
          where kind ~ '(CORRUPTION|DRILL_PRIMARY_UNAVAILABLE|RESERVE_ERROR|RESERVE_ONLY|ARCHIVE_REJECTED|CARD_REJECTED)'
 loop
  perform nfl37.alert('nfl36-event',e.kind,jsonb_build_object('status',e.status));
 end loop;
exception when others then
 perform nfl37.alert(k,'WATCHDOG_ERROR',jsonb_build_object('sqlstate',SQLSTATE,'message',SQLERRM));
end$$;

-- Send durable alerts. Every alert stays in nfl37.alerts; a 2xx response
-- creates one append-only receipt. Missing webhook or send errors leave the
-- alert unsent and visible for retry.
create function nfl37.flush() returns void language plpgsql set search_path=pg_catalog,nfl37 as $$
declare r record; a record; webhook text; body jsonb; req bigint; hdrs jsonb;
begin
 if not pg_try_advisory_xact_lock(370001) then return; end if;
 for r in select t.id,t.alert_id,n.status_code
          from nfl37.attempts t join net._http_response n on n.id=t.id
          where not exists(select from nfl37.receipts c where c.attempt_id=t.id) loop
  if r.status_code between 200 and 299 then
   insert into nfl37.receipts(attempt_id,status) values(r.id,r.status_code)
   on conflict do nothing;
  end if;
 end loop;
 begin
  select decrypted_secret into strict webhook
  from vault.decrypted_secrets where name='nfl_alert_webhook';
  if webhook !~ '^https://' then raise exception 'invalid webhook'; end if;
 exception when others then
  insert into nfl37.alerts(slot,code,detail) values('nfl37','ALERT_NOT_CONFIGURED',
    '{"vault":"nfl_alert_webhook"}'::jsonb) on conflict (slot,code) do nothing;
  return;
 end;
 for a in select z.id,z.slot,z.code,z.detail from nfl37.alerts z
          where not exists(select from nfl37.attempts t where t.alert_id=z.id) loop
  body:=jsonb_build_object('event','forecastedge.failure',
   'eventId','nfl37-'||a.slot||'-'||a.code,'workflow','NFL Recovery 3.7 private reserve',
   'status',a.code,'slot',a.slot,'detail',a.detail,'generatedAt',clock_timestamp());
  hdrs:=jsonb_build_object('Content-Type','application/json',
   'Idempotency-Key','nfl37-'||a.slot||'-'||a.code);
  begin
   req:=net.http_post(url:=webhook,body:=body,headers:=hdrs,timeout_milliseconds:=10000);
   insert into nfl37.attempts(id,alert_id) values(req,a.id) on conflict do nothing;
  exception when others then
   insert into nfl37.alerts(slot,code,detail) values(a.slot,'ALERT_SEND_FAILED',
    jsonb_build_object('sqlstate',SQLSTATE)) on conflict (slot,code) do nothing;
  end;
 end loop;
exception when others then
 insert into nfl37.alerts(slot,code,detail) values('nfl37','FLUSH_ERROR',
  jsonb_build_object('sqlstate',SQLSTATE,'message',SQLERRM)) on conflict (slot,code) do nothing;
end$$;

revoke all on all tables in schema nfl37 from public, anon, authenticated, service_role;
revoke all on all functions in schema nfl37 from public, anon, authenticated, service_role;

-- Both UTC hours cover EST and EDT; the functions apply the Eastern gate.
select cron.schedule('nfl37-reserve','15-29 15,16 * 1,9-12 3',
 $job$select nfl37.reserve()$job$);
select cron.schedule('nfl37-watch','*/5 14-16 * 1,9-12 3',
 $job$select nfl37.watch()$job$);
select cron.schedule('nfl37-flush','*/2 * * * *',
 $job$select nfl37.flush()$job$);
