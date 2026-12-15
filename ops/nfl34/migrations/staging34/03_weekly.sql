-- Isolated staging only. 
create function nfl34.weekly(route text) returns void language plpgsql set search_path=nfl34,pg_catalog as $$
declare t timestamptz:=clock_timestamp();local_t timestamp:=t at time zone 'America/New_York';opening timestamptz; k text;
begin
 if extract(isodow from local_t)<>3 or extract(month from local_t) not in (9,10,11,12,1) then return;end if;
 if extract(month from local_t)=1 and extract(day from local_t)>12 then return;end if;
 opening:=(local_t::date+time '11:00') at time zone 'America/New_York';
 k:='stage-'||to_char(local_t,'YYYY-MM-DD');
 if route='prepare' and t>=opening-interval '43 minutes' and t<opening then perform process(k,'stage',opening);
 elsif route='primary' and t>=opening and t<opening+interval '7 minutes' then perform publish(k,opening,'primary');
 elsif route='backup' and t>=opening+interval '7 minutes' and t<opening+interval '30 minutes' then perform publish(k,opening,'backup');
 elsif route='verify' and t>=opening-interval '15 minutes' and t<opening+interval '35 minutes' then
 if exists(select from calls join results using(id) where slot=k and status='NO_SLATE') then return; end if;
 if not exists(select from cards where slot=k) then insert into outbox(slot,reason) values(k,'PREPARATION_MISSING') on conflict do nothing;end if;
 if exists(select from cards where slot=k and sha<>encode(sha256(convert_to(card::text,'UTF8')),'hex')) then insert into outbox(slot,reason) values(k,'ARCHIVE_CORRUPT') on conflict do nothing;end if;
 if t>=opening+interval '15 minutes' and not exists(select from receipts join cards using(slot,sha) where slot=k and received>=opening and received<least(kickoff,opening+interval '30 minutes')) then
 insert into outbox(slot,reason) values(k,'DELIVERY_UNVERIFIED') on conflict do nothing;end if;
 end if;
exception when others then insert into outbox(slot,reason) values(k,'JOB_FAILED_'||route) on conflict do nothing;
end$$;
revoke all on function nfl34.weekly(text) from public,anon,authenticated;
select cron.schedule('nfl34-prepare','17-59 14,15 * 1,9-12 3',$job$select nfl34.weekly('prepare')$job$);
select cron.schedule('nfl34-primary','0-6 15,16 * 1,9-12 3',$job$select nfl34.weekly('primary')$job$);
select cron.schedule('nfl34-backup','7-29 15,16 * 1,9-12 3',$job$select nfl34.weekly('backup')$job$);
select cron.schedule('nfl34-verify','0,7,15,29,30,45,55 14-16 * 1,9-12 3',$job$select nfl34.weekly('verify')$job$);
