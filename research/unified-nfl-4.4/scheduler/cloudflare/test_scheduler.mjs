// Local signature check for the independent scheduler. No network or secrets.
import crypto from "node:crypto";
import { buildSignedRequest } from "./src/index.js";

const key = "local-test-only-hmac-key-00000000000000000000000000000000";
const req = await buildSignedRequest("https://staging.example.onrender.com/", key, 1797600000000);
const expected = crypto.createHmac("sha256", key).update(req.init.body).digest("hex");
const actual = req.init.headers["X-Research42-Signature"];
const body = JSON.parse(req.init.body);
const ok = actual === expected && req.url === "https://staging.example.onrender.com/tick"
  && req.init.method === "POST" && Number.isInteger(body.issued) && typeof body.nonce === "string";
console.log(JSON.stringify({ check: "scheduler_hmac_signature_matches_python_contract", ok,
  url: req.url, issued: body.issued, nonce_present: Boolean(body.nonce) }, null, 2));
if (!ok) process.exit(1);
