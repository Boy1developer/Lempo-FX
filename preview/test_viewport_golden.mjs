import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createReadStream, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { PNG } from "pngjs";
import { chromium } from "playwright";

const root = resolve(fileURLToPath(new URL("..", import.meta.url)));
const bundle = join(root, "preview/viewport/test_golden.bundle.js");
execFileSync(process.execPath, [join(root, "node_modules/esbuild/bin/esbuild"),
  "preview/viewport/test_golden.ts", "--bundle", "--minify", "--format=esm", `--outfile=${bundle}`],
{ cwd: root, stdio: "inherit" });

const mime = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".json": "application/json", ".png": "image/png" };
const server = createServer((request, response) => {
  const pathname = decodeURIComponent(new URL(request.url ?? "/", "http://localhost").pathname);
  const target = resolve(root, `.${pathname}`);
  if (target !== root && !target.startsWith(root + sep)) { response.writeHead(403).end(); return; }
  response.setHeader("Cache-Control", "no-store");
  response.setHeader("Content-Type", mime[extname(target)] ?? "application/octet-stream");
  createReadStream(target).on("error", () => response.writeHead(404).end()).pipe(response);
});

const base = JSON.parse(readFileSync(join(root, "Default.json"), "utf8"));
const shapes2d = ["circle", "square", "triangle", "star", "diamond", "line", "custom"];
const shapes3d = ["sphere", "cube", "pyramid", "torus", "billboard"];
const scenarios = [];
for (const shape of shapes2d) scenarios.push({ name: `shape-2d-${shape}`, mode: "2d", seconds: 1, effect: makeEffect(shape, "Normal") });
for (const shape of shapes3d) scenarios.push({ name: `shape-3d-${shape}`, mode: "3d", seconds: 1, effect: makeEffect(shape, "Normal") });
for (const [mode, blend] of [
  ["2d", "Normal"], ["2d", "Additive"], ["2d", "Subtractive"], ["2d", "Multiply"],
  ["2d", "Screen"], ["2d", "Overlay"], ["2d", "Lighten"], ["3d", "Overlay"],
]) scenarios.push({ name: `blend-${mode}-${blend.toLowerCase()}`, mode, seconds: 0.5,
  effect: makeEffect(mode === "3d" ? "sphere" : "star", blend) });
const feature = makeEffect("circle", "Additive");
feature.states[1].shape = "star";
feature.states[0].duration = 2;
feature.states[1].duration = 2;
feature.emitter.trails.enabled = true;
feature.emitter.trails.hideParticle = false;
feature.emitter.trails.minDist = 0;
feature.emitter.trails.maxPoints = 12;
feature.emitter.trails.lifetime = 2;
feature.emitter.fields = {
  turbulence: { amount: 3, scale: 0.04, speed: 1 }, vortex: { strength: 4 },
  attractor: { x: 10, y: -8, z: 0, strength: 5, radius: 100 },
  collision: { planeY: -1000, bounce: 0.4, friction: 0.1 },
};
scenarios.push({ name: "features-trails-fields-morph-t1", mode: "2d", seconds: 1, effect: feature });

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
  const goldenDir = join(root, "preview/golden/viewport");
  mkdirSync(goldenDir, { recursive: true });
  const update = process.env.UPDATE_VIEWPORT_GOLDENS === "1";
  const results = [];
  for (const scenario of scenarios) {
    const page = await browser.newPage({ viewport: { width: 500, height: 330 }, deviceScaleFactor: 1 });
    page.on("pageerror", (error) => { throw error; });
    try {
      await page.goto(`http://127.0.0.1:${address.port}/preview/viewport/test_golden.html`, { waitUntil: "load" });
      await page.waitForFunction(() => typeof window.captureViewportCase === "function");
      await page.evaluate((item) => window.captureViewportCase(item), scenario);
      const actualBytes = await page.locator("#host canvas").screenshot({ animations: "disabled" });
    const goldenPath = join(goldenDir, `${scenario.name}.png`);
    if (update) {
      writeFileSync(goldenPath, actualBytes);
      results.push({ name: scenario.name, updated: true });
      continue;
    }
    const expectedBytes = readFileSync(goldenPath);
    const actual = PNG.sync.read(actualBytes), expected = PNG.sync.read(expectedBytes);
    assert.equal(actual.width, expected.width, `${scenario.name}: image width changed`);
    assert.equal(actual.height, expected.height, `${scenario.name}: image height changed`);
    let changed = 0, totalError = 0;
    for (let i = 0; i < actual.data.length; i += 4) {
      const delta = Math.max(Math.abs(actual.data[i] - expected.data[i]), Math.abs(actual.data[i + 1] - expected.data[i + 1]),
        Math.abs(actual.data[i + 2] - expected.data[i + 2]), Math.abs(actual.data[i + 3] - expected.data[i + 3]));
      totalError += delta;
      if (delta > 20) changed++;
    }
    const pixelCount = actual.width * actual.height;
    const changedRatio = changed / pixelCount;
    const meanChannelError = totalError / (pixelCount * 4);
    assert(changedRatio <= 0.025 && meanChannelError <= 1.5,
      `${scenario.name}: image drift changed ${(changedRatio * 100).toFixed(2)}% pixels; mean channel error ${meanChannelError.toFixed(3)}`);
    results.push({ name: scenario.name, changedPixelsPercent: +(changedRatio * 100).toFixed(3), meanChannelError: +meanChannelError.toFixed(3) });
    } finally {
      await page.close();
    }
  }
  if (update) console.log(`Updated ${scenarios.length} viewport golden images.`);
  else console.log(JSON.stringify({ result: "PASS", compared: results.length, tolerance: { changedPixelsPercent: 2.5, channelDelta: 20, meanChannelError: 1.5 }, results }, null, 2));
} finally {
  await browser?.close();
  await new Promise((resolveClose) => server.close(resolveClose));
}

function makeEffect(shape, blendingMode) {
  const effect = structuredClone(base);
  effect.type = shapes2d.includes(shape) ? "2d" : "3d";
  effect.emitter.flow = 24;
  effect.emitter.maxParticles = 64;
  effect.emitter.reservoir = 24;
  effect.emitter.mode = "Infinite";
  effect.emitter.seed = 76231;
  effect.emitter.blendingMode = blendingMode;
  effect.emitter.gravity = { x: 0, y: 0, z: 0 };
  effect.emitter.emissionZone = { shape: "Point", radius: 0, width: 0, height: 0, depth: 0, length: 0, rotation: 0, mode: "Surface", showZone: false };
  effect.emitter.propagationCone = { direction: 25, directionY: 0, spread: 45, showCone: false };
  effect.emitter.trails.enabled = false;
  for (const state of effect.states) {
    state.shape = shape;
    state.duration = 4;
    const scale = shapes2d.includes(shape) ? 1 : 0.22;
    state.appearance.size = 12 * scale;
    state.appearance.sizeMax = 16 * scale;
    state.appearance.opacity = 255;
    state.movement.minSpeed = 20 * scale;
    state.movement.maxSpeed = 55 * scale;
  }
  return effect;
}
