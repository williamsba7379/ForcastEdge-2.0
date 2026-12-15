create schema nfl_recovery33;
revoke all on schema nfl_recovery33 from public,anon,authenticated;
create table nfl_recovery33.copies(
  name text primary key,sha text not null, source text not null, sealed timestamptz not null,received timestamptz not null,
  payload bytea not null check(sha=encode(sha256(payload),'hex')),
  copied timestamptz not null default clock_timestamp()
);
alter table nfl_recovery33.copies enable row level security;
revoke all on nfl_recovery33.copies from public,anon,authenticated;
create trigger protect before update or delete or truncate on nfl_recovery33.copies for each statement execute function nfl_stage.fixed();
create function nfl_recovery33.copy_receipts() returns void language sql set search_path='' as $$
insert into nfl_recovery33.copies(name,sha,source,sealed,received,payload)
select r.name,r.sha,r.source,c.sealed,r.received,convert_to(c.card::text,'UTF8') from nfl_stage.receipts32 r join nfl_stage.cards32 c using(name,sha)
where not exists(select from nfl_recovery33.copies b where b.name=r.name) on conflict do nothing;
$$;
revoke all on function nfl_recovery33.copy_receipts() from public,anon,authenticated;
select nfl_recovery33.copy_receipts();
select cron.schedule('nfl33-copy-week15','* 16 16 12 *',$cmd$do $job$begin
if now() >= '2026-12-16 16:40+00' then perform cron.unschedule('nfl33-copy-week15');else perform nfl_recovery33.copy_receipts();end if;end$job$ $cmd$);
