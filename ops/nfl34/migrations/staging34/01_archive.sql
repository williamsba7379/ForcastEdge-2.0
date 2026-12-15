-- Isolated staging only. Vault entries nfl34_hmac, nfl34_endpoint and nfl34_revision required.
create schema nfl34;
revoke all on schema nfl34 from public,anon,authenticated;
create table nfl34.calls(id bigint primary key,slot text,nonce uuid unique,mode text,at_time timestamptz default clock_timestamp());
create table nfl34.results(id bigint primary key,status text,at_time timestamptz default clock_timestamp());
create table nfl34.cards(slot text primary key,card jsonb not null,sha text not null check(sha=encode(sha256(convert_to(card::text,'UTF8')),'hex')),sealed timestamptz not null,kickoff timestamptz not null);
create table nfl34.receipts(slot text primary key references nfl34.cards,sha text,source text,received timestamptz);
create table nfl34.outbox(slot text,reason text,created timestamptz default clock_timestamp(),primary key(slot,reason));
create table nfl34.drills(slot text primary key,started timestamptz default clock_timestamp());
create function nfl34.immutable() returns trigger language plpgsql as $$begin raise exception 'append only'; end$$;
do $$declare n text;begin foreach n in array array['calls','results','cards','receipts','outbox','drills'] loop
execute format('alter table nfl34.%I enable row level security',n);
execute format('create trigger protect before delete or update or truncate on nfl34.%I for each statement execute function nfl34.immutable()',n);
end loop;end$$;
revoke all on all tables in schema nfl34 from public,anon,authenticated;
create function nfl34.send_request(k text,m text) returns void language plpgsql set search_path=nfl34,pg_catalog as $$
declare u uuid:=gen_random_uuid();v text; req jsonb;sig text;i bigint;endpoint text;
begin
select decrypted_secret into strict v from vault.decrypted_secrets where name='nfl34_hmac';
select decrypted_secret into strict endpoint from vault.decrypted_secrets where name='nfl34_endpoint';
if length(v)<32 or endpoint !~ '^https://forecastedge-nfl-34-staging[.]onrender[.]com/weekly$' then raise exception 'config';end if;
req:=jsonb_build_object('mode',m,'nonce',u,'issued',floor(extract(epoch from clock_timestamp()))::bigint);
sig:=encode(extensions.hmac(convert_to(req::text,'UTF8'),convert_to(v,'UTF8'),'sha256'),'hex');
i:=net.http_post(url:=endpoint,body:=req,headers:=jsonb_build_object('Content-Type','application/json','X-Stage-Signature',sig),timeout_milliseconds:=125000);
insert into calls(id,slot,nonce,mode) values(i,k,u,m);
exception when others then insert into outbox(slot,reason) values(k,'WORKER_ERROR') on conflict do nothing;end$$;
create function nfl34.process(k text,m text,cutoff timestamptz) returns void language plpgsql set search_path=nfl34,pg_catalog as $$
declare r record;resp jsonb;c jsonb;g jsonb;p jsonb; h text; kick timestamptz;rev text;t timestamptz:=clock_timestamp();outcome text;
begin
if not pg_try_advisory_xact_lock(hashtextextended(k,34)) then return;end if;
select decrypted_secret into strict rev from vault.decrypted_secrets where name='nfl34_revision';
for r in select a.*,n.status_code,n.content,n.error_msg from calls a left join net._http_response n using(id) where a.slot=k and not exists(select from results z where z.id=a.id) loop
 if r.status_code is null and r.error_msg is null and t-r.at_time<interval '145 seconds' then return;end if;
 begin
 if r.status_code is distinct from 200 then raise exception 'transport';end if;
 resp:=r.content::jsonb;c:=resp->'card';
 if (resp->>'revision'=rev and resp->>'nonce'=r.nonce::text and rev~'^[0-9a-f]{40}$') is not true then raise exception 'identity';end if;
 if c->>'status'='NO_SLATE' then insert into results values(r.id,'NO_SLATE',t);return;end if;
 if (m=r.mode and m in ('stage','preview') and c->>'status'=m and c->>'wagerPolicy'='NO_BET_NO_CALIBRATED_EDGE' and c->'qualifiedWagers'='[]'::jsonb
 and c->'sourceFrozenAt'='null'::jsonb and (c->>'generated')::timestamptz between r.at_time-interval '5 seconds' and t+interval '5 seconds'
 and jsonb_array_length(c->'games') between 10 and 16 and jsonb_array_length(c->'games')*2+jsonb_array_length(c->'byes')=32
 and (select count(distinct e->>'id') from jsonb_array_elements(c->'games') e)=jsonb_array_length(c->'games')
 and (select count(distinct team) from (select e->>s team from jsonb_array_elements(c->'games') e cross join unnest(array['home','away']) s union all select jsonb_array_elements_text(c->'byes')) teams)=32
 and (c->>'week')::int between 1 and 18 and (c->>'season')::int=extract(year from (cutoff at time zone 'America/New_York')-interval '2 months')
 and (c->>'finals')::int>0) is not true then raise exception 'header';end if;
 if (cutoff at time zone 'America/New_York')::date=date '2026-12-16' and (c->>'week'<>'15' or c->>'finals'<>'208' or jsonb_array_length(c->'games')<>16) then raise exception 'week15';end if;
 kick:=null;
 for g in select value from jsonb_array_elements(c->'games') loop
 if ((g->>'date')::timestamptz>t and (g->>'date')::timestamptz<cutoff+interval '7 days' and g->'models' ?& array['A','B','C','C-QB'] and (select count(*) from jsonb_object_keys(g->'models'))=4) is not true then raise exception 'coverage';end if;
 kick:=least(kick,(g->>'date')::timestamptz);
 for p in select value from jsonb_each(g->'models') loop
 if (p->>'wagerStatus'='NO BET' and jsonb_typeof(p->'projectedHome')='number' and jsonb_typeof(p->'projectedAway')='number' and
 ((p->>'winner'=g->>'home' and (p->>'projectedHome')::numeric>(p->>'projectedAway')::numeric) or (p->>'winner'=g->>'away' and (p->>'projectedAway')::numeric>(p->>'projectedHome')::numeric))) is not true then raise exception 'model';end if;
 end loop;end loop;
 h:=encode(sha256(convert_to(c::text,'UTF8')),'hex');
 if clock_timestamp()>=least(cutoff,kick) then raise exception 'late';end if;
 insert into cards values(k,c,h,clock_timestamp(),kick) on conflict do nothing;
 outcome:='ACCEPTED';
 exception when others then
 outcome:=case when r.status_code is distinct from 200 then 'HTTP_'||coalesce(r.status_code::text,'TIMEOUT') else 'CARD_REJECTED_'||sqlstate end;
 insert into outbox(slot,reason) values(k,outcome) on conflict do nothing;end;
 insert into results values(r.id,outcome,clock_timestamp());
end loop;
if exists(select from cards where slot=k) or exists(select from calls join results using(id) where slot=k and status='NO_SLATE') or t>=cutoff then return;end if;
if (select count(*) from calls where slot=k)<(case when m='fault' then 1 else 4 end) then perform send_request(k,m);else insert into outbox(slot,reason) values(k,'RETRIES_EXHAUSTED') on conflict do nothing;end if;
exception when others then insert into outbox(slot,reason) values(k,'WORKER_ERROR') on conflict do nothing;end$$;
revoke all on all functions in schema nfl34 from public,anon,authenticated;
