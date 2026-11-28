import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createReadStream, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const root = resolve(fileURLToPath(new URL("..", import.meta.url)));
const outIndex = process.argv.indexOf("--out");
const outPath = resolve(outIndex >= 0 ? process.argv[outIndex + 1] : join(root, "bench/viewport-benchmark.json"));
const quick = process.argv.includes("--quick");
const warmupMs = quick ? 4000 : 4000;
const durationMs = quick ? 2000 : 10_000;
const scenarios = JSON.parse(execFileSync("python", [join(root, "bench/make_viewport_scenes.py")], { cwd: root, encoding: "utf8" }));
const runScenarios = quick ? [scenarios[0], scenarios[1], scenarios.at(-1)] : scenarios;
const bundle = join(root, "preview/viewport/test_benchmark.bundle.js");
execFileSync(process.execPath, [join(root, "node_modules/esbuild/bin/esbuild"),
  "preview/viewport/test_benchmark.ts", "--bundle", "--minify", "--format=esm", `--outfile=${bundle}`],
{ cwd: root, stdio: "inherit" });

const mime = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".json": "application/json" };
const server = createServer((request, response) => {
  const pathname = decodeURIComponent(new URL(request.url ?? "/", "http://localhost").pathname);
  const target = resolve(root, `.${pathname}`);
  if (target !== root && !target.startsWith(root + sep)) { response.writeHead(403).end(); return; }
  response.setHeader("Cache-Control", "no-store");
  response.setHeader("Content-Type", mime[extname(target)] ?? "application/octet-stream");
  createReadStream(target).on("error", () => response.writeHead(404).end()).pipe(response);
});

const conditions = ["normal", "cpu-6x", "software"];
const results = [];
let serverAddress, browser, chromiumVersion;
try {
  await new Promise((resolveListen, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolveListen);
  });
  serverAddress = server.address();
  assert(serverAddress && typeof serverAddress === "object");
  const baseline = JSON.parse(readFileSync(join(root, "bench/baseline-viewport.json"), "utf8"));
  for (const condition of conditions) {
    browser = await chromium.launch({ headless: true, args: [
      "--enable-webgl", "--ignore-gpu-blocklist", "--disable-background-timer-throttling",
      "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", ...(condition === "software"
        ? ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] : []),
    ] });
    chromiumVersion = browser.version();
    for (const scenario of runScenarios) {
      const page = await browser.newPage({ viewport: { width: 820, height: 560 }, deviceScaleFactor: 1 });
      try {
        await page.goto(`http://127.0.0.1:${serverAddress.port}/preview/viewport/test_benchmark.html`, { waitUntil: "load" });
        await page.waitForFunction(() => typeof window.measureViewportCase === "function");
        if (condition === "cpu-6x") {
          const session = await page.context().newCDPSession(page);
          await session.send("Emulation.setCPUThrottlingRate", { rate: 6 });
        }
        const result = await page.evaluate((caseData) => window.measureViewportCase(caseData),
          { mode: scenario.mode, effect: scenario.effect, warmupMs, durationMs });
        results.push({ condition, scene: scenario.name, mode: scenario.mode, ...result });
        console.log(`${condition} ${scenario.name}/${scenario.mode}: p50 ${result.frameP50Ms.toFixed(2)} ms, p95 ${result.frameP95Ms.toFixed(2)} ms, CPU p95 ${result.cpuP95Ms.toFixed(2)} ms`);
      } finally {
        await page.close();
      }
    }
    await browser.close();
    browser = null;
  }

  const report = {
    schema_version: 1, captured_at_utc: new Date().toISOString(),
    environment: { platform: process.platform, arch: process.arch, node: process.version, chromium: chromiumVersion,
      cpu_throttle_rate: 6, webgl_software_renderer: "SwiftShader", tier: "low", render_scale: 0.5, viewport: "800x536" },
    method: { warmup_ms: warmupMs, measured_ms: durationMs, samples_per_scene_condition: "requestAnimationFrame intervals",
      cpu_ms: "Viewport.update + Viewport.render wall time", gate: "normal p95 <= Phase 0 baseline p95 + max(2ms,10%); CPU 6x and software p95 <= 34ms (one 60Hz timer-quantization tolerance over the 33.3ms / 30 FPS target)" },
    results,
  };
  mkdirSync(join(root, "bench"), { recursive: true });
  writeFileSync(outPath, JSON.stringify(report, null, 2) + "\n");

  const baselineByKey = new Map(baseline.results.map((item) => [`${item.template}/${item.mode}`, item.frame_ms.p95]));
  const failures = [];
  for (const row of results) {
    const p95 = row.frameP95Ms;
    if (!Number.isFinite(p95) || row.samples < (quick ? 5 : 100)) failures.push(`${row.condition}/${row.scene}/${row.mode}: insufficient frame samples (${row.samples})`);
    if (quick) continue;
    if (row.condition === "normal") {
      const old = baselineByKey.get(`${row.scene}/${row.mode}`);
      const limit = old == null ? 20 : old + Math.max(2, old * 0.1);
      if (p95 > limit) failures.push(`${row.condition}/${row.scene}/${row.mode}: p95 ${p95.toFixed(2)}ms exceeds ${limit.toFixed(2)}ms`);
    } else if (p95 > (quick ? 100 : 34)) {
      failures.push(`${row.condition}/${row.scene}/${row.mode}: p95 ${p95.toFixed(2)}ms exceeds ${(quick ? 100 : 34).toFixed(1)}ms`);
    }
  }
  console.log(`Benchmark report: ${outPath}`);
  if (failures.length) throw new Error(`Viewport performance gate failed:\n${failures.join("\n")}`);
  console.log(`VIEWPORT-PERF-OK (${results.length} measurements)`);
} finally {
  await browser?.close();
  await new Promise((resolveClose) => server.close(resolveClose));
}
