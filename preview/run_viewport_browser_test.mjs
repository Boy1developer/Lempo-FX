import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createReadStream } from "node:fs";
import { createServer } from "node:http";
import { extname, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const root = resolve(fileURLToPath(new URL("..", import.meta.url)));
const bundle = resolve(root, "preview/viewport/test_browser.bundle.js");
execFileSync(process.execPath, [resolve(root, "node_modules/esbuild/bin/esbuild"),
  "preview/viewport/test_browser.ts", "--bundle", "--minify", "--format=esm", `--outfile=${bundle}`],
{ cwd: root, stdio: "inherit" });

const mime = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg" };
const server = createServer((request, response) => {
  const pathname = decodeURIComponent(new URL(request.url ?? "/", "http://localhost").pathname);
  const target = resolve(root, `.${pathname}`);
  if (target !== root && !target.startsWith(root + sep)) { response.writeHead(403).end(); return; }
  response.setHeader("Cache-Control", "no-store");
  response.setHeader("Content-Type", mime[extname(target)] ?? "application/octet-stream");
  createReadStream(target).on("error", () => response.writeHead(404).end()).pipe(response);
});

let browser;
try {
  await new Promise((resolveListen, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolveListen);
  });
  const address = server.address();
  assert(address && typeof address === "object");
  browser = await chromium.launch({ headless: true, args: [
    "--enable-webgl", "--ignore-gpu-blocklist", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
  ] });
  const page = await browser.newPage({ viewport: { width: 820, height: 560 }, deviceScaleFactor: 1 });
  page.on("console", (message) => { if (message.type() === "error") console.error("browser:", message.text()); });
  page.on("pageerror", (error) => console.error("browser page error:", error));
  await page.goto(`http://127.0.0.1:${address.port}/preview/viewport/test_browser.html`, { waitUntil: "load" });
  await page.waitForFunction(() => {
    const result = document.querySelector("#result")?.textContent ?? "";
    return result.startsWith("{") || result.startsWith("FAIL");
  }, undefined, { timeout: 180_000 });
  const result = await page.locator("#result").textContent();
  if (!result?.startsWith("{") || !JSON.parse(result).result || JSON.parse(result).result !== "PASS") {
    throw new Error(`Viewport browser acceptance failed:\n${result}`);
  }
  console.log(result);
  console.log("VIEWPORT-BROWSER-OK");
} finally {
  await browser?.close();
  await new Promise((resolveClose) => server.close(resolveClose));
}
