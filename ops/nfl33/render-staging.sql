-- Applied only to private staging. Set the endpoint to the verified service before installation.
create table nfl_stage.render33_requests(
 id bigint primary key, nonce uuid unique not null, mode text not null check(mode in ('preview','stage')),
 submitted timestamptz not null default clock_timestamp());
create table nfl_stage.render33_results(
 id bigint primary key references nfl_stage.render33_requests, checked timestamptz not null default clock_timestamp(),
 result text not null, sha text, revision text);
alter table nfl_stage.render33_requests enable row level security;
alter table nfl_stage.render33_results enable row level security;
revoke all on nfl_stage.render33_requests,nfl_stage.render33_results from public, anon, authenticated;
create trigger protect before update or delete or truncate on nfl_stage.render33_requests for each statement execute function nfl_stage.fixed();
create trigger protect before update or delete or truncate on nfl_stage.render33_results for each statement execute function nfl_stage.fixed();
create function nfl_stage.render33(mode_in text, min_observed timestamptz) returns void language plpgsql set search_path=nfl_stage,pg_catalog as $$
declare t timestamptz:=clock_timestamp(); req jsonb; b jsonb; keytext text; token uuid:=gen_random_uuid(); request_id bigint; sig text; r record; resp jsonb; h text; outcome text;
begin
 if not pg_try_advisory_xact_lock(330015) then return;end if;
 if mode_in='preview' then
  if t>='2026-12-16 15:00+00' then return;end if;
 elsif mode_in='stage' then
  if t<'2026-12-16 15:00+00' or t>='2026-12-16 16:00+00' then return;end if;
 else raise exception 'unknown mode';end if;
 for r in select a.*,n.status_code,n.content,n.error_msg from render33_requests a left join net._http_response n using(id) where a.mode=mode_in and a.submitted>=min_observed and not exists(select from render33_results o where o.id=a.id) loop
  if r.status_code is null and r.error_msg is null and r.submitted>t-interval '155 seconds' then return; end if;
  h:=null;resp:=null;outcome:=coalesce(r.status_code::text,'timeout');
  if r.status_code=200 then
   begin
    resp:=r.content::jsonb;
    if (resp->>'nonce'=r.nonce::text and resp->>'revision'='1e1d211848b4dc8d884f38c07bddd14f6576c158' and
     resp#>>'{card,status}'=case when mode_in='preview' then 'STAGING_PREVIEW' else 'STAGING_ONLY' end
     and resp#>>'{card,finals}'='208' and resp#>'{card,pending}'='[]'::jsonb) is not true then raise exception 'identity';end if;
    h:=accept32(resp->'card'); outcome:='accepted';
   exception when others then outcome:='rejected-'||sqlstate;h:=null;end;
  end if;
  insert into render33_results(id,result,sha,revision) values(r.id,outcome,h,resp->>'revision');
  if h is not null then return; end if;
 end loop;
 if mode_in='stage' and exists(select from cards32 where name='week15') then return;end if;
 if exists(select from render33_requests a join render33_results o using(id) where a.mode=mode_in and a.submitted>=min_observed and o.sha is not null) then return;end if;
 if (select count(*) from render33_requests where mode=mode_in and submitted>=min_observed)>=4 then
 insert into alerts values('render33-'||mode_in,'RETRIES_EXHAUSTED',t) on conflict do nothing;return;end if;
 if exists(select from render33_requests where mode=mode_in and submitted>t-interval '30 seconds') then return;end if;
 b:=input32();
 if ( (b->>'observed')::timestamptz>=greatest(min_observed,t-interval '10 minutes') and jsonb_array_length(b->'games')=31 ) is not true then return;end if;
 select decrypted_secret into strict keytext from vault.decrypted_secrets where name='nfl33_hmac';
 req:=jsonb_build_object('nonce',token,'issued',floor(extract(epoch from t))::bigint,'board',b,'mode',mode_in,'history',(select encode(payload,'base64') from runtime32 where name='history13'));
 sig:=encode(extensions.hmac(convert_to(req::text,'UTF8'),convert_to(keytext,'UTF8'),'sha256'),'hex');
 request_id:=net.http_post(url:='https://replace-with-verified-host.invalid/week15',body:=req,headers:=jsonb_build_object('Content-Type','application/json','X-Stage-Signature',sig),timeout_milliseconds:=125000);
 insert into render33_requests(id,nonce,mode) values(request_id,token,mode_in);
end$$;
revoke all on function nfl_stage.render33(text,timestamptz) from public,anon,authenticated;
select cron.schedule('nfl33-week15-render','17-59 15 16 12 *',$schedule$
do $job$begin
if now()>='2026-12-16 15:59+00' then
 perform cron.unschedule('nfl33-week15-render');
elsif now()>='2026-12-16 15:17+00' then
 perform nfl_stage.render33('stage','2026-12-16 15:15+00'::timestamptz);
end if;
end$job$ $schedule$);
