-- ForecastEdge 4.6: additive staging-only guards. No existing rows or grants changed.
-- Prospective verified evidence must be received by the DB before the freeze.
-- Historical Week 15 staging is explicitly separated from prospective publication.
create function bfo_research26.guard46_job() returns trigger language plpgsql set search_path=pg_catalog,bfo_research26 as $$
declare expected timestamptz; earliest timestamptz; stage boolean;
begin
 if jsonb_typeof(new.spec) is distinct from 'object' or new.spec->'research_only' is distinct from 'true'::jsonb or new.spec->>'wager' is distinct from 'NO BET'
 or new.spec->'season' is distinct from to_jsonb(new.season) or new.spec->'week' is distinct from to_jsonb(new.week)
 or new.spec->>'slot' is distinct from new.slot then raise exception 'G46_JOB_INVALID' using errcode='22023'; end if;
 stage := new.season=2026 and new.week=15 and new.spec->'staging_only'='true'::jsonb and new.slot like 'u44stage-delivery-w15-%' and new.spec#>>'{evidence,mode}'='committed_authentic_staging';
 expected := case new.week when 16 then '2026-12-23 16:00:00+00'::timestamptz when 17 then '2026-12-30 16:00:00+00'::timestamptz when 18 then '2027-01-06 16:00:00+00'::timestamptz end;
 if stage is not true and (new.season is distinct from 2026 or expected is null or new.freeze_at is distinct from expected or new.spec->'staging_only'='true'::jsonb) then raise exception 'G46_WRONG_FREEZE' using errcode='22023'; end if;
 if jsonb_typeof(new.spec->'kickoffs') is distinct from 'array' then raise exception 'G46_SCHEDULE_INVALID' using errcode='22023'; end if;
 if jsonb_array_length(new.spec->'kickoffs')=0 or exists(select 1 from jsonb_array_elements(new.spec->'kickoffs') x where jsonb_typeof(x) is distinct from 'string' or (x#>>'{}') !~ '(Z|[+-][0-9]{2}:[0-9]{2})$') then raise exception 'G46_SCHEDULE_INVALID' using errcode='22023'; end if;
 select min(x::timestamptz) into earliest from jsonb_array_elements_text(new.spec->'kickoffs') x;
 if earliest is null or earliest <= new.freeze_at or new.earliest_kickoff_at is distinct from earliest or new.deadline_at is distinct from least(new.freeze_at+interval '30 minutes',earliest) or (new.spec->>'freeze_utc')::timestamptz is distinct from new.freeze_at or (new.spec->>'deadline_utc')::timestamptz is distinct from new.deadline_at then raise exception 'G46_SCHEDULE_INVALID' using errcode='22023'; end if;
 if stage is not true and clock_timestamp() >= new.freeze_at then raise exception 'G46_JOB_LATE' using errcode='22023'; end if;
 return new;
end $$;
create function bfo_research26.guard46_evidence() returns trigger language plpgsql set search_path=pg_catalog,bfo_research26 as $$
declare j bfo_research26.jobs%rowtype; cutoff timestamptz; stage boolean;
begin
 select * into strict j from bfo_research26.jobs where id=new.job_id;
 stage := j.week=15 and j.spec->'staging_only'='true'::jsonb and j.slot like 'u44stage-delivery-w15-%';
 cutoff := case when stage is true then '2026-12-16 16:00:00+00'::timestamptz else j.freeze_at end;
 if new.status is null or new.status not in ('VERIFIED','REJECTED_LATE','REJECTED_UNVERIFIED') or new.kind is null or new.kind not in ('OFFICIAL_TEAM_PAGE','NFLVERSE_FILE','WEATHER_ARCHIVE','MANIFEST','SOURCE_METADATA') or new.retrieved_at is null or new.retrieved_at>clock_timestamp() or new.sha256 is null or new.sha256 !~ '^[0-9a-f]{64}$' or new.bytes is null or new.bytes<=0 or new.url is null or new.url !~ '^https://' then raise exception 'G46_EVIDENCE_INVALID' using errcode='22023'; end if;
 if new.raw_text is not null and (new.sha256 is distinct from encode(sha256(convert_to(new.raw_text,'UTF8')),'hex') or new.bytes is distinct from octet_length(convert_to(new.raw_text,'UTF8'))::bigint) then raise exception 'G46_EVIDENCE_HASH' using errcode='22023'; end if;
 if new.status='VERIFIED' then
  if new.pre_freeze is not true or (new.published_at is not null and (new.published_at>=cutoff or new.published_at>new.retrieved_at)) or (new.kind='OFFICIAL_TEAM_PAGE' and new.published_at is null) then raise exception 'G46_EVIDENCE_LATE' using errcode='22023'; end if;
  if stage is not true and (new.retrieved_at>=cutoff or clock_timestamp()>=cutoff) then raise exception 'G46_EVIDENCE_LATE' using errcode='22023'; end if;
  if stage is not true and new.kind='OFFICIAL_TEAM_PAGE' and new.raw_text is null then raise exception 'G46_EVIDENCE_RAW_REQUIRED' using errcode='22023'; end if;
 end if;
 return new;
end $$;
create function bfo_research26.guard46_card() returns trigger language plpgsql set search_path=pg_catalog,bfo_research26 as $$
declare j bfo_research26.jobs%rowtype; c jsonb; stage boolean; n integer;
begin
 select * into strict j from bfo_research26.jobs where id=new.job_id;
 c:=new.card; stage := j.week=15 and j.spec->'staging_only'='true'::jsonb and j.slot like 'u44stage-delivery-w15-%';
 if jsonb_typeof(c) is distinct from 'object' or c->'research_only' is distinct from 'true'::jsonb or c->>'wager' is distinct from 'NO BET' or c->>'bet' is distinct from 'NO BET' or c->>'status' is distinct from 'RESEARCH_ONLY' or c->>'slot' is distinct from j.slot or c->'season' is distinct from to_jsonb(j.season) or c->'week' is distinct from to_jsonb(j.week) or c#>'{evidence,official_verified}' is distinct from 'true'::jsonb or c#>'{evidence,input_verified}' is distinct from 'true'::jsonb or c->'production_changes' is distinct from 'false'::jsonb or c->'hypothetical_qb_applied' is distinct from 'false'::jsonb then raise exception 'G46_CARD_INVALID' using errcode='22023'; end if;
 if (stage is true and c->'staging_only' is distinct from 'true'::jsonb) or (stage is not true and c->'staging_only'='true'::jsonb) then raise exception 'G46_CARD_INVALID' using errcode='22023'; end if;
 if jsonb_typeof(c->'games') is distinct from 'array' then raise exception 'G46_CARD_INVALID' using errcode='22023'; end if;
 n:=jsonb_array_length(c->'games');
 if n=0 or n<>jsonb_array_length(j.spec->'kickoffs') or c->'count' is distinct from to_jsonb(n) or c->'selected_count' is distinct from to_jsonb(n) or c->'blocked_count' is distinct from '0'::jsonb or exists(select 1 from jsonb_array_elements(c->'games') g where jsonb_typeof(g) is distinct from 'object' or g->>'game_id' is null or g->>'selected_status' is distinct from 'RESEARCH_ONLY' or g->>'selected_winner' is null or g->>'wager' is distinct from 'NO BET') or (select count(distinct g->>'game_id') from jsonb_array_elements(c->'games') g)<>n then raise exception 'G46_CARD_INVALID' using errcode='22023'; end if;
 if not exists(select 1 from bfo_research26.evidence e where e.job_id=j.id and e.status='VERIFIED' and e.pre_freeze is true and (stage is true or e.created_at<j.freeze_at)) then raise exception 'G46_CARD_EVIDENCE_MISSING' using errcode='22023'; end if;
 if clock_timestamp()>=least(j.deadline_at,j.earliest_kickoff_at,j.freeze_at+interval '30 minutes') then raise exception 'G46_CARD_LATE' using errcode='22023'; end if;
 return new;
end $$;
revoke all on function bfo_research26.guard46_job(),bfo_research26.guard46_evidence(),bfo_research26.guard46_card() from public,anon,authenticated,service_role,bfo_research_worker,bfo_research_enqueuer;
create trigger guard46_job before insert on bfo_research26.jobs for each row execute function bfo_research26.guard46_job();
create trigger guard46_evidence before insert on bfo_research26.evidence for each row execute function bfo_research26.guard46_evidence();
create trigger guard46_card before insert on bfo_research26.archive_cards for each row execute function bfo_research26.guard46_card();
