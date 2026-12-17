// Research only; NO BET.
// Thin JSON bridge to the unchanged Unified Research 4.0 hypothetical scenario guard.
import { scenario } from "../unified-nfl-4.0/scenario.mjs";

let input = "";
for await (const chunk of process.stdin) input += chunk;
if (!input.trim()) {
  console.error("scenario_bridge: empty input");
  process.exit(2);
}
let payload;
try {
  payload = JSON.parse(input);
} catch (e) {
  console.error("scenario_bridge: invalid JSON");
  process.exit(2);
}
try {
  const result = scenario(payload.game, payload.side, payload.delta);
  process.stdout.write(JSON.stringify({ ok: true, scenario: result }));
} catch (e) {
  process.stdout.write(JSON.stringify({ ok: false, error: String(e.message || e) }));
  process.exit(3);
}
