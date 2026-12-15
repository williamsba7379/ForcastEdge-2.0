-- Isolated staging only. 
begin;
create temp table events(k text,route text,opening timestamptz);
create temp table outbox(slot text,reason text);
create function pg_temp.process(text,text,timestamptz) returns void language sql as $$insert into events values($1,$2,$3)$$;
create function pg_temp.publish(text,timestamptz,text) returns void language sql as $$insert into events values($1,$3,$2)$$;
create function pg_temp.weekly(route text, ts timestamptz) returns void language plpgsql set search_path=pg_temp,pg_catalog as $$
declare t timestamptz:=ts;local_t timestamp:=t at time zone 'America/New_York';opening timestamptz; k text;
begin
 if extract(isodow from local_t)<>3 or extract(month from local_t) not in (9,10,11,12,1) then return;end if;
 if extract(month from local_t)=1 and extract(day from local_t)>12 then return;end if;
 opening:=(local_t::date+time '11:00') at time zone 'America/New_York';
 k:='stage-'||to_char(local_t,'YYYY-MM-DD');
 if route='prepare' and t>=opening-interval '43 minutes' and t<opening then perform pg_temp.process(k,'stage',opening);
 elsif route='primary' and t>=opening and t<opening+interval '7 minutes' then perform pg_temp.publish(k,opening,'primary');
 elsif route='backup' and t>=opening+interval '7 minutes' and t<opening+interval '30 minutes' then perform pg_temp.publish(k,opening,'backup');
 elsif route='verify' and t>=opening-interval '15 minutes' and t<opening+interval '35 minutes' then
 if exists(select from calls join results using(id) where slot=k and status='NO_SLATE') then return; end if;
 if not exists(select from cards where slot=k) then insert into outbox(slot,reason) values(k,'PREPARATION_MISSING') on conflict do nothing;end if;
 if exists(select from cards where slot=k and sha<>encode(sha256(convert_to(card::text,'UTF8')),'hex')) then insert into outbox(slot,reason) values(k,'ARCHIVE_CORRUPT') on conflict do nothing;end if;
 if t>=opening+interval '15 minutes' and not exists(select from receipts join cards using(slot,sha) where slot=k and received>=opening and received<least(kickoff,opening+interval '30 minutes')) then
 insert into outbox(slot,reason) values(k,'DELIVERY_UNVERIFIED') on conflict do nothing;end if;
 end if;
exception when others then insert into outbox(slot,reason) values(k,'JOB_FAILED_'||route) on conflict do nothing;
end$$;

do $$declare d timestamptz;begin foreach d in array array['2026-12-16 16:00Z'::timestamptz,'2026-09-16 15:00Z'::timestamptz,'2026-12-17 16:00Z'::timestamptz] loop
perform pg_temp.weekly('prepare',d-interval '43 minutes');
perform pg_temp.weekly('primary',d);
perform pg_temp.weekly('backup',d+interval '6 minutes');
perform pg_temp.weekly('backup',d+interval '7 minutes');
perform pg_temp.weekly('backup',d+interval '30 minutes');
end loop;end$$;
select (select json_agg(events) from events) events,(select count(*) from outbox) errors;
rollback;
