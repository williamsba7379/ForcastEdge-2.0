-- Requires the isolated 3.1 staging database with nfl_stage.fixed().
create table nfl_stage.runtime32(name text primary key, payload bytea not null, sha text generated always as (encode(sha256(payload),'hex')) stored);
create table nfl_stage.cards32(name text primary key, card jsonb not null, sha text not null check(sha=encode(sha256(convert_to(card::text,'UTF8')),'hex')), sealed timestamptz default clock_timestamp() not null);
create table nfl_stage.receipts32(name text primary key references nfl_stage.cards32, sha text not null,source text not null,received timestamptz not null);
do $$declare t text;begin
foreach t in array array['runtime32','cards32','receipts32'] loop
execute format('alter table nfl_stage.%I enable row level security',t);
execute format('create trigger protect before update or delete or truncate on nfl_stage.%I for each statement execute function nfl_stage.fixed()',t);
end loop;end$$;
revoke all on all tables in schema nfl_stage from public,anon,authenticated;
CREATE OR REPLACE FUNCTION nfl_stage.input32()
 RETURNS jsonb
 LANGUAGE sql
 STABLE
 SET search_path TO 'nfl_stage', 'pg_catalog'
AS $function$
with latest as (select distinct on(week) week,captured,board from snapshots join feeds using(id) order by week,captured desc),
games as (select week,captured,e from latest cross join lateral jsonb_array_elements(board->'events') e)
select jsonb_build_object('observed',min(captured),'games',jsonb_agg(jsonb_build_object('week',week,'id',e->>'id','date',e->>'date','state',e#>>'{status,type,state}','final',e#>'{status,type,completed}','teams',(select jsonb_object_agg(c->>'homeAway',jsonb_build_array(c#>>'{team,displayName}',c->>'score')) from jsonb_array_elements(e#>'{competitions,0,competitors}') c)) order by e->>'date',e->>'id')) from games
$function$

revoke all on function nfl_stage.input32() from public,anon,authenticated;
