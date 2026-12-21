#!/usr/bin/env node
// Local Worker harness for the iPhone runner sign-in site.
// It serves the real worker.js with files from site/public so tests exercise
// the same headers and routing as the deployed preview. It logs only the
// method, pathname and status code.
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = path.resolve(HERE, "..");
const SITE_DIR = path.join(PKG, "runner_login_iphone", "site");
const PUBLIC_DIR = path.join(SITE_DIR, "public");
const worker = (await import(pathToFileURL(path.join(SITE_DIR, "worker.js")).href)).default;

let host = "127.0.0.1";
let port = 0;
let actualPort = 0;
for (let i = 2; i < process.argv.length; i++) {
  if (process.argv[i] === "--host") host = process.argv[i + 1];
  if (process.argv[i] === "--port") port = Number(process.argv[i + 1]);
}

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
};

const env = {
  ASSETS: {
    async fetch(request) {
      const url = new URL(request.url);
      const name = path.basename(url.pathname);
      if (`/${name}` !== url.pathname) {
        return new Response("NOT_FOUND\n", { status: 404 });
      }
      const target = path.join(PUBLIC_DIR, name);
      if (!target.startsWith(PUBLIC_DIR + path.sep) || !fs.existsSync(target)) {
        return new Response("NOT_FOUND\n", { status: 404 });
      }
      const data = fs.readFileSync(target);
      return new Response(data, {
        status: 200,
        headers: { "Content-Type": TYPES[path.extname(name)] || "application/octet-stream" },
      });
    },
  },
};

const server = http.createServer(async (req, res) => {
  const requestUrl = `http://${host}:${actualPort}${req.url || "/"}`;
  let response;
  try {
    response = await worker.fetch(
      new Request(requestUrl, { method: req.method || "GET", headers: req.headers }),
      env,
    );
  } catch {
    response = new Response("SERVER_ERROR\n", {
      status: 500,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }
  const data = Buffer.from(await response.arrayBuffer());
  res.writeHead(response.status, Object.fromEntries(response.headers.entries()));
  if ((req.method || "GET").toUpperCase() !== "HEAD") {
    res.end(data);
  } else {
    res.end();
  }
  const pathname = new URL(requestUrl).pathname;
  process.stderr.write(`${req.method || "GET"} ${pathname} ${response.status}\n`);
});

await new Promise((resolve, reject) => {
  server.once("error", reject);
  server.listen(port, host, () => {
    actualPort = server.address().port;
    process.stdout.write(`RUNNER_LOGIN_PORT=${actualPort}\n`);
    resolve(actualPort);
  });
});

const stop = () => server.close(() => process.exit(0));
process.on("SIGTERM", stop);
process.on("SIGINT", stop);
