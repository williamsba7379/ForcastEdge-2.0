-- Rollback-only. Run only in isolated staging with Recovery 3.4/3.6 schemas present.
-- Uses a future Wednesday so no live receipts should exist for that slot.
begin;
do $$ declare
 ts timestamptz := '2027-01-06 16:15:00+00';
 op timestamptz := '2027-01-06 16:00:00+00';
 payload bytea;
 card jsonb;
 g jsonb;
 first text;
 result text;
begin
 if extract(isodow from (ts at time zone 'America/New_York'))<>3 then
  raise exception 'fixture must be Wednesday';
 end if;
 card:=jsonb_build_object('season',2026,'week',18,'finals',208,'status','stage',
  'sourceStatus','STAGING_ONLY','wagerPolicy','NO_BET_NO_CALIBRATED_EDGE',
  'qualifiedWagers','[]'::jsonb,'generated','2027-01-06T15:59:00Z','byes','[]'::jsonb,
  'games','[]'::jsonb);
 for i in 1..16 loop
  g:=jsonb_build_object('id',i::text,'date','2027-01-09T18:00:00Z',
   'home','H'||i,'away','A'||i,'models',jsonb_build_object(
    'A',jsonb_build_object('winner','H'||i,'wagerStatus','NO BET'),
    'B',jsonb_build_object('winner','H'||i,'wagerStatus','NO BET'),
    'C',jsonb_build_object('winner','H'||i,'wagerStatus','NO BET'),
    'C-QB',jsonb_build_object('winner','H'||i,'wagerStatus','NO BET')));
  card:=jsonb_set(card,'{games}',(card->'games')||jsonb_build_array(g));
 end loop;
 payload:=convert_to(card::text,'UTF8');
 insert into nfl36.archive(slot,payload,sha,sealed,copied)
  values('stage-2027-01-06',payload,encode(sha256(payload),'hex'),
   '2027-01-06 15:59:30+00','2027-01-06 15:59:40+00');
 result:=nfl37.reserve(ts);
 if result<>'PRIVATE_RESERVE_ONLY_NOT_USER_DELIVERY' then raise exception 'reserve result %',result; end if;
 if not exists(select from nfl37.alerts where slot='stage-2027-01-06'
   and code='PRIVATE_RESERVE_ONLY_NOT_USER_DELIVERY' and (detail->>'userDelivered')='false') then
  raise exception 'missing honest delivery alert';
 end if;
 result:=nfl37.reserve(ts);
 if result<>'ALREADY_INBOX' then raise exception 'duplicate not suppressed: %',result; end if;
 result:=nfl37.reserve(ts+interval '15 minutes');
 if result<>'OUTSIDE_WINDOW' then raise exception 'window gate failed: %',result; end if;
 if (select count(*) from nfl36.inbox where slot='stage-2027-01-06')<>1 then
  raise exception 'inbox count wrong';
 end if;
 raise notice 'PASS reserve alerting and duplicate suppression';
end$$;
rollback;
