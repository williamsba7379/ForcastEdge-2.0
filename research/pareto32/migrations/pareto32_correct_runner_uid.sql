-- Staging-only correction; existing ACLs retained.
CREATE OR REPLACE FUNCTION pareto32_auth.custom_access_token_hook(event jsonb)
RETURNS jsonb LANGUAGE sql STABLE SET search_path TO ''
AS $function$
select case when event->>'user_id' = 'fa3a5a4d-a83d-49b1-be71-c92b9eeef9d5' and event->'claims'->>'sub' = event->>'user_id' and event->'claims'->>'role' = 'authenticated' and event->'claims'->'is_anonymous' = 'false'::jsonb then jsonb_set(event,'{claims,role}','"pareto32_custody_runner"'::jsonb,false) else event end
$function$;
-- Live migration succeeded. Six mapping cases passed: iCloud, Yahoo, unrelated,
-- anonymous, wrong subject, wrong role. Existing ACLs verified; zero reservations.
-- Auth hook activation and fresh JWT issuance not independently verified.
