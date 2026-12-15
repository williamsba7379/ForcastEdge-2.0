-- Recovery 3.4 migration 001: make dispatch32 alert and continue.
-- Apply after the Recovery 3.2 schema.sql and dispatch.sql.
-- Purpose: a corrupt archive or a per-card dispatch error must create an alert
-- and must not stop receipts or later alerts for other cards.
create or replace function nfl_stage.dispatch32() returns void language plpgsql set search_path=nfl_stage,pg_catalog as $$
declare t timestamptz:=clock_timestamp(); opening timestamptz:='2026-12-16 16:00+00'; r cards32;
begin
for r in select * from cards32 c where not exists(select from receipts32 i where i.name=c.name) loop
 begin
  if r.sha<>encode(sha256(convert_to(r.card::text,'UTF8')),'hex') then
   insert into alerts values('32','ARCHIVE_CORRUPT',t) on conflict do nothing;
   continue;
  end if;
  if r.name like 'preview-%' and t<opening-interval '1 hour' then
   insert into receipts32 values(r.name,r.sha,'test-only',t) on conflict do nothing;
  elsif r.name='week15' and r.sealed<opening and t>=opening and t<opening+interval '30 minutes' and exists(select from slate_delivery where key='week15-slate-only')
   and (r.card#>'{sourceBoard,games}')=(input32()->'games') and not exists(select from jsonb_array_elements(r.card->'games') e where (e->>'date')::timestamptz<=t) then
   insert into receipts32 values(r.name,r.sha,case when t>=opening+interval '7 minutes' then 'backup' else 'primary' end,t) on conflict do nothing;
  end if;
 exception when others then
  insert into alerts values('32','DISPATCH_FAILED',clock_timestamp()) on conflict do nothing;
 end;
end loop;
if t>=opening-interval '10 minutes' and not exists(select from cards32 where name='week15') then insert into alerts values('32','NO_MODEL_ARCHIVE',t) on conflict do nothing;end if;
if t>=opening+interval '15 minutes' and not exists(select from receipts32 where name='week15') then insert into alerts values('32','NO_MODEL_RECEIPT',t) on conflict do nothing;end if;
end$$;
revoke all on function nfl_stage.dispatch32() from public,anon,authenticated;
