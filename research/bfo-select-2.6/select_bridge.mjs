// Research only; NO BET.
// Thin JSON bridge to the unchanged B-FO Select 2.4 rule.
import { select } from "../bfo-select-2.4/select.mjs";

let input = "";
for await (const chunk of process.stdin) input += chunk;
if (!input.trim()) {
  console.error("select_bridge: empty input");
  process.exit(2);
}
const rows = JSON.parse(input);
if (!Array.isArray(rows)) {
  console.error("select_bridge: expected a JSON array");
  process.exit(2);
}
process.stdout.write(JSON.stringify(rows.map((row) => select(row))));
