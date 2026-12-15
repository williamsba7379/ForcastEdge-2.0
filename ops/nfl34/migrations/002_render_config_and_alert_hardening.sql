-- Recovery 3.4 migration 002: remove the placeholder worker URL and hardcoded
-- revision from render33. Read configuration from Supabase Vault secrets:
--   nfl33_endpoint  = full https URL, for example https://host.example/week15
--   nfl33_revision  = exact Render git commit SHA expected in the response
--   nfl33_hmac      = shared HMAC key (at least 32 characters)
-- Purpose: configuration, network and card errors must create an alert instead
-- of disappearing or rolling back the alert insert.
create or replace function nfl_stage.render33(mode_in text, min_observed timestamptz) returns void language plpgsql set search_path=nfl_stage,pg_catalog as $$
declare t timestamptz:=clock_timestamp(); req jsonb; b jsonb; keytext text; endpoint text; expected_rev text;
 token uuid:=gen_random_uuid(); request_id bigint; sig text; r record; resp jsonb; h text; outcome text;
begin
 begin
  if not pg_try_advisory_xact_lock(330015) then return;end if;
  if mode_in='preview' then
   if t>='2026-12-16 15:00+00' then return;end if;
  elsif mode_in='stage' then
   if t<'2026-12-16 15:00+00' or t>='2026-12-16 16:00+00' then return;end if;
  else raise exception 'unknown mode';end if;
  select decrypted_secret into endpoint from vault.decrypted_secrets where name='nfl33_endpoint';
  select decrypted_secret into keytext from vault.decrypted_secrets where name='nfl33_hmac';
  select decrypted_secret into expected_rev from vault.decrypted_secrets where name='nfl33_revision';
  if endpoint is null or endpoint !~ '^https://' or keytext is null or length(keytext)<32 or expected_rev is null or expected_rev !~ '^[0-9a-f]{40}$' then
   raise exception 'configuration'; end if;
  for r in select a.*,n.status_code,n.content,n.error_msg from render33_requests a left join net._http_response n using(id) where a.mode=mode_in and a.submitted>=min_observed and not exists(select from render33_results o where o.id=a.id) loop
   if r.status_code is null and r.error_msg is null and r.submitted>t-interval '155 seconds' then return; end if;
   h:=null;resp:=null;outcome:=coalesce(r.status_code::text,'timeout');
   if r.status_code=200 then
    begin
     resp:=r.content::jsonb;
     if (resp->>'nonce'=r.nonce::text and resp->>'revision'=expected_rev and
      resp#>>'{card,status}'=case when mode_in='preview' then 'STAGING_PREVIEW' else 'STAGING_ONLY' end
      and resp#>>'{card,finals}'='208' and resp#>'{card,pending}'='[]'::jsonb) is not true then raise exception 'identity';end if;
     h:=accept32(resp->'card'); outcome:='accepted';
    exception when others then
     outcome:='rejected-'||sqlstate;h:=null;
     insert into alerts values('render33-'||mode_in,'CARD_REJECTED_'||sqlstate,t) on conflict do nothing;
    end;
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
  req:=jsonb_build_object('nonce',token,'issued',floor(extract(epoch from t))::bigint,'board',b,'mode',mode_in,'history',(select encode(payload,'base64') from runtime32 where name='history13'));
  sig:=encode(extensions.hmac(convert_to(req::text,'UTF8'),convert_to(keytext,'UTF8'),'sha256'),'hex');
  request_id:=net.http_post(url:=endpoint,body:=req,headers:=jsonb_build_object('Content-Type','application/json','X-Stage-Signature',sig),timeout_milliseconds:=125000);
  insert into render33_requests(id,nonce,mode) values(request_id,token,mode_in);
 exception when others then
  insert into alerts values('render33-'||coalesce(mode_in,'unknown'),'WORKER_ERROR',clock_timestamp()) on conflict do nothing;
  return;
 end;
end$$;
revoke all on function nfl_stage.render33(text,timestamptz) from public,anon,authenticated;
