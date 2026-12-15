create function nfl_stage.accept32(c jsonb) returns text language plpgsql set search_path=nfl_stage,pg_catalog as $$
declare t timestamptz:=clock_timestamp(); h text:=encode(sha256(convert_to(c::text,'UTF8')),'hex'); n text; g jsonb; m jsonb; b jsonb; gen timestamptz:=(c->>'generated')::timestamptz;
begin
if (c->>'status'='STAGING_PREVIEW' and t<'2026-12-16 15:00+00') then n:='preview-'||h;
elsif (c->>'status'='STAGING_ONLY' and c->'pending'='[]'::jsonb and c->>'finals'='208' and gen>='2026-12-16 15:00+00' and t<'2026-12-16 16:00+00') then n:='week15';
else raise exception 'ineligible card';end if;
if (c->>'wagerPolicy'='NO_BET_NO_CALIBRATED_EDGE' and c->'qualifiedWagers'='[]'::jsonb
and c->>'historyDigest'='4862987959c9aee025c1b107f3e46ebcec411b38823859c12d0eea2a571c1698'
and c->>'week'='15' and c->>'season'='2026' and c->'sourceFrozenAt'='null'::jsonb
and (c->>'observed')::timestamptz between t-interval '15 minutes' and gen and gen<=t
and c#>>'{sourceBoard,observed}'=c->>'observed'
and jsonb_array_length(c->'games')=16 and (select count(distinct e->>'id') from jsonb_array_elements(c->'games') e)=16) is not true then raise exception 'invalid header';end if;
b:=input32();
if (b->'games'=c#>'{sourceBoard,games}' and (b->>'observed')::timestamptz>= (c->>'observed')::timestamptz) is not true then raise exception 'schedule changed';end if;
if n='week15' and (select count(*) from jsonb_array_elements(b->'games') e where e->>'week'='14' and e->>'final'='true' and e->>'state'='post')<>15 then raise exception 'pending'; end if;
for g in select value from jsonb_array_elements(c->'games') loop
 if not exists(select from jsonb_array_elements(b->'games') e where e->>'id'=g->>'id' and e->>'week'='15' and e->>'state'='pre' and e->>'date'=g->>'date' and e#>>'{teams,home,0}'=g->>'home' and e#>>'{teams,away,0}'=g->>'away' and (e->>'date')::timestamptz>t) then raise exception 'matchup';end if;
 if (g->'models' ?& array['A','B','C','C-QB'] and (select count(*) from jsonb_object_keys(g->'models'))=4) is not true then raise exception 'models'; end if;
 for m in select value from jsonb_each(g->'models') loop
 if (m->>'winner' in (g->>'home',g->>'away') and m->>'wagerStatus'='NO BET' and jsonb_typeof(m->'projectedAway')='number' and jsonb_typeof(m->'projectedHome')='number') is not true then raise exception 'model data';end if;end loop;
end loop;
insert into cards32(name,card,sha) values(n,c,h) on conflict do nothing;
if not exists(select from cards32 where name=n and sha=h) then raise exception 'sealed conflict';end if;return h;end$$;
create function nfl_stage.dispatch32() returns void language plpgsql set search_path=nfl_stage,pg_catalog as $$
declare t timestamptz:=clock_timestamp(); opening timestamptz:='2026-12-16 16:00+00'; r cards32;
begin
for r in select * from cards32 c where not exists(select from receipts32 i where i.name=c.name) loop
 if r.sha<>encode(sha256(convert_to(r.card::text,'UTF8')),'hex') then raise exception 'digest';end if;
 if r.name like 'preview-%' and t<opening-interval '1 hour' then
 insert into receipts32 values(r.name,r.sha,'test-only',t) on conflict do nothing;
 elsif r.name='week15' and r.sealed<opening and t>=opening and t<opening+interval '30 minutes' and exists(select from slate_delivery where key='week15-slate-only')
 and (r.card#>'{sourceBoard,games}')=(input32()->'games') and not exists(select from jsonb_array_elements(r.card->'games') e where (e->>'date')::timestamptz<=t) then
 insert into receipts32 values(r.name,r.sha,case when t>=opening+interval '7 minutes' then 'backup' else 'primary' end,t) on conflict do nothing;
 end if;end loop;
 if t>=opening-interval '10 minutes' and not exists(select from cards32 where name='week15') then insert into alerts values('32','NO_MODEL_ARCHIVE',t) on conflict do nothing;end if;
 if t>=opening+interval '15 minutes' and not exists(select from receipts32 where name='week15') then insert into alerts values('32','NO_MODEL_RECEIPT',t) on conflict do nothing;end if;
end$$;
revoke all on function nfl_stage.accept32(jsonb),nfl_stage.dispatch32() from public,anon,authenticated;
create or replace function nfl_stage.tick() returns void language plpgsql set search_path=nfl_stage,pg_catalog as $$
declare t timestamptz:=clock_timestamp(); f record; b jsonb; r runs; localtime_et timestamp:=t at time zone 'America/New_York';
begin
if not pg_try_advisory_xact_lock(310015) then return; end if;
for f in select a.*,n.status_code,n.content from feeds a left join net._http_response n using(id)
 where a.requested>t-interval '30 minutes' and not exists(select from snapshots s where s.id=a.id)
loop
 begin
 if f.status_code is null and t-f.requested<interval '30 seconds' then continue; end if;
 if f.status_code is distinct from 200 then raise exception 'http'; end if;
 b:=f.content::jsonb;
 if (b#>>'{season,year}'='2026' and b#>>'{season,type}'='2' and b#>>'{week,number}'=f.week::text and
 (select count(distinct e->>'id')=case when f.week=15 then 16 else 15 end and count(*)=count(distinct e->>'id')
 and bool_and(coalesce(case when f.week=15 then (e->>'date')::timestamptz>t and e#>>'{status,type,state}'='pre' else true end,false)) from jsonb_array_elements(b->'events') e)
 and (select count(distinct c#>>'{team,id}')=case when f.week=15 then 32 else 30 end from jsonb_array_elements(b->'events') e cross join lateral jsonb_array_elements(e#>'{competitions,0,competitors}') c)) is not true then raise exception 'invalid'; end if;
 insert into snapshots(id,board) values(f.id,b);
 exception when others then insert into alerts values('feed-'||f.id,'FEED_FAILED',clock_timestamp()) on conflict do nothing;
 end;
end loop;
for r in select * from runs x where x.opening<=t and not exists(select from alerts a where a.key=x.key and a.reason='MISSING_ARCHIVE') and not exists(select from inbox i where i.key=x.key)
loop
 if t>=r.deadline or r.sha is null then
 insert into alerts values(r.key,case when t>=r.deadline then 'DEADLINE_MISSED' else 'MISSING_ARCHIVE' end,t) on conflict do nothing;
 elsif not r.skip_primary or t>=r.backup then
 insert into inbox select r.key,a.sha,case when t>=r.backup then 'backup' else 'primary' end,clock_timestamp()
 from archives a where a.sha=r.sha and a.sha=encode(sha256(a.payload),'hex') and clock_timestamp()<r.deadline on conflict do nothing;
 end if;
end loop;
perform deliver_slate(); perform dispatch32();
if localtime_et::date=date '2026-12-16' and localtime_et::time between '10:00' and '11:31' then
 if extract(minute from localtime_et) in (0,7,15,30,37,45,55) and not exists(select from feeds where requested>t-interval '50 seconds') then perform probe(); end if;
 if localtime_et::time>='10:45' and (select count(distinct week) from snapshots join feeds using(id) where captured>t-interval '14 minutes' and (week=15 or not exists(select from jsonb_array_elements(board->'events') e where e#>>'{status,type,completed}' is distinct from 'true')))<>2 then
 insert into alerts values('week15','STALE_OR_PENDING_FEED',t) on conflict do nothing; end if;
end if;
end$$;
revoke all on all functions in schema nfl_stage from public,anon,authenticated;

