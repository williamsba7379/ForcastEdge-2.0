-- 4.7 rollback-only database regression. Every test row is rolled back.
do $test$
declare
  f timestamptz := '2026-12-23 16:00:00+00';
  d timestamptz := f + interval '30 minutes';
  k timestamptz := f + interval '1 day';
  s text := 'g47-regression-rollback';
  s2 text := 'g47-regression-card';
  spec jsonb;
  spec2 jsonb;
  j uuid;
  j2 uuid;
  r jsonb;
  n int := 0;
  raw text := 'regression only authenticated source';
  h text := encode(sha256(convert_to(raw, 'UTF8')), 'hex');
  bin_digest text := encode(sha256(convert_to('binary regression bytes', 'UTF8')), 'hex');
  auth_raw jsonb;
  auth_bin jsonb;
  bad_auth jsonb;
  card jsonb;
begin
  auth_raw := jsonb_build_object(
    'verified', true, 'source_id', 'nflverse-data-release', 'host', 'github.com',
    'publisher', 'nflverse-data', 'digest', h, 'bytes', length(raw),
    'raw_present', true, 'binary_verified', false, 'signature_verified', false
  );
  auth_bin := jsonb_build_object(
    'verified', true, 'source_id', 'nflverse-data-release', 'host', 'github.com',
    'publisher', 'nflverse-data', 'digest', bin_digest, 'bytes', 23,
    'raw_present', false, 'binary_verified', true, 'signature_verified', false
  );
  bad_auth := jsonb_build_object(
    'verified', true, 'source_id', 'nflverse-data-release', 'host', 'github.com',
    'publisher', 'nflverse-data', 'digest', bin_digest, 'bytes', 23,
    'raw_present', false, 'binary_verified', false, 'signature_verified', false
  );
  spec := jsonb_build_object(
    'research_only', true, 'wager', 'NO BET', 'season', 2026, 'week', 16, 'slot', s,
    'freeze_utc', f, 'deadline_utc', d, 'kickoffs', jsonb_build_array(k)
  );
  spec2 := jsonb_build_object(
    'research_only', true, 'wager', 'NO BET', 'season', 2026, 'week', 16, 'slot', s2,
    'freeze_utc', f, 'deadline_utc', d, 'kickoffs', jsonb_build_array(k)
  );
  begin
    r := bfo_research26.enqueue_research_job('g47-reg-1', 2026, 16, s, f, d, k, spec);
    j := (r ->> 'id')::uuid;
    if j is null then raise exception 'valid 4.7 job failed'; end if;
    r := bfo_research26.enqueue_research_job('g47-reg-2', 2026, 16, s2, f, d, k, spec2);
    j2 := (r ->> 'id')::uuid;
    if j2 is null then raise exception 'valid second job failed'; end if;
    n := n + 1;

    begin
      perform bfo_research26.record_research_evidence(
        j, 'unauth-host', 'test', 'https://example.invalid/page', 'MANIFEST',
        clock_timestamp() - interval '1 hour', clock_timestamp() - interval '2 hours',
        h, length(raw), 'VERIFIED', true, raw,
        jsonb_build_object('source_auth', auth_raw));
      raise exception 'unexpected example.invalid acceptance';
    exception when sqlstate '22023' then n := n + 1; end;

    begin
      perform bfo_research26.record_research_evidence(
        j, 'bad-publisher', 'test', 'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz',
        'NFLVERSE_FILE', clock_timestamp() - interval '1 hour', clock_timestamp() - interval '2 hours',
        h, length(raw), 'VERIFIED', true, raw,
        jsonb_build_object('source_auth', auth_raw || '{"publisher":"wrong"}'::jsonb));
      raise exception 'unexpected publisher acceptance';
    exception when sqlstate '22023' then n := n + 1; end;

    begin
      perform bfo_research26.record_research_evidence(
        j, 'bad-binary', 'test', 'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz',
        'NFLVERSE_FILE', clock_timestamp() - interval '1 hour', null,
        bin_digest, 23, 'VERIFIED', true, null,
        jsonb_build_object('source_auth', bad_auth));
      raise exception 'unexpected unverified binary acceptance';
    exception when sqlstate '22023' then n := n + 1; end;

    r := bfo_research26.record_research_evidence(
      j, 'auth-raw', 'nflverse-data GitHub releases',
      'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz',
      'NFLVERSE_FILE', clock_timestamp() - interval '1 hour', clock_timestamp() - interval '2 hours',
      h, length(raw), 'VERIFIED', true, raw,
      jsonb_build_object('source_auth', auth_raw));
    if r ->> 'id' is null then raise exception 'valid authenticated raw evidence failed'; end if;
    n := n + 1;

    r := bfo_research26.record_research_evidence(
      j, 'auth-binary', 'nflverse-data GitHub releases',
      'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz',
      'NFLVERSE_FILE', clock_timestamp() - interval '1 hour', null,
      bin_digest, 23, 'VERIFIED', true, null,
      jsonb_build_object('source_auth', auth_bin));
    if r ->> 'id' is null then raise exception 'valid authenticated binary evidence failed'; end if;
    n := n + 1;

    begin
      perform bfo_research26.record_research_evidence(
        j, 'official-no-raw', 'official',
        'https://www.jaguars.com/news/regression-test', 'OFFICIAL_TEAM_PAGE',
        clock_timestamp() - interval '1 hour', clock_timestamp() - interval '2 hours',
        h, length(raw), 'VERIFIED', true, null,
        jsonb_build_object('source_auth', auth_raw || '{"source_id":"official-team:www.jaguars.com","host":"www.jaguars.com","publisher":"official NFL team site"}'::jsonb));
      raise exception 'unexpected official no-raw acceptance';
    exception when sqlstate '22023' then n := n + 1; end;

    r := bfo_research26.get_research_evidence(j);
    if jsonb_array_length(r) <> 2 then raise exception 'get_research_evidence expected 2 got %', jsonb_array_length(r); end if;
    n := n + 1;

    r := bfo_research26.claim_research_job_by_id(j2, 'g47-worker', 300);
    card := jsonb_build_object(
      'research_only', true, 'wager', 'NO BET', 'bet', 'NO BET', 'status', 'RESEARCH_ONLY',
      'slot', s2, 'season', 2026, 'week', 16, 'production_changes', false,
      'hypothetical_qb_applied', false,
      'evidence', jsonb_build_object('official_verified', true, 'input_verified', true,
        'source_authenticated', true, 'pre_freeze_verified_count', 0),
      'count', 1, 'selected_count', 1, 'blocked_count', 0,
      'games', jsonb_build_array(jsonb_build_object(
        'game_id', 'test', 'selected_status', 'RESEARCH_ONLY',
        'selected_winner', 'HOME', 'wager', 'NO BET'))
    );
    begin
      insert into bfo_research26.archive_cards(
        id, job_id, season, week, slot, idempotency_key, card_text, card,
        card_sha256, freeze_at, deadline_at, sealed_at, key_id)
      values (gen_random_uuid(), j2, 2026, 16, s2, 'g47-reg-2', card::text, card,
        encode(sha256(convert_to(card::text, 'UTF8')), 'hex'), f, d, f, 'regression');
      raise exception 'unexpected card without evidence acceptance';
    exception when sqlstate '22023' then n := n + 1; end;

    r := bfo_research26.claim_research_job_by_id(j, 'g47-worker', 300);
    card := jsonb_build_object(
      'research_only', true, 'wager', 'NO BET', 'bet', 'NO BET', 'status', 'RESEARCH_ONLY',
      'slot', s, 'season', 2026, 'week', 16, 'production_changes', false,
      'hypothetical_qb_applied', false,
      'evidence', jsonb_build_object('official_verified', true, 'input_verified', true,
        'source_authenticated', true, 'pre_freeze_verified_count', 2),
      'count', 1, 'selected_count', 1, 'blocked_count', 0,
      'games', jsonb_build_array(jsonb_build_object(
        'game_id', 'test', 'selected_status', 'RESEARCH_ONLY',
        'selected_winner', 'HOME', 'wager', 'NO BET'))
    );
    insert into bfo_research26.archive_cards(
      id, job_id, season, week, slot, idempotency_key, card_text, card,
      card_sha256, freeze_at, deadline_at, sealed_at, key_id)
    values (gen_random_uuid(), j, 2026, 16, s, 'g47-reg-1', card::text, card,
      encode(sha256(convert_to(card::text, 'UTF8')), 'hex'), f, d, f, 'regression');
    n := n + 1;

    raise exception using errcode = 'ZX047', message = 'rollback regression';
  exception when sqlstate 'ZX047' then null;
  end;
  if n <> 10 then raise exception 'expected 10 got %', n; end if;
  if exists (select 1 from bfo_research26.jobs where slot in (s, s2)) then
    raise exception 'rollback failed: jobs remain';
  end if;
  if exists (select 1 from bfo_research26.evidence where evidence_key in
      ('unauth-host', 'bad-publisher', 'bad-binary', 'auth-raw', 'auth-binary', 'official-no-raw')) then
    raise exception 'rollback failed: evidence remains';
  end if;
  if exists (select 1 from bfo_research26.archive_cards where slot in (s, s2)) then
    raise exception 'rollback failed: cards remain';
  end if;
  raise notice '10 4.7 regression assertions passed; all test rows rolled back';
end $test$;
