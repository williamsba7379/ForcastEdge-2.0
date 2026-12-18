do $test$
declare f timestamptz:='2026-12-23 16:00:00+00'; d timestamptz:=f+interval '30 minutes'; k timestamptz:=f+interval '1 day'; s text:='g46-regression-rollback'; spec jsonb; j uuid; r jsonb; n int:=0; bad jsonb; card jsonb; raw text:='regression only'; h text:=encode(sha256(convert_to(raw,'UTF8')),'hex');
begin
 spec:=jsonb_build_object('research_only',true,'wager','NO BET','season',2026,'week',16,'slot',s,'freeze_utc',f,'deadline_utc',d,'kickoffs',jsonb_build_array(k));
 begin
  foreach bad in array array[spec-'wager',spec-'research_only',spec||'{"research_only":"true"}'::jsonb,spec||'{"wager":"BET"}'::jsonb,spec-'kickoffs',spec-'slot'] loop
   begin perform bfo_research26.enqueue_research_job(s,2026,16,s,f,d,k,bad); raise exception 'unexpected acceptance'; exception when sqlstate '22023' then n:=n+1; end;
  end loop;
  begin perform bfo_research26.enqueue_research_job(s,2026,16,s,f+interval '1 minute',d,k,spec); raise exception 'unexpected wrong freeze'; exception when sqlstate '22023' then n:=n+1; end;
  begin perform bfo_research26.enqueue_research_job(s,2026,16,s,f,d-interval '1 minute',k,spec); raise exception 'unexpected wrong deadline'; exception when sqlstate '22023' then n:=n+1; end;
  r:=bfo_research26.enqueue_research_job(s,2026,16,s,f,d,k,spec); j:=(r->>'id')::uuid; if j is null then raise exception 'valid job failed'; end if; n:=n+1;
  r:=bfo_research26.enqueue_research_job(s,2026,16,s,f,d,k,spec); if r->'duplicate' is distinct from 'true'::jsonb then raise exception 'duplicate failed'; end if; n:=n+1;
  begin perform bfo_research26.record_research_evidence(j,'bad-hash','test','https://example.invalid','OFFICIAL_TEAM_PAGE',clock_timestamp()-interval '1 second',clock_timestamp()-interval '2 seconds',repeat('0',64),length(raw),'VERIFIED',true,raw,'{}'); raise exception 'unexpected hash acceptance'; exception when sqlstate '22023' then n:=n+1; end;
  begin perform bfo_research26.record_research_evidence(j,'bad-time','test','https://example.invalid','OFFICIAL_TEAM_PAGE',clock_timestamp()-interval '1 second',f,h,length(raw),'VERIFIED',true,raw,'{}'); raise exception 'unexpected late acceptance'; exception when sqlstate '22023' then n:=n+1; end;
  begin perform bfo_research26.record_research_evidence(j,'bad-raw','test','https://example.invalid','OFFICIAL_TEAM_PAGE',clock_timestamp()-interval '1 second',clock_timestamp()-interval '2 seconds',h,length(raw),'VERIFIED',true,null,'{}'); raise exception 'unexpected missing raw acceptance'; exception when sqlstate '22023' then n:=n+1; end;
  r:=bfo_research26.record_research_evidence(j,'valid','test','https://example.invalid','OFFICIAL_TEAM_PAGE',clock_timestamp()-interval '1 second',clock_timestamp()-interval '2 seconds',h,length(raw),'VERIFIED',true,raw,'{}'); if r->>'id' is null then raise exception 'valid evidence failed'; end if; n:=n+1;
  card:=jsonb_build_object('research_only',true,'wager','NO BET','bet','NO BET','status','RESEARCH_ONLY','slot',s,'season',2026,'week',16,'production_changes',false,'hypothetical_qb_applied',false,'evidence',jsonb_build_object('official_verified',true,'input_verified',true),'count',1,'selected_count',1,'blocked_count',0,'games',jsonb_build_array(jsonb_build_object('game_id','test','selected_status','RESEARCH_ONLY','selected_winner','HOME','wager','NO BET')));
  foreach bad in array array[card-'wager',card-'research_only',card-'evidence',card||'{"blocked_count":1}'::jsonb,card||'{"games":[{"game_id":"test","selected_status":"RESEARCH_ONLY","selected_winner":"HOME"}]}'::jsonb] loop
   begin insert into bfo_research26.archive_cards(id,job_id,season,week,slot,idempotency_key,card_text,card,card_sha256,freeze_at,deadline_at,sealed_at,key_id) values(gen_random_uuid(),j,2026,16,s,s,bad::text,bad,encode(sha256(convert_to(bad::text,'UTF8')),'hex'),f,d,f,'regression'); raise exception 'unexpected card acceptance'; exception when sqlstate '22023' then n:=n+1; end;
  end loop;
  raise exception using errcode='ZX046',message='rollback regression';
 exception when sqlstate 'ZX046' then null; end;
 if n<>19 then raise exception 'expected 19 got %',n; end if;
 if exists(select 1 from bfo_research26.jobs where slot=s) then raise exception 'rollback failed'; end if;
 raise notice '19 regression assertions passed; all test rows rolled back';
end $test$;