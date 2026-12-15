begin;
create temporary table results32(result text);
do $$declare r nfl_stage.cards32; v jsonb; msg text;begin
select * into strict r from nfl_stage.cards32 limit 1;
if nfl_stage.accept32(r.card)<>r.sha then raise exception 'duplicate';end if;
insert into results32 values('duplicate unchanged');
foreach v in array array[r.card-'games',r.card#-'{games,0,models,B}',r.card||'{"status":"STAGING_ONLY"}',r.card||'{"observed":"2025-01-01T00:00Z"}',r.card||'{"qualifiedWagers":[1]}',jsonb_set(r.card,'{games,0,models,A,winner}','"Wrong"')] loop
begin perform nfl_stage.accept32(v);raise exception 'unsafe acceptance';exception when others then if sqlerrm='unsafe acceptance' then raise;end if;insert into results32 values('blocked '||sqlerrm);end;
end loop;
begin delete from nfl_stage.cards32;raise exception 'deletion';exception when others then if sqlerrm<>'append only' then raise;end if;insert into results32 values('delete blocked');end;
perform nfl_stage.tick();
if (select count(*) from nfl_stage.receipts32)<>1 or exists(select from nfl_stage.receipts32 where name='week15') then raise exception 'leak';end if;
insert into results32 values('no premature receipt');
end$$;select * from results32;rollback;
